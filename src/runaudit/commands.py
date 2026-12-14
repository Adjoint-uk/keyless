"""The question commands. Each returns a Result; printing is the CLI's job.

Queries read the Loki audit tenant with the names the adjoint-infra collector writes (ADR 0008 and 0012):

- ``egress-envoy``: one ``agent.policy.decision`` per proxied call (``allow`` / ``deny`` / ``unauthenticated``).
- ``egress-opa``: one ``agent.policy.evaluation`` per OPA decision, joined to Envoy's record on
  ``agent.policy.decision_id``, or on ``http.request.id`` when the decision id is missing.
- ``openbao`` / ``openbao-lease-audit``: credential and login events. OpenBao sees the proxy, not the agent, for
  proxied calls, and its records carry no run id, so ``run`` cannot include them.
- ``egress-approvals``: approval events, which carry the run id when the agent sent it.
"""

from __future__ import annotations

import re
import time
from collections import Counter

from .client import Client, LogRecord
from .fields import logql_value, loki_label, present
from .result import Result, dashboard_url
from .timeutil import Window

LIMIT = 5000  # Loki's default max_entries_limit_per_query

ENVOY = '{service_name="egress-envoy"}'
OPA = '{service_name="egress-opa"}'
BAO = '{service_name=~"openbao|openbao-lease-audit"}'
RUN_SOURCES = '{service_name=~"egress-envoy|egress-opa|egress-approvals"}'


def _eq(field: str, value: str) -> str:
    return f" | {loki_label(field)}={logql_value(value)}"


def _time(ns: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ns / 1e9))


def _clean(fields: dict) -> dict:
    return {k: v for k, v in fields.items() if present(v)}


EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")


def _person(value):
    """People appear in OpenBao as oidc-<email>; show them as <person>, since output may be shared or shown."""
    if isinstance(value, str) and EMAIL.search(value):
        return EMAIL.sub("<person>", value)
    return value


def _reason(text):
    """OpenBao errors arrive as '1 error occurred:\n\t* permission denied'. Keep the useful last line."""
    if not isinstance(text, str):
        return text
    lines = [ln.strip(" \t*") for ln in text.splitlines() if ln.strip(" \t*")]
    return lines[-1] if lines else text.strip()


def _join_key(fields: dict) -> str | None:
    for name in ("agent.policy.decision_id", "http.request.id"):
        if present(fields.get(name)):
            return f"{name}={fields[name]}"
    return None


def _opa_by_key(records: list[LogRecord]) -> dict:
    """Index OPA evaluations by both join keys, so an Envoy record can find its decision by either."""
    index = {}
    for r in records:
        if r.fields.get("event.name") != "agent.policy.evaluation":
            continue
        for name in ("agent.policy.decision_id", "http.request.id"):
            if present(r.fields.get(name)):
                index[f"{name}={r.fields[name]}"] = r.fields
    return index


def _call_row(r: LogRecord, opa: dict) -> dict:
    f = _clean(r.fields)
    match = None
    for name in ("agent.policy.decision_id", "http.request.id"):
        if present(f.get(name)):
            match = opa.get(f"{name}={f[name]}")
            if match:
                break
    return {
        "time": _time(r.timestamp_ns),
        "spiffe.id": f.get("spiffe.id"),
        "agent.provider": f.get("agent.provider"),
        "http.request.method": f.get("http.request.method"),
        "url.template": f.get("url.template") or f.get("url.path"),
        "agent.policy.decision": f.get("agent.policy.decision"),
        "http.response.status_code": f.get("http.response.status_code"),
        "opa.decision": (match or {}).get("agent.policy.decision"),
        "reason": _reason(f.get("envoy.response_code_details") or (match or {}).get("error.type")),
        "agent.approval.id": f.get("agent.approval.id"),
        "trace_id": f.get("trace_id"),
    }


def _notes_for_limit(records: list, notes: list[str]) -> None:
    if len(records) >= LIMIT:
        notes.append(f"stopped at {LIMIT} records; narrow the window with --since")


def run(client: Client, run_id: str, window: Window) -> Result:
    """What did this run do: every proxied call and approval that carried this run id, oldest first."""
    records = client.loki_logs(RUN_SOURCES + _eq("agent.run.id", run_id), window.start_ns, window.end_ns, LIMIT)
    opa = _opa_by_key(records)
    calls = [r for r in records if r.fields.get("event.name") == "agent.policy.decision"]
    approvals = [r for r in records if str(r.fields.get("event.name", "")).startswith("agent.approval")]
    joined = {_join_key(r.fields) for r in calls} - {None}
    unmatched_opa = sum(1 for r in records if r.fields.get("event.name") == "agent.policy.evaluation"
                        and not ({f"{n}={r.fields.get(n)}" for n in ("agent.policy.decision_id", "http.request.id")}
                                 & joined))

    items = [{"event": "call", **_call_row(r, opa)} for r in calls]
    items += [{"event": r.fields.get("event.name"), "time": _time(r.timestamp_ns), **_clean({
        k: r.fields.get(k) for k in ("spiffe.id", "agent.approval.id", "agent.approval.state",
                                     "http.request.method", "url.template", "url.path")})}
              for r in approvals]
    items.sort(key=lambda i: i["time"])

    decisions = Counter(r.fields.get("agent.policy.decision") for r in calls)
    times = [r.timestamp_ns for r in calls + approvals]
    summary = {
        "run": run_id,
        "calls": len(calls),
        "allowed": decisions.get("allow", 0),
        "denied": decisions.get("deny", 0),
        "unauthenticated": decisions.get("unauthenticated", 0),
        "approvals": len(approvals),
        "identities": sorted({r.fields["spiffe.id"] for r in calls if present(r.fields.get("spiffe.id"))}),
        "providers": sorted({r.fields["agent.provider"] for r in calls if present(r.fields.get("agent.provider"))}),
    }
    if times:
        summary["first"], summary["last"] = _time(min(times)), _time(max(times))
    notes = []
    if not records:
        notes.append("no records carry this run id in the window; agents set it with the x-agent-run-id header")
    if unmatched_opa:
        notes.append(f"{unmatched_opa} OPA decision(s) had no matching proxy record")
    notes.append("credential reads are not listed: OpenBao records carry no run id")
    _notes_for_limit(records, notes)
    return Result("run", window, summary, items, notes,
                  dashboard_url(client.config.grafana_url, window, run=run_id))


def refused(client: Client, window: Window, spiffe_id: str = "", run_id: str = "") -> Result:
    """Which calls were refused or had no identity, and which OpenBao requests and logins failed."""
    filters = (_eq("spiffe.id", spiffe_id) if spiffe_id else "") + (_eq("agent.run.id", run_id) if run_id else "")
    calls = client.loki_logs(ENVOY + ' | agent_policy_decision=~"deny|unauthenticated"' + filters,
                             window.start_ns, window.end_ns, LIMIT)
    opa_records = client.loki_logs(OPA + ' | agent_policy_decision="deny"' + filters,
                                   window.start_ns, window.end_ns, LIMIT) if calls else []
    opa = _opa_by_key(opa_records)
    items = [{"event": "call", **_call_row(r, opa)} for r in calls]

    notes = []
    bao: list[LogRecord] = []
    if run_id:
        notes.append("OpenBao refusals are left out when filtering by run: its records carry no run id")
    else:
        bao_filters = _eq("spiffe.id", spiffe_id) if spiffe_id else ""
        bao = client.loki_logs(
            BAO + ' | event_name=~"agent\\\\.secrets\\\\.request|agent\\\\.auth\\\\.login_failed" | error_type!=""'
            + bao_filters, window.start_ns, window.end_ns, LIMIT)
        for r in bao:
            f = _clean(r.fields)
            items.append({
                "event": f.get("event.name"),
                "time": _time(r.timestamp_ns),
                "spiffe.id": _person(f.get("spiffe.id") or f.get("agent.on_behalf_of")),
                "agent.credential.ref": f.get("agent.credential.ref"),
                "agent.credential.operation": f.get("agent.credential.operation"),
                "reason": _reason(f.get("error.type")),
            })
    items.sort(key=lambda i: i["time"])

    by_reason = Counter(r.fields.get("agent.policy.decision") for r in calls)
    by_identity = Counter(i.get("spiffe.id") or "(no identity)" for i in items)
    summary = {
        "refused": len(items),
        "denied_by_policy": by_reason.get("deny", 0),
        "no_identity": by_reason.get("unauthenticated", 0),
        "openbao_refusals": sum(1 for r in bao if r.fields.get("event.name") == "agent.secrets.request"),
        "failed_logins": sum(1 for r in bao if r.fields.get("event.name") == "agent.auth.login_failed"),
        "by_identity": dict(by_identity.most_common()),
    }
    for records in (calls, opa_records, bao):
        _notes_for_limit(records, notes)
    return Result("refused", window, summary, items, notes,
                  dashboard_url(client.config.grafana_url, window, run=run_id))
