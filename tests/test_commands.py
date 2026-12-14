"""run and refused against a fake Loki that answers by stream selector, shaped like the live audit tenant."""

import json
import urllib.parse

from runaudit import cli, commands
from runaudit.client import Client
from runaudit.config import Config
from runaudit.timeutil import Window

AGENT = "spiffe://example.test/node-a/reader-agent"
RUN = "demo-run-1"
T0 = 1765574820 * 10**9


def stream(labels, offset_s, meta=None):
    return {"stream": labels, "values": [[str(T0 + offset_s * 10**9), "line", {"structuredMetadata": meta or {},
                                                                              "parsed": {}}]]}


def envoy(offset, method, path, decision, status, decision_id="-", request_id="", identity=AGENT, run=RUN,
          details="via_upstream"):
    return stream({"service_name": "egress-envoy"}, offset, {
        "event_name": "agent.policy.decision", "spiffe_id": identity, "agent_run_id": run,
        "agent_provider": "hetzner", "http_request_method": method, "url_template": path,
        "agent_policy_decision": decision, "http_response_status_code": status,
        "agent_policy_decision_id": decision_id, "http_request_id": request_id or f"req-{offset}",
        "envoy_response_code_details": details, "trace_id": f"trace{offset}"})


def opa(offset, decision, decision_id, request_id, run=RUN):
    return stream({"service_name": "egress-opa"}, offset, {
        "event_name": "agent.policy.evaluation", "agent_policy_decision": decision,
        "agent_policy_decision_id": decision_id, "http_request_id": request_id, "agent_run_id": run,
        "spiffe_id": AGENT})


ENVOY_ALL = [
    envoy(1, "GET", "/hetzner/v1/servers", "allow", "200", "d1"),
    envoy(2, "GET", "/hetzner/v1/firewalls", "allow", "200", "d2"),
    envoy(3, "DELETE", "/hetzner/v1/servers/{id}", "deny", "403", "d3", details="ext_authz_denied"),
    envoy(4, "GET", "/hetzner/v1/servers", "unauthenticated", "401", identity="-",
          details="jwt_authn_access_denied{Jwt_is_missing}"),
]
OPA_ALL = [opa(1, "allow", "d1", "req-1"), opa(2, "allow", "d2", "req-2"), opa(3, "deny", "d3", "req-3"),
           opa(9, "deny", "d9", "req-9")]
APPROVAL = stream({"service_name": "egress-approvals"}, 5, {
    "event_name": "agent.approval.requested", "spiffe_id": AGENT, "agent_run_id": RUN, "agent_approval_id": "ap-1"})
BAO = [
    stream({"service_name": "openbao"}, 6, {"event_name": "agent.secrets.request", "spiffe_id": AGENT,
                                            "agent_credential_ref": "kv/data/owner/admin",
                                            "agent_credential_operation": "read", "error_type": "permission denied"}),
    stream({"service_name": "openbao"}, 7, {"event_name": "agent.auth.login_failed", "agent_credential_ref":
                                            "auth/jwt/login", "error_type": "login_failed"}),
]


class FakeLoki:
    def __init__(self):
        self.queries = []

    def __call__(self, request, timeout=None):
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(request.full_url).query)["query"][0]
        self.queries.append(query)
        if query.startswith('{service_name=~"egress-envoy|egress-opa|egress-approvals"}'):
            result = ENVOY_ALL + OPA_ALL + [APPROVAL]
        elif query.startswith('{service_name="egress-envoy"}'):
            result = ENVOY_ALL[2:]
        elif query.startswith('{service_name="egress-opa"}'):
            result = [s for s in OPA_ALL if s["values"][0][2]["structuredMetadata"]["agent_policy_decision"] == "deny"]
        elif query.startswith('{service_name=~"openbao|openbao-lease-audit"}'):
            result = BAO
        else:
            raise AssertionError(query)
        body = json.dumps({"status": "success", "data": {"resultType": "streams", "result": result}}).encode()

        class R:
            def read(self):
                return body

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        return R()


def client(fake):
    return Client(Config(grafana_url="https://grafana.example", grafana_token="t"), fake)


WINDOW = Window.last("1h", now=T0 / 1e9 + 60)


def test_run_lists_calls_in_order_with_summary():
    fake = FakeLoki()
    result = commands.run(client(fake), RUN, WINDOW)
    assert fake.queries == ['{service_name=~"egress-envoy|egress-opa|egress-approvals"} | agent_run_id="demo-run-1"']
    s = result.summary
    assert (s["calls"], s["allowed"], s["denied"], s["unauthenticated"], s["approvals"]) == (4, 2, 1, 1, 1)
    assert s["identities"] == [AGENT] and s["providers"] == ["hetzner"]
    assert [i["event"] for i in result.items] == ["call"] * 4 + ["agent.approval.requested"]
    delete = result.items[2]
    assert delete["http.request.method"] == "DELETE" and delete["opa.decision"] == "deny"
    assert delete["reason"] == "ext_authz_denied" and delete["trace_id"] == "trace3"
    assert result.items[3]["spiffe.id"] is None  # Envoy's "-" is dropped
    assert any("1 OPA decision(s) had no matching proxy record" in n for n in result.notes)
    assert result.grafana_url.endswith("&var-run=demo-run-1")


def test_run_id_cannot_inject_logql():
    fake = FakeLoki()
    commands.run(client(fake), 'x"} or {a="b', WINDOW)
    assert fake.queries[0].endswith('| agent_run_id="x\\"} or {a=\\"b"')


def test_refused_combines_proxy_and_openbao():
    fake = FakeLoki()
    result = commands.refused(client(fake), WINDOW)
    s = result.summary
    assert (s["refused"], s["denied_by_policy"], s["no_identity"], s["openbao_refusals"], s["failed_logins"]) == \
        (4, 1, 1, 1, 1)
    assert s["by_identity"] == {AGENT: 2, "(no identity)": 2}
    assert fake.queries[0] == '{service_name="egress-envoy"} | agent_policy_decision=~"deny|unauthenticated"'
    assert fake.queries[2].endswith('| error_type!=""')
    assert "agent\\\\.secrets\\\\.request" in fake.queries[2]
    bao = [i for i in result.items if i["event"] == "agent.secrets.request"][0]
    assert bao["agent.credential.ref"] == "kv/data/owner/admin" and bao["reason"] == "permission denied"


def test_refused_by_run_skips_openbao_and_says_so():
    fake = FakeLoki()
    result = commands.refused(client(fake), WINDOW, spiffe_id=AGENT, run_id=RUN)
    assert len(fake.queries) == 2
    assert all(f'spiffe_id="{AGENT}"' in q and 'agent_run_id="demo-run-1"' in q for q in fake.queries)
    assert any("OpenBao refusals are left out" in n for n in result.notes)


def test_cli_run_text_and_json(capsys, no_config, monkeypatch):
    monkeypatch.setenv("RUNAUDIT_GRAFANA_URL", "https://grafana.example")
    monkeypatch.setenv("RUNAUDIT_GRAFANA_TOKEN", "t")
    monkeypatch.setattr(commands, "run", lambda c, r, w: commands.Result("run", w, {"run": r}, [{"time": "t",
                                                                                         "event": "call"}]))
    assert cli.main(["run", RUN, "--since", "2d"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert out.startswith("run: ") and "(2d)" in out and "run: demo-run-1" in out
    assert cli.main(["--json", "run", RUN]) == cli.EXIT_OK
    assert json.loads(capsys.readouterr().out)["summary"] == {"run": RUN}


def test_cli_bad_since_and_query_error(capsys, no_config, monkeypatch):
    monkeypatch.setenv("RUNAUDIT_GRAFANA_URL", "https://grafana.example")
    monkeypatch.setenv("RUNAUDIT_GRAFANA_TOKEN", "t")
    assert cli.main(["refused", "--since", "soon"]) == cli.EXIT_USAGE

    def boom(*a, **k):
        raise cli.QueryError("loki (grafana mode): HTTP 401")
    monkeypatch.setattr(commands, "refused", boom)
    assert cli.main(["refused"]) == cli.EXIT_QUERY
    assert "HTTP 401" in capsys.readouterr().err


def test_people_are_masked_and_errors_shortened():
    assert commands._person("oidc-someone@example.com") == "<person>"
    assert commands._person("spiffe://example.test/a") == "spiffe://example.test/a"
    assert commands._reason("1 error occurred:\n\t* permission denied\n\n") == "permission denied"
    assert commands._reason("ext_authz_denied") == "ext_authz_denied"
    assert commands._reason(None) is None


def test_refused_masks_person_in_items_and_summary(monkeypatch):
    person = stream({"service_name": "openbao"}, 8, {"event_name": "agent.secrets.request", "error_type":
                                                     "1 error occurred:\n\t* permission denied",
                                                     "agent_on_behalf_of": "oidc-someone@example.com",
                                                     "agent_credential_ref": "sys/audit"})
    monkeypatch.setattr(f"{__name__}.BAO", BAO + [person])
    result = commands.refused(client(FakeLoki()), WINDOW)
    assert "someone@example.com" not in json.dumps(result.to_dict())
    row = [i for i in result.items if i.get("agent.credential.ref") == "sys/audit"][0]
    assert row["spiffe.id"] == "<person>" and row["reason"] == "permission denied"
