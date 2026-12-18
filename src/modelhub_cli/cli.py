"""Command registration, JSON output, and process exit status for ModelHub."""

from __future__ import annotations

import argparse
from collections.abc import Iterable, Sequence
from importlib import import_module
import json
import os
import re
import sys
from typing import Any, Final, Protocol

from . import __version__


COMMAND_MODULES: Final = ("manifest", "pin", "repo", "commit", "reputation", "staking")


class CommandModule(Protocol):
    """The only interface required from a command module or a test stand-in."""

    def register(
        self, subparsers: argparse._SubParsersAction[argparse.ArgumentParser]
    ) -> object:
        """Install command leaves with a callable ``handler`` default."""
        ...


def _safe_error(message: str) -> str:
    """Keep known credentials and possible raw EOA keys out of diagnostics."""
    for name in ("MODELHUB_PRIVATE_KEY", "MODELHUB_IPFS_TOKEN"):
        secret = os.environ.get(name)
        if secret:
            message = message.replace(secret, "[redacted]")
    # Also covers a key in an exception from a caller-injected account. Public
    # bytes32 hashes in errors are conservatively redacted by the same rule.
    message = re.sub(r"(?i)(?<![0-9a-f])(?:0x)?[0-9a-f]{64}(?![0-9a-f])", "[redacted]", message)
    return " ".join(message.splitlines())


class _Parser(argparse.ArgumentParser):
    """Apply exact option matching to every nested command parser."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs["allow_abbrev"] = False
        super().__init__(*args, **kwargs)

    def error(self, message: str) -> None:
        super().error(_safe_error(message))


def build_parser(modules: Iterable[CommandModule] | None = None) -> argparse.ArgumentParser:
    """Build ``modelhub``; supplied modules replace all default imports.

    Each module registers its own leaves and ``handler(args) -> dict``. An empty
    iterable deliberately registers no commands, which is useful for tests.
    """
    parser = _Parser(prog="modelhub", description="Model hub CLI for Ethereum Sepolia")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)
    if modules is None:
        modules = (import_module(f"modelhub_cli.{name}") for name in COMMAND_MODULES)
    for module in modules:
        module.register(subparsers)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Dispatch once, printing JSON or a concise error without a traceback.

    Returns 1 for an explicit ``ok: false`` or an expected operational error,
    otherwise 0. Argparse retains its usual SystemExit for help/version (0) and
    usage errors (2). ``None`` reads arguments from ``sys.argv``.
    """
    try:
        parser = build_parser()
        args = parser.parse_args(argv)
        if not callable(getattr(args, "handler", None)):
            parser.error("a command with a handler is required")
        result = args.handler(args)
        print(json.dumps(result, indent=2))
        return 1 if result.get("ok") is False else 0
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"error: {_safe_error(str(exc))}", file=sys.stderr)
        return 1
