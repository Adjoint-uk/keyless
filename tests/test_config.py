import json

import pytest

from runaudit.config import Config, load


def test_defaults_point_at_grafana_and_audit_tenant(no_config):
    cfg = load(env={})
    assert cfg.mode == "grafana"
    assert cfg.loki_uid == "loki-audit"
    assert cfg.tempo_uid == "tempo"
    assert cfg.loki_tenant == "audit"
    assert cfg.timeout == 15


def test_defaults_are_not_usable_until_configured():
    problems = Config().check()
    assert any("RUNAUDIT_GRAFANA_URL" in p for p in problems)
    assert any("token" in p for p in problems)


def test_env_overrides_file(tmp_path):
    path = tmp_path / "runaudit.json"
    path.write_text(json.dumps({"grafana_url": "https://file.example/", "timeout": 5}))
    cfg = load(path=path, env={"RUNAUDIT_GRAFANA_URL": "https://env.example", "RUNAUDIT_GRAFANA_TOKEN": "t"})
    assert cfg.grafana_url == "https://env.example"
    assert cfg.timeout == 5
    assert cfg.check() == []


def test_trailing_slash_is_removed(tmp_path):
    cfg = load(path=tmp_path / "none.json", env={"RUNAUDIT_GRAFANA_URL": "https://g.example/"})
    assert cfg.grafana_url == "https://g.example"


def test_token_in_file_is_refused(tmp_path):
    path = tmp_path / "runaudit.json"
    path.write_text(json.dumps({"grafana_token": "secret"}))
    with pytest.raises(ValueError, match="keep the token out of files"):
        load(path=path, env={})


def test_token_file(tmp_path):
    token = tmp_path / "token"
    token.write_text("abc\n")
    cfg = load(path=tmp_path / "none.json", env={"RUNAUDIT_GRAFANA_TOKEN_FILE": str(token)})
    assert cfg.grafana_token == "abc"


def test_redacted_never_shows_token():
    cfg = Config(grafana_token="very-secret")
    assert "very-secret" not in json.dumps(cfg.redacted())
    assert cfg.redacted()["grafana_token"] == "set"


def test_direct_mode_needs_urls():
    problems = Config(mode="direct").check()
    assert len(problems) == 3


def test_bad_mode_and_timeout(tmp_path):
    assert Config(mode="other").check()
    with pytest.raises(ValueError, match="timeout"):
        load(path=tmp_path / "none.json", env={"RUNAUDIT_TIMEOUT": "soon"})
