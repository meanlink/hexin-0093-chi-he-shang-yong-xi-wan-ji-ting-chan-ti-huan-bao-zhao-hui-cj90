"""Run the service, inspect or invoke its commands, and replay the seeded demonstration."""
import argparse
from importlib import import_module
import json
import logging
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from runtime import auth, dispatch, gateway, services, storage, web
from runtime.errors import BusinessError


def parser():
    root = argparse.ArgumentParser(description=__doc__)
    root.add_argument("--database", help="Override the SQLite file for this invocation")
    commands = root.add_subparsers(dest="action", required=True)
    commands.add_parser("seed", help="Install demo records without resetting existing state")
    commands.add_parser("demo", help="Replay the business example in a temporary database")
    commands.add_parser("api", help="Serve the authenticated HTTP API")
    commands.add_parser("gateway", help="Forward HTTP traffic to the API container")
    call = commands.add_parser("call", help="Invoke a business command on the local database")
    call.add_argument("command")
    call.add_argument("--body", default="{}")
    call.add_argument("--role", choices=auth.ROLES, default="viewer")
    call.add_argument("--request-key")
    ls = commands.add_parser("commands", help="List operations for a role")
    ls.add_argument("--role", choices=auth.ROLES, default="viewer")
    for name, help_text in (("monitor", "Run a background operation"), ("health", "Check a background process")):
        runner = commands.add_parser(name, help=help_text)
        runner.add_argument("service", choices=services.JOBS)
    return root


def seed(path):
    module = import_module("domain.seed")
    with storage.transaction(path) as conn:
        result = module.seed(conn)
    return {"status": "seeded", "result": result}


def demo():
    module = import_module("domain.seed")
    with TemporaryDirectory(prefix="service-replay-") as directory:
        path = Path(directory) / "scenario.sqlite3"
        seed(path)
        with storage.transaction(path) as conn:
            return module.demo(conn)


def main(argv=None):
    args = parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    try:
        if args.action == "call":
            outcome = dispatch.invoke(args.command, json.loads(args.body), args.role, args.database, args.request_key)
        elif args.action == "commands":
            outcome = {"commands": dispatch.list_for(args.role)}
        elif args.action == "seed":
            outcome = seed(args.database)
        elif args.action == "demo":
            outcome = demo()
        elif args.action == "health":
            return 0 if services.healthy(args.service) else 1
        elif args.action == "monitor":
            services.monitor(args.service)
            return 0
        elif args.action == "api":
            seed(args.database)
            web.serve()
            return 0
        else:
            gateway.serve()
            return 0
        print(dispatch.canonical(outcome))
        return 0
    except (BusinessError, ValueError) as error:
        result = error.payload() if isinstance(error, BusinessError) else {"error": "invalid_input", "detail": str(error)}
        print(dispatch.canonical(result), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
