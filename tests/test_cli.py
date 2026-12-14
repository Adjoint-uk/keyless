import json

from runaudit import cli


def test_no_command_prints_help(capsys, no_config):
    assert cli.main([]) == cli.EXIT_USAGE
    assert "usage: runaudit" in capsys.readouterr().out


def test_config_json_hides_token(capsys, no_config, monkeypatch):
    monkeypatch.setenv("RUNAUDIT_GRAFANA_URL", "https://grafana.example")
    monkeypatch.setenv("RUNAUDIT_GRAFANA_TOKEN", "very-secret")
    assert cli.main(["config", "--json"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "very-secret" not in out
    data = json.loads(out)
    assert data["schema"] == "runaudit/v1" and data["summary"] == {"usable": True}


def test_config_reports_what_is_missing(capsys, no_config):
    assert cli.main(["--json", "config"]) == cli.EXIT_USAGE
    assert any("RUNAUDIT_GRAFANA_URL" in n for n in json.loads(capsys.readouterr().out)["notes"])


def test_status_without_settings_is_a_usage_error(capsys, no_config):
    assert cli.main(["status"]) == cli.EXIT_USAGE
    assert "RUNAUDIT_GRAFANA_URL" in capsys.readouterr().err


def test_status_reports_each_store(capsys, no_config, monkeypatch):
    monkeypatch.setenv("RUNAUDIT_GRAFANA_URL", "https://grafana.example")
    monkeypatch.setenv("RUNAUDIT_GRAFANA_TOKEN", "t")
    monkeypatch.setattr(cli.Client, "ping", lambda self: {"loki": "ok", "prometheus": "ok", "tempo": "ok"})
    assert cli.main(["status", "--json"]) == cli.EXIT_OK
    data = json.loads(capsys.readouterr().out)
    assert data["summary"] == {"mode": "grafana", "all_reachable": True}
    assert data["grafana_url"] == "https://grafana.example/d/credentials"


def test_bad_config_file(capsys, no_config):
    (no_config / "runaudit.json").write_text("{not json")
    assert cli.main(["config"]) == cli.EXIT_USAGE
    assert "cannot read" in capsys.readouterr().err
