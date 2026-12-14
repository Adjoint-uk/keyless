"""runaudit command line.

Commands so far: ``run`` and ``refused`` (step 2), ``config`` and ``status`` (step 1). ``access``, ``cost`` and
``mcp`` come in later steps.
"""

from __future__ import annotations

import argparse
import sys

from . import __version__, commands
from . import config as config_mod
from .client import Client, QueryError
from .result import Result, dashboard_url, render_json, render_text
from .timeutil import Window

EXIT_OK, EXIT_QUERY, EXIT_USAGE = 0, 1, 2


RUN_COLUMNS = ["time", "event", "spiffe.id", "http.request.method", "url.template", "agent.policy.decision",
               "http.response.status_code", "trace_id"]
REFUSED_COLUMNS = ["time", "event", "spiffe.id", "http.request.method", "url.template", "agent.credential.ref",
                   "reason"]


def _emit(result: Result, as_json: bool, columns: list[str] | None = None) -> None:
    print(render_json(result) if as_json else render_text(result, columns))


def cmd_config(cfg: config_mod.Config, args) -> int:
    problems = cfg.check()
    result = Result("config", summary={"usable": not problems}, items=[
        {"setting": k, "value": v} for k, v in cfg.redacted().items()
    ], notes=problems)
    _emit(result, args.json)
    return EXIT_OK if not problems else EXIT_USAGE


def cmd_status(cfg: config_mod.Config, args) -> int:
    client = Client(cfg)
    checks = client.ping()
    ok = all(v == "ok" for v in checks.values())
    result = Result(
        "status",
        summary={"mode": cfg.mode, "all_reachable": ok},
        items=[{"store": k, "state": v} for k, v in checks.items()],
        grafana_url=dashboard_url(cfg.grafana_url),
    )
    _emit(result, args.json)
    return EXIT_OK if ok else EXIT_QUERY


def cmd_run(cfg: config_mod.Config, args) -> int:
    result = commands.run(Client(cfg), args.run_id, Window.last(args.since))
    _emit(result, args.json, RUN_COLUMNS)
    return EXIT_OK


def cmd_refused(cfg: config_mod.Config, args) -> int:
    result = commands.refused(Client(cfg), Window.last(args.since), spiffe_id=args.id or "", run_id=args.run or "")
    _emit(result, args.json, REFUSED_COLUMNS)
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    # --json works before or after the command. The command's copy uses SUPPRESS so it cannot reset a --json given
    # before the command back to False.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help="print the result as JSON (schema runaudit/v1)")

    parser = argparse.ArgumentParser(
        prog="runaudit",
        description="Ask the audit trail what agents did, what they were allowed, and what it cost.",
    )
    parser.add_argument("--json", action="store_true", help="print the result as JSON (schema runaudit/v1)")
    parser.add_argument("--version", action="version", version=f"runaudit {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    sub.add_parser("config", parents=[common], help="show the settings in use (the token is never shown)")
    sub.add_parser("status", parents=[common], help="check that Loki, Tempo and Prometheus answer")

    p = sub.add_parser("run", parents=[common], help="what one agent run did, call by call")
    p.add_argument("run_id", help="the run id the agent sent as x-agent-run-id")
    p.add_argument("--since", default="7d", help="how far back to look (default 7d)")

    p = sub.add_parser("refused", parents=[common], help="calls refused or without identity, failed OpenBao requests")
    p.add_argument("--since", default="24h", help="how far back to look (default 24h)")
    p.add_argument("--id", metavar="SPIFFE_ID", help="only this identity")
    p.add_argument("--run", metavar="RUN_ID", help="only this run")
    return parser


COMMANDS = {"config": cmd_config, "status": cmd_status, "run": cmd_run, "refused": cmd_refused}


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return EXIT_USAGE
    try:
        cfg = config_mod.load()
    except ValueError as e:
        print(f"runaudit: {e}", file=sys.stderr)
        return EXIT_USAGE
    try:
        return COMMANDS[args.command](cfg, args)
    except ValueError as e:
        print(f"runaudit: {e}", file=sys.stderr)
        return EXIT_USAGE
    except QueryError as e:
        print(f"runaudit: {e}", file=sys.stderr)
        return EXIT_QUERY


if __name__ == "__main__":
    sys.exit(main())
