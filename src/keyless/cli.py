"""keyless command line.

Step 1 of the rebuild plan ships the core only: settings, the read-only client and the output shape, with
``config`` and ``status``. The question commands (run, access, refused, cost) and ``mcp`` come in later steps.
"""

from __future__ import annotations

import argparse
import sys

from . import __version__
from . import config as config_mod
from .client import Client
from .result import Result, dashboard_url, render_json, render_text

EXIT_OK, EXIT_QUERY, EXIT_USAGE = 0, 1, 2


def _emit(result: Result, as_json: bool) -> None:
    print(render_json(result) if as_json else render_text(result))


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


def build_parser() -> argparse.ArgumentParser:
    # --json works before or after the command. The command's copy uses SUPPRESS so it cannot reset a --json given
    # before the command back to False.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help="print the result as JSON (schema keyless/v1)")

    parser = argparse.ArgumentParser(
        prog="keyless",
        description="Ask the audit trail what agents did, what they were allowed, and what it cost.",
    )
    parser.add_argument("--json", action="store_true", help="print the result as JSON (schema keyless/v1)")
    parser.add_argument("--version", action="version", version=f"keyless {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    sub.add_parser("config", parents=[common], help="show the settings in use (the token is never shown)")
    sub.add_parser("status", parents=[common], help="check that Loki, Tempo and Prometheus answer")
    return parser


COMMANDS = {"config": cmd_config, "status": cmd_status}


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return EXIT_USAGE
    try:
        cfg = config_mod.load()
    except ValueError as e:
        print(f"keyless: {e}", file=sys.stderr)
        return EXIT_USAGE
    try:
        return COMMANDS[args.command](cfg, args)
    except ValueError as e:
        print(f"keyless: {e}", file=sys.stderr)
        return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main())
