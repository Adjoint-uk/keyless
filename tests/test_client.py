import urllib.error
import urllib.parse

import pytest

from runaudit.client import Client, QueryError, parse_loki_streams, parse_series
from runaudit.config import Config

from .conftest import FakeOpener, fixture

GRAFANA = Config(grafana_url="https://grafana.example", grafana_token="tok")
DIRECT = Config(mode="direct", loki_url="http://loki:3100", tempo_url="http://tempo:3200",
                prometheus_url="http://prom:9090")


def test_grafana_mode_goes_through_datasource_proxy_with_token():
    opener = FakeOpener(fixture("loki_streams.json"))
    Client(GRAFANA, opener).loki_logs('{service_name="egress-envoy"}', 1, 2)
    request, timeout = opener.requests[0]
    assert request.full_url.startswith(
        "https://grafana.example/api/datasources/proxy/uid/loki-audit/loki/api/v1/query_range?")
    assert request.get_header("Authorization") == "Bearer tok"
    assert request.get_header("X-scope-orgid") is None
    assert request.get_method() == "GET"
    assert timeout == 15


def test_direct_mode_sends_audit_tenant_header():
    opener = FakeOpener(fixture("loki_streams.json"))
    Client(DIRECT, opener).loki_logs("{}", 1, 2)
    request, _ = opener.requests[0]
    assert request.full_url.startswith("http://loki:3100/loki/api/v1/query_range?")
    assert request.get_header("X-scope-orgid") == "audit"
    assert request.get_header("Authorization") is None


def test_query_params_are_encoded():
    opener = FakeOpener(fixture("loki_streams.json"))
    query = '{service_name="egress-envoy"} | agent_run_id="a b&c"'
    Client(GRAFANA, opener).loki_logs(query, 10, 20, limit=5, direction="backward")
    qs = urllib.parse.parse_qs(urllib.parse.urlsplit(opener.requests[0][0].full_url).query)
    assert qs == {"query": [query], "start": ["10"], "end": ["20"], "limit": ["5"], "direction": ["backward"]}


def test_streams_are_flattened_sorted_and_renamed():
    records = parse_loki_streams(fixture("loki_streams.json"))
    assert [r.fields["agent.policy.decision"] for r in records] == ["allow", "deny"]
    first = records[0]
    assert first.fields["spiffe.id"] == "spiffe://example.test/node-a/reader-agent"
    assert first.fields["url.template"] == "/hetzner/v1/servers"
    assert first.fields["trace_id"] == "4bf92f3577b34da6a3ce929d0e0e4736"
    assert first.fields["service.name"] == "egress-envoy"
    assert list(first.to_dict())[0] == "timestamp_ns"


def test_vector_series():
    series = parse_series(fixture("loki_vector.json"))
    assert [(s.labels["agent.policy.decision"], s.last) for s in series] == [("allow", 12.0), ("deny", 1.0)]


def test_failed_query_raises():
    with pytest.raises(QueryError, match="parse error"):
        parse_loki_streams({"status": "error", "error": "parse error"})


def test_metric_answer_where_logs_expected():
    with pytest.raises(QueryError, match="expected log lines"):
        parse_loki_streams(fixture("loki_vector.json"))


def test_http_401_hint_and_no_token_in_message():
    err = urllib.error.HTTPError("u", 401, "Unauthorized", {}, None)
    opener = FakeOpener(err)
    with pytest.raises(QueryError) as info:
        Client(GRAFANA, opener).prom_query("up")
    assert "401" in str(info.value) and "token missing or expired" in str(info.value)
    assert "tok" not in str(info.value).replace("token", "")


def test_unreachable_store():
    opener = FakeOpener(urllib.error.URLError("connection refused"))
    with pytest.raises(QueryError, match="cannot connect"):
        Client(DIRECT, opener).tempo_trace("abc")


def test_not_json():
    with pytest.raises(QueryError, match="not JSON"):
        Client(DIRECT, FakeOpener(b"<html>")).prom_query("up")


def test_incomplete_config_is_refused():
    with pytest.raises(ValueError, match="RUNAUDIT_GRAFANA_URL"):
        Client(Config())


def test_ping_reports_each_store():
    opener = FakeOpener({"status": "success", "data": []}, urllib.error.URLError("refused"),
                        {"traces": []})
    results = Client(GRAFANA, opener).ping()
    assert results["loki"] == "ok"
    assert "cannot connect" in results["prometheus"]
    assert results["tempo"] == "ok"
    assert opener.requests[1][0].full_url.startswith(
        "https://grafana.example/api/datasources/proxy/uid/prometheus/api/v1/query?")


def test_ping_tempo_in_direct_mode_uses_search():
    opener = FakeOpener({"status": "success", "data": []}, {"status": "success", "data": {}}, {"traces": []})
    assert Client(DIRECT, opener).ping() == {"loki": "ok", "prometheus": "ok", "tempo": "ok"}
    assert opener.requests[2][0].full_url == "http://tempo:3200/api/search?limit=1"


def test_tempo_trace_id_is_escaped():
    opener = FakeOpener({"batches": []})
    Client(DIRECT, opener).tempo_trace("../x")
    assert opener.requests[0][0].full_url == "http://tempo:3200/api/traces/..%2Fx"
