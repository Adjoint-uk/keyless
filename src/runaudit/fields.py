"""Field names from the telemetry contract (adjoint-infra ADR 0008).

Loki's OTLP endpoint stores log attributes as structured metadata with dots turned into underscores
(``spiffe.id`` becomes ``spiffe_id``). Queries must use the underscored form; everything runaudit prints uses the
dotted contract names, so scripts and agents never depend on how Loki spells a label.
"""

from __future__ import annotations

# Contract names runaudit reads. Order is the order they are printed in.
CONTRACT_FIELDS = (
    "event.name",
    "spiffe.id",
    "gen_ai.agent.id",
    "gen_ai.agent.name",
    "agent.run.id",
    "agent.on_behalf_of",
    "agent.provider",
    "agent.policy.decision",
    "agent.policy.decision_id",
    "agent.policy.role",
    "agent.policy.rule",
    "agent.credential.ref",
    "agent.credential.ttl",
    "agent.credential.policy",
    "agent.credential.role",
    "agent.credential.operation",
    "agent.credential.kind",
    "agent.principal.kind",
    "agent.auth.method",
    "agent.approval.id",
    "agent.approval.state",
    "agent.policy.engine",
    "agent.policy.path",
    "http.request.id",
    "http.request.method",
    "http.response.status_code",
    "url.template",
    "url.path",
    "envoy.response_flags",
    "envoy.response_code_details",
    "duration_ms",
    "error.type",
    "trace_id",
    "span_id",
    "service.name",
)

# Envoy writes "-" for a value it does not have (no identity, no run header).
MISSING = ("", "-")


def present(value) -> bool:
    return value not in MISSING and value is not None

_TO_DOTTED = {name.replace(".", "_"): name for name in CONTRACT_FIELDS}


def loki_label(name: str) -> str:
    """Contract name to the label Loki stores (``agent.run.id`` -> ``agent_run_id``)."""
    return name.replace(".", "_")


def contract_name(label: str) -> str:
    """Loki label back to the contract name. Labels outside the contract are returned unchanged."""
    return _TO_DOTTED.get(label, label)


def to_contract(labels: dict) -> dict:
    """Rename a record's Loki labels to contract names, contract fields first."""
    renamed = {contract_name(k): v for k, v in labels.items()}
    ordered = {k: renamed[k] for k in CONTRACT_FIELDS if k in renamed}
    ordered.update({k: v for k, v in sorted(renamed.items()) if k not in ordered})
    return ordered


def logql_value(value: str) -> str:
    """Quote a value for a LogQL string match, so an ID or SPIFFE ID can never change the query."""
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'
