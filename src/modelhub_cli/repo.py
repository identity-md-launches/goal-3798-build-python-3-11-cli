"""The ``repo create`` command for ModelRegistry."""

from __future__ import annotations

import argparse
import re
from enum import IntEnum
from typing import Any

from .manifest import SLUG_PATTERN
from .options import TransactionMode, add_chain_options


class Relation(IntEnum):
    """Model relations with their on-chain uint8 values (docs/contracts.md)."""

    BASE = 0
    FINETUNE = 1
    QUANTIZED = 2
    ADAPTER = 3
    MERGE = 4


def register(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register the ``repo create`` argparse command."""
    repo = subparsers.add_parser("repo", help="manage model repositories")
    commands = repo.add_subparsers(dest="repo_command", required=True)
    create = commands.add_parser("create", help="create a repository on ModelRegistry")
    create.add_argument("--slug", required=True, help="unique name, 3-96 ASCII bytes")
    create.add_argument("--relation", required=True, choices=[r.name for r in Relation])
    create.add_argument("--base-repo-id", metavar="0x...",
                        help="existing base repository, required unless --relation is BASE")
    add_chain_options(create, write=True)
    create.set_defaults(handler=_handle_create)


def _base_id(relation: Relation, value: str | None) -> bytes:
    """Return the base ID, or the all-zero sentinel for BASE."""
    if relation is Relation.BASE:
        if value is not None:
            raise ValueError("--relation BASE takes no --base-repo-id")
        return bytes(32)
    if value is None:
        raise ValueError(f"--relation {relation.name} requires --base-repo-id")
    if not re.fullmatch(r"0x[0-9a-fA-F]{64}", value):
        raise ValueError("--base-repo-id must be 0x followed by 64 hexadecimal digits")
    base = bytes.fromhex(value[2:])
    if not any(base):
        raise ValueError("--base-repo-id must not be zero")
    return base


def _handle_create(args: argparse.Namespace, *, client: Any = None) -> dict[str, Any]:
    if not SLUG_PATTERN.fullmatch(args.slug):
        raise ValueError(
            "--slug must be 3-96 characters from a-z, 0-9, '.', '_', '/' and '-', "
            "starting and ending with a letter or digit"
        )
    relation = Relation[args.relation]
    base = _base_id(relation, args.base_repo_id)

    from eth_utils import keccak

    repo_id = keccak(args.slug.encode("ascii"))
    if client is None:
        from . import chain

        client = chain.client_from_args(args)
    if args.mode != TransactionMode.PREVIEW:
        if client.call("ModelRegistry", "repoExists", repo_id):
            raise ValueError(f"Repository {args.slug!r} already exists (0x{repo_id.hex()})")
        if relation is not Relation.BASE and not client.call("ModelRegistry", "repoExists", base):
            raise ValueError(f"Base repository 0x{base.hex()} does not exist")
    result = client.write("ModelRegistry", "createRepo", args.slug, base, relation.value)
    return {
        **result,
        "repoId": "0x" + repo_id.hex(),
        "slug": args.slug,
        "relation": relation.name,
        "baseRepoId": "0x" + base.hex(),
    }
