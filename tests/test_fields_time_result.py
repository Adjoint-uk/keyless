import json

import pytest

from runaudit.fields import contract_name, logql_value, loki_label, to_contract
from runaudit.result import Result, dashboard_url, render_json, render_text
from runaudit.timeutil import Window, parse_duration


def test_label_round_trip():
    assert loki_label("agent.run.id") == "agent_run_id"
    assert contract_name("agent_run_id") == "agent.run.id"
    assert contract_name("custom_label") == "custom_label"


def test_to_contract_orders_contract_fields_first():
    out = to_contract({"zzz": 1, "agent_run_id": "r", "event_name": "e"})
    assert list(out) == ["event.name", "agent.run.id", "zzz"]


def test_logql_value_cannot_break_out_of_the_string():
    assert logql_value('a"} or {x="') == '"a\\"} or {x=\\""'
    assert logql_value("back\\slash") == '"back\\\\slash"'


@pytest.mark.parametrize("text,seconds", [("30s", 30), ("90m", 5400), ("24h", 86400), ("7d", 604800),
                                          ("2w", 1209600)])
def test_parse_duration(text, seconds):
    assert parse_duration(text) == seconds


@pytest.mark.parametrize("text", ["", "7", "0h", "1y", "-3d"])
def test_parse_duration_rejects(text):
    with pytest.raises(ValueError):
        parse_duration(text)


def test_window():
    w = Window.last("1h", now=1765574830)
    assert w.seconds == 3600
    assert w.to_dict() == {"since": "1h", "start": "2025-12-12T20:27:10Z", "end": "2025-12-12T21:27:10Z"}


def test_json_shape():
    w = Window.last("1h", now=1765574830)
    r = Result("refused", w, summary={"refused": 1}, items=[{"spiffe.id": "x"}], notes=["n"],
               grafana_url="https://g/d/credentials")
    data = json.loads(render_json(r))
    assert data["schema"] == "runaudit/v1"
    assert list(data) == ["schema", "command", "window", "summary", "items", "notes", "grafana_url"]


def test_text_table_and_empty():
    w = Window.last("1h", now=1765574830)
    text = render_text(Result("x", w, items=[{"a": 1, "b": None}, {"a": 22, "b": {"k": 1}}]))
    assert "a   b" in text and '22  {"k":1}' in text and "1   -" in text
    assert "nothing found" in render_text(Result("x", w))


def test_dashboard_url():
    w = Window.last("1h", now=1765574830)
    url = dashboard_url("https://grafana.example", w, run="demo run")
    assert url == ("https://grafana.example/d/credentials?from=1765571230000&to=1765574830000"
                   "&var-run=demo+run")
    assert dashboard_url("") == ""
