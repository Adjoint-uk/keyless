"""The one result shape every command returns, and the two ways it is printed."""

from __future__ import annotations

import json
import urllib.parse
from dataclasses import dataclass, field

from .timeutil import Window

SCHEMA = "runaudit/v1"
DASHBOARD_UID = "credentials"  # adjoint-infra k8s/monitoring/grafana-dashboard-credentials.yaml


@dataclass
class Result:
    command: str
    window: Window | None = None
    summary: dict = field(default_factory=dict)
    items: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    grafana_url: str = ""

    def to_dict(self) -> dict:
        out = {"schema": SCHEMA, "command": self.command}
        if self.window:
            out["window"] = self.window.to_dict()
        out["summary"] = self.summary
        out["items"] = self.items
        if self.notes:
            out["notes"] = self.notes
        if self.grafana_url:
            out["grafana_url"] = self.grafana_url
        return out


def dashboard_url(grafana_url: str, window: Window | None = None, run: str = "") -> str:
    """Link to the Credentials dashboard on the same window and run, so a person can check the answer."""
    if not grafana_url:
        return ""
    params = {}
    if window:
        params["from"] = str(window.start_ns // 1_000_000)
        params["to"] = str(window.end_ns // 1_000_000)
    if run:
        params["var-run"] = run
    query = "?" + urllib.parse.urlencode(params) if params else ""
    return f"{grafana_url}/d/{DASHBOARD_UID}{query}"


def render_json(result: Result) -> str:
    return json.dumps(result.to_dict(), indent=2, sort_keys=False, default=str)


def render_text(result: Result, columns: list[str] | None = None) -> str:
    """Summary lines, then the items as an aligned table."""
    lines = []
    if result.window:
        w = result.window.to_dict()
        lines.append(f"{result.command}: {w['start']} to {w['end']} ({w['since']})")
    for key, value in result.summary.items():
        lines.append(f"  {key}: {value}")
    if result.items:
        cols = columns or list(dict.fromkeys(k for item in result.items for k in item))
        rows = [[_cell(item.get(c)) for c in cols] for item in result.items]
        widths = [max(len(c), *(len(r[i]) for r in rows)) for i, c in enumerate(cols)]
        lines.append("")
        lines.append("  ".join(c.ljust(widths[i]) for i, c in enumerate(cols)).rstrip())
        for row in rows:
            lines.append("  ".join(v.ljust(widths[i]) for i, v in enumerate(row)).rstrip())
    elif result.window:
        lines.append("  nothing found in this window")
    for note in result.notes:
        lines.append(f"note: {note}")
    if result.grafana_url:
        lines.append(f"dashboard: {result.grafana_url}")
    return "\n".join(lines)


def _cell(value) -> str:
    if value is None:
        return "-"
    if isinstance(value, (dict, list)):
        return json.dumps(value, separators=(",", ":"))
    return str(value)
