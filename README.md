# runaudit

**Ask the audit trail what AI agents did, what they were allowed to do, and what it cost.**

runaudit is a command-line tool and (soon) an MCP server for agent platforms where agents never hold keys: each agent
has a workload identity (SPIFFE), every outbound call goes through a policy-checking proxy, and credentials are issued
and audited centrally. It reads the audit trail those components write to Loki, Tempo and Prometheus, and answers
questions about agents directly instead of making you write LogQL.

> Status: **step 2 of the rebuild** (`run` and `refused`). This package was `adjoint-lgtm-observe`, a general LGTM + Kafka CLI.
> It is being rebuilt around agent questions. The question commands land in the next releases.

## Questions it answers

| Command | Question | Status |
|---------|----------|--------|
| `runaudit run <run-id>` | What did this run do, in order: proxied calls, policy decisions, approvals | **available** |
| `runaudit access <spiffe-id>` | What was this identity granted, what did it actually call, and what is unused | planned |
| `runaudit refused` | Which calls were refused or had no identity, plus refused OpenBao requests and failed logins | **available** |
| `runaudit cost` | What runs and models cost, against the monthly budget | planned |
| `runaudit mcp` | The same four questions as read-only MCP tools for agents | planned |
| `runaudit status` | Can runaudit reach Loki, Tempo and Prometheus | **available** |
| `runaudit config` | The settings in use (the token is never shown) | **available** |

Every command takes `--json` and prints one shape (`"schema": "runaudit/v1"`) with the field names of the telemetry
contract (`spiffe.id`, `agent.run.id`, `agent.policy.decision`, `url.template`, ...), plus a link to the matching
Grafana dashboard so a person can check what an agent was told.

Examples:

```bash
runaudit run demo-keyless-20261212T212709Z --since 2d
runaudit refused --since 24h
runaudit refused --id spiffe://example.test/node-a/reader-agent --json
```

`run` needs the agent to send its run id in the `x-agent-run-id` header. OpenBao records carry no run id, so
credential reads are not part of `run`, and `refused --run` leaves OpenBao out.

## Install

```bash
pip install runaudit
uv tool install runaudit
```

No runtime dependencies beyond the Python standard library (3.10+).

## Configure

runaudit only reads. It reaches the stores one of two ways.

**Through Grafana (default).** Loki and Tempo usually sit inside the cluster; Grafana is already reachable and signs
callers in. runaudit calls Grafana's data source proxy with a service-account token (Viewer role):

```bash
export RUNAUDIT_GRAFANA_URL=https://grafana.example.ts.net
export RUNAUDIT_GRAFANA_TOKEN_FILE=/run/secrets/runaudit-grafana   # or RUNAUDIT_GRAFANA_TOKEN
runaudit status
```

Data source uids default to `loki-audit`, `tempo` and `prometheus`; change them with `RUNAUDIT_LOKI_UID`,
`RUNAUDIT_TEMPO_UID`, `RUNAUDIT_PROMETHEUS_UID`.

**Direct.** For jobs inside the cluster or over `kubectl port-forward`. Loki gets `X-Scope-OrgID: audit`
(`RUNAUDIT_LOKI_TENANT` to change it):

```bash
export RUNAUDIT_MODE=direct
export RUNAUDIT_LOKI_URL=http://loki.monitoring.svc.cluster.local:3100
export RUNAUDIT_TEMPO_URL=http://tempo.monitoring.svc.cluster.local:3200
export RUNAUDIT_PROMETHEUS_URL=http://prometheus.monitoring.svc.cluster.local:9090
```

Non-secret settings can also live in `~/.config/runaudit.json` (or the file named by `RUNAUDIT_CONFIG`), using the
same names in lower case without the prefix. A token in that file is refused: tokens come from the environment or a
token file only. `RUNAUDIT_TIMEOUT` sets the per-request timeout in seconds (default 15).

Exit codes: `0` success, `1` a store could not be reached or refused the query, `2` settings or usage error.

## Development

```bash
uv sync --all-extras --dev
uv run pytest
uv run ruff check src/ tests/
```

## Releasing

Push a `v*` tag that matches `version` in `pyproject.toml` and `__version__` in `src/runaudit/__init__.py`. The
`Publish to PyPI` workflow (`.github/workflows/release.yml`) checks the match, builds with `uv build`, and publishes
with PyPI Trusted Publishing (environment `pypi`). Before the first release as `runaudit`, add a pending trusted
publisher for the `runaudit` project on PyPI: owner `Adjoint-uk`, repository `runaudit`, workflow `release.yml`,
environment `pypi`.

## License

Apache 2.0 - [Adjoint Ltd](https://adjoint.uk)
