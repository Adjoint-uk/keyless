"""Read-only HTTP client for Loki, Tempo and Prometheus, in grafana or direct mode.

Only GET requests are made. The token is sent as a header and never appears in an error message.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from .config import Config
from .fields import to_contract


class QueryError(RuntimeError):
    """A store could not be reached or refused the query."""


@dataclass
class LogRecord:
    """One log line from Loki, with its labels and structured metadata renamed to contract names."""

    timestamp_ns: int
    fields: dict
    line: str = ""

    def to_dict(self) -> dict:
        return {"timestamp_ns": self.timestamp_ns, **self.fields}


@dataclass
class Series:
    """One series from a metric query (Loki or Prometheus): its labels and its points."""

    labels: dict
    points: list[tuple[float, float]] = field(default_factory=list)

    @property
    def last(self) -> float | None:
        return self.points[-1][1] if self.points else None


class Client:
    def __init__(self, config: Config, opener=None):
        problems = config.check()
        if problems:
            raise ValueError("; ".join(problems))
        self.config = config
        self._open = opener or urllib.request.urlopen

    # --- URLs -------------------------------------------------------------------------------------------------------
    def _base(self, store: str) -> str:
        c = self.config
        if c.mode == "grafana":
            uid = {"loki": c.loki_uid, "tempo": c.tempo_uid, "prometheus": c.prometheus_uid}[store]
            return f"{c.grafana_url}/api/datasources/proxy/uid/{urllib.parse.quote(uid, safe='')}"
        return {"loki": c.loki_url, "tempo": c.tempo_url, "prometheus": c.prometheus_url}[store]

    def _headers(self, store: str) -> dict:
        headers = {"Accept": "application/json", "User-Agent": "runaudit"}
        if self.config.mode == "grafana":
            headers["Authorization"] = f"Bearer {self.config.grafana_token}"
        elif store == "loki":
            headers["X-Scope-OrgID"] = self.config.loki_tenant
        return headers

    def url(self, store: str, path: str, params: dict | None = None) -> str:
        url = self._base(store) + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        return url

    def _get(self, store: str, path: str, params: dict | None = None) -> dict:
        url = self.url(store, path, params)
        request = urllib.request.Request(url, headers=self._headers(store), method="GET")
        where = f"{store} ({self.config.mode} mode)"
        try:
            with self._open(request, timeout=self.config.timeout) as resp:
                body = resp.read()
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", "replace").strip()[:300]
            except Exception:
                pass
            hint = {401: " (token missing or expired)", 403: " (token lacks access to this data source)"}
            raise QueryError(f"{where}: HTTP {e.code}{hint.get(e.code, '')} {detail}".rstrip()) from None
        except (urllib.error.URLError, OSError) as e:
            reason = getattr(e, "reason", e)
            raise QueryError(f"{where}: cannot connect: {reason}") from None
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            raise QueryError(f"{where}: answer was not JSON") from None

    # --- Loki -------------------------------------------------------------------------------------------------------
    def loki_logs(self, query: str, start_ns: int, end_ns: int, limit: int = 1000,
                  direction: str = "forward") -> list[LogRecord]:
        data = self._get("loki", "/loki/api/v1/query_range", {
            "query": query, "start": str(start_ns), "end": str(end_ns),
            "limit": str(limit), "direction": direction,
        })
        return parse_loki_streams(data)

    def loki_metric(self, query: str, time_ns: int) -> list[Series]:
        data = self._get("loki", "/loki/api/v1/query", {"query": query, "time": str(time_ns)})
        return parse_series(data)

    # --- Prometheus -------------------------------------------------------------------------------------------------
    def prom_query(self, query: str, time_s: float | None = None) -> list[Series]:
        params = {"query": query}
        if time_s is not None:
            params["time"] = f"{time_s:.3f}"
        return parse_series(self._get("prometheus", "/api/v1/query", params))

    # --- Tempo ------------------------------------------------------------------------------------------------------
    def tempo_trace(self, trace_id: str) -> dict:
        return self._get("tempo", f"/api/traces/{urllib.parse.quote(trace_id, safe='')}")

    # --- Health -----------------------------------------------------------------------------------------------------
    def ping(self) -> dict:
        """Run one cheap query per store; return {store: "ok" | error message}."""
        results = {}
        checks = {
            "loki": lambda: self._get("loki", "/loki/api/v1/labels"),
            "prometheus": lambda: self._get("prometheus", "/api/v1/query", {"query": "vector(1)"}),
            # /api/echo answers plain text, so both modes use a one-trace search, which answers JSON
            "tempo": lambda: self._get("tempo", "/api/search", {"limit": "1"}),
        }
        for store, check in checks.items():
            try:
                check()
                results[store] = "ok"
            except QueryError as e:
                results[store] = str(e)
        return results


def _check_status(data: dict) -> dict:
    if not isinstance(data, dict) or data.get("status") not in (None, "success"):
        raise QueryError(f"query failed: {data.get('error', data) if isinstance(data, dict) else data}")
    return data.get("data", {})


def parse_loki_streams(data: dict) -> list[LogRecord]:
    """Flatten a Loki ``streams`` answer into records, oldest first.

    Structured metadata arrives either merged into the stream labels or, when the caller asked Loki to categorise
    labels, as a third element on each value. Both are handled.
    """
    payload = _check_status(data)
    if payload.get("resultType") not in (None, "streams"):
        raise QueryError(f"expected log lines, got {payload.get('resultType')}")
    records = []
    for stream in payload.get("result", []):
        labels = dict(stream.get("stream", {}))
        for value in stream.get("values", []):
            merged = dict(labels)
            if len(value) > 2 and isinstance(value[2], dict):
                for part in ("structuredMetadata", "parsed"):
                    merged.update(value[2].get(part) or {})
            records.append(LogRecord(int(value[0]), to_contract(merged), value[1]))
    records.sort(key=lambda r: r.timestamp_ns)
    return records


def parse_series(data: dict) -> list[Series]:
    """Parse a ``vector`` or ``matrix`` answer from Loki or Prometheus."""
    payload = _check_status(data)
    kind = payload.get("resultType")
    out = []
    for item in payload.get("result", []):
        labels = to_contract(item.get("metric", {}))
        if kind == "vector":
            ts, val = item["value"]
            out.append(Series(labels, [(float(ts), float(val))]))
        elif kind == "matrix":
            out.append(Series(labels, [(float(t), float(v)) for t, v in item.get("values", [])]))
        else:
            raise QueryError(f"expected a metric result, got {kind}")
    return out
