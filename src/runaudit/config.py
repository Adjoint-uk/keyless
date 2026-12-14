"""Settings: built-in defaults, then ~/.config/runaudit.json, then RUNAUDIT_* environment variables.

Two ways to reach the stores (plan, "Reaching the stores"):

- ``grafana`` (default): through Grafana's data source proxy, with a Grafana service-account token. Loki and Tempo
  are ClusterIP services, and Grafana is the one door that is already on the tailnet with its own sign-in.
- ``direct``: straight to Loki, Tempo and Prometheus URLs, for jobs inside the cluster or over kubectl port-forward.
  Loki is multi-tenant, so direct mode sends ``X-Scope-OrgID`` with the audit tenant.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path

MODES = ("grafana", "direct")

# Grafana data source uids, as provisioned in adjoint-infra k8s/monitoring/grafana-datasources-logs-traces.yaml
DEFAULT_UIDS = {"loki": "loki-audit", "tempo": "tempo", "prometheus": "prometheus"}


@dataclass
class Config:
    mode: str = "grafana"
    grafana_url: str = ""
    grafana_token: str = ""
    loki_uid: str = DEFAULT_UIDS["loki"]
    tempo_uid: str = DEFAULT_UIDS["tempo"]
    prometheus_uid: str = DEFAULT_UIDS["prometheus"]
    loki_url: str = ""
    tempo_url: str = ""
    prometheus_url: str = ""
    loki_tenant: str = "audit"
    timeout: int = 15

    def check(self) -> list[str]:
        """Return what is missing or wrong, as messages a person can act on. Empty means usable."""
        problems = []
        if self.mode not in MODES:
            problems.append(f"mode must be one of {', '.join(MODES)}, not {self.mode!r}")
        elif self.mode == "grafana":
            if not self.grafana_url:
                problems.append("grafana mode needs RUNAUDIT_GRAFANA_URL")
            if not self.grafana_token:
                problems.append(
                    "grafana mode needs a token: RUNAUDIT_GRAFANA_TOKEN or RUNAUDIT_GRAFANA_TOKEN_FILE"
                )
        else:
            for name in ("loki_url", "tempo_url", "prometheus_url"):
                if not getattr(self, name):
                    problems.append(f"direct mode needs RUNAUDIT_{name.upper()}")
        if self.timeout <= 0:
            problems.append("timeout must be a positive number of seconds")
        return problems

    def redacted(self) -> dict:
        """Settings as a dict, safe to print: the token is never shown."""
        data = asdict(self)
        data["grafana_token"] = "set" if self.grafana_token else ""
        return data


def default_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "runaudit.json"


def load(path: Path | None = None, env: dict | None = None) -> Config:
    """Build a Config. A file or env value that is set wins over the one before it."""
    env = os.environ if env is None else env
    config = Config()
    known = {f.name: f.type for f in fields(Config)}

    path = Path(env["RUNAUDIT_CONFIG"]) if "RUNAUDIT_CONFIG" in env else (path or default_path())
    if path.exists():
        try:
            data = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError) as e:
            raise ValueError(f"cannot read {path}: {e}") from e
        if not isinstance(data, dict):
            raise ValueError(f"{path} must hold a JSON object")
        if "grafana_token" in data:
            raise ValueError(
                f"{path} holds grafana_token; keep the token out of files and use "
                "RUNAUDIT_GRAFANA_TOKEN or RUNAUDIT_GRAFANA_TOKEN_FILE"
            )
        for key, value in data.items():
            if key in known:
                setattr(config, key, value)

    for name in known:
        value = env.get(f"RUNAUDIT_{name.upper()}")
        if value is not None and value != "":
            setattr(config, name, value)

    token_file = env.get("RUNAUDIT_GRAFANA_TOKEN_FILE")
    if token_file and not config.grafana_token:
        try:
            config.grafana_token = Path(token_file).read_text().strip()
        except OSError as e:
            raise ValueError(f"cannot read RUNAUDIT_GRAFANA_TOKEN_FILE: {e}") from e

    try:
        config.timeout = int(config.timeout)
    except (TypeError, ValueError) as e:
        raise ValueError(f"timeout must be a whole number of seconds, not {config.timeout!r}") from e
    for name in ("grafana_url", "loki_url", "tempo_url", "prometheus_url"):
        setattr(config, name, str(getattr(config, name)).rstrip("/"))
    return config
