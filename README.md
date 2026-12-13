# keyless

**Ask the audit trail what AI agents did, what they were allowed to do, and what it cost.**

keyless is a command-line tool and (soon) an MCP server for agent platforms where agents never hold keys: each agent
has a workload identity (SPIFFE), every outbound call goes through a policy-checking proxy, and credentials are issued
and audited centrally. It reads the audit trail those components write to Loki, Tempo and Prometheus, and answers
questions about agents directly instead of making you write LogQL.

> Status: **step 2 of the rebuild** (`run` and `refused`). This package was `adjoint-lgtm-observe`, a general LGTM + Kafka CLI.
> It is being rebuilt around agent questions. The question commands land in the next releases.

## Questions it answers

| Command | Question | Status |
|---------|----------|--------|
| `keyless run <run-id>` | What did this run do, in order: proxied calls, policy decisions, approvals | **available** |
| `keyless access <spiffe-id>` | What was this identity granted, what did it actually call, and what is unused | planned |
| `keyless refused` | Which calls were refused or had no identity, plus refused OpenBao requests and failed logins | **available** |
| `keyless cost` | What runs and models cost, against the monthly budget | planned |
| `keyless mcp` | The same four questions as read-only MCP tools for agents | planned |
| `keyless status` | Can keyless reach Loki, Tempo and Prometheus | **available** |
| `keyless config` | The settings in use (the token is never shown) | **available** |

Every command takes `--json` and prints one shape (`"schema": "keyless/v1"`) with the field names of the telemetry
contract (`spiffe.id`, `agent.run.id`, `agent.policy.decision`, `url.template`, ...), plus a link to the matching
Grafana dashboard so a person can check what an agent was told.

Examples:

```bash
keyless run demo-keyless-20261212T212709Z --since 2d
keyless refused --since 24h
keyless refused --id spiffe://example.test/node-a/reader-agent --json
```

`run` needs the agent to send its run id in the `x-agent-run-id` header. OpenBao records carry no run id, so
credential reads are not part of `run`, and `refused --run` leaves OpenBao out.

## Install

```bash
pip install keyless        # not published under this name yet; see Releasing
uv tool install keyless
```

No runtime dependencies beyond the Python standard library (3.10+).

## Configure

keyless only reads. It reaches the stores one of two ways.

**Through Grafana (default).** Loki and Tempo usually sit inside the cluster; Grafana is already reachable and signs
callers in. keyless calls Grafana's data source proxy with a service-account token (Viewer role):

```bash
export KEYLESS_GRAFANA_URL=https://grafana.example.ts.net
export KEYLESS_GRAFANA_TOKEN_FILE=/run/secrets/keyless-grafana   # or KEYLESS_GRAFANA_TOKEN
keyless status
```

Data source uids default to `loki-audit`, `tempo` and `prometheus`; change them with `KEYLESS_LOKI_UID`,
`KEYLESS_TEMPO_UID`, `KEYLESS_PROMETHEUS_UID`.

**Direct.** For jobs inside the cluster or over `kubectl port-forward`. Loki gets `X-Scope-OrgID: audit`
(`KEYLESS_LOKI_TENANT` to change it):

```bash
export KEYLESS_MODE=direct
export KEYLESS_LOKI_URL=http://loki.monitoring.svc.cluster.local:3100
export KEYLESS_TEMPO_URL=http://tempo.monitoring.svc.cluster.local:3200
export KEYLESS_PROMETHEUS_URL=http://prometheus.monitoring.svc.cluster.local:9090
```

Non-secret settings can also live in `~/.config/keyless.json` (or the file named by `KEYLESS_CONFIG`), using the
same names in lower case without the prefix. A token in that file is refused: tokens come from the environment or a
token file only. `KEYLESS_TIMEOUT` sets the per-request timeout in seconds (default 15).

Exit codes: `0` success, `1` a store could not be reached or refused the query, `2` settings or usage error.

## Development

```bash
uv sync --all-extras --dev
uv run pytest
uv run ruff check src/ tests/
```

## Releasing

Push a `v*` tag that matches `version` in `pyproject.toml` and `__version__` in `src/keyless/__init__.py`. The
`Publish to PyPI` workflow (`.github/workflows/release.yml`) checks the match, builds with `uv build`, and publishes
with PyPI Trusted Publishing (environment `pypi`). Before the first release as `keyless`, add a pending trusted
publisher for the `keyless` project on PyPI: owner `Adjoint-uk`, repository `lgtm-observe`, workflow `release.yml`,
environment `pypi`.

## License

Apache 2.0 - [Adjoint Ltd](https://adjoint.uk)
