"""``commit push``: record a manifest commit on ModelRegistry.

Direct mode calls ``pushCommit`` through ``client.write``. With ``--via-eip712``
the author signs a ``PushCommit`` struct (ModelRegistry v1 domain) and the
transaction calls ``pushCommitBySig``. Only ``--send`` signs; preview and dry-run return unsigned typed data.
"""

from __future__ import annotations

import argparse
import re
from typing import Any

from . import eip712
from .options import TransactionMode, add_chain_options, resolve

_BYTES32 = re.compile(r"0x[0-9a-fA-F]{64}")
DEFAULT_DEADLINE_SECONDS = 3600
MAX_DEADLINE_SECONDS = 7 * 24 * 3600


class CommitError(RuntimeError):
    """A chain-side precondition for a commit failed."""


def parse_bytes32(value: str, label: str) -> bytes:
    """Parse a 0x-prefixed 32-byte hex string."""
    if not isinstance(value, str) or not _BYTES32.fullmatch(value):
        raise ValueError(f"{label} must be 0x followed by 64 hex digits")
    return bytes.fromhex(value[2:])


def validate_cid(value: str) -> str:
    """manifestCID must be 1-128 UTF-8 bytes (docs/contracts.md)."""
    if not isinstance(value, str) or not 1 <= len(value.encode("utf-8")) <= 128:
        raise ValueError("manifest CID must be 1-128 UTF-8 bytes")
    return value


def validate_uri(value: str) -> str:
    """changelogURI must be 0-256 UTF-8 bytes, default empty."""
    if not isinstance(value, str) or len(value.encode("utf-8")) > 256:
        raise ValueError("changelog URI must be 0-256 UTF-8 bytes")
    return value


def _hex(data: bytes) -> str:
    return "0x" + bytes(data).hex()


def _as_bytes(value: Any) -> bytes:
    if isinstance(value, str):
        return bytes.fromhex(value[2:] if value.startswith("0x") else value)
    return bytes(value)


def _mode(args: argparse.Namespace) -> str:
    return str(TransactionMode(getattr(args, "mode", TransactionMode.PREVIEW)).value)


def push(args: argparse.Namespace, *, client: Any = None) -> dict[str, Any]:
    """Handler for ``commit push``."""
    repo_id = parse_bytes32(args.repo_id, "--repo-id")
    parent_hash = parse_bytes32(args.parent_hash, "--parent-hash")
    cid = validate_cid(args.manifest_cid)
    uri = validate_uri(args.changelog_uri or "")
    via_eip712 = getattr(args, "via_eip712", False)
    if via_eip712:
        seconds = getattr(args, "deadline_seconds", None)
        if seconds is None:
            seconds = DEFAULT_DEADLINE_SECONDS
        if not 1 <= seconds <= MAX_DEADLINE_SECONDS:
            raise ValueError(f"--deadline-seconds must be 1-{MAX_DEADLINE_SECONDS}")

    if client is None:
        from . import chain

        client = chain.client_from_args(args)
    from .chain import to_jsonable

    if not via_eip712:
        result = client.write("ModelRegistry", "pushCommit", repo_id, parent_hash, cid, uri)
        return {"ok": True, "command": "commit push", "via": "direct",
                "result": to_jsonable(result)}

    settings = getattr(client, "settings", None) or resolve(args)
    chain_id = int(settings.chain_id)
    registry = str(settings.model_registry)
    mode = _mode(args)
    # Only --send signs: a dry-run signature would be a relayable authorization
    # disclosed in output and to the RPC node through eth_call.
    signing = mode == TransactionMode.SEND.value

    # ChainClient pins subsequent registry reads to this block.
    _, timestamp = client.latest_block()
    expected = eip712.domain_separator(chain_id, registry)
    actual = _as_bytes(client.call("ModelRegistry", "DOMAIN_SEPARATOR"))
    if actual != expected:
        raise CommitError(
            f"DOMAIN_SEPARATOR mismatch: chain {_hex(actual)} != expected {_hex(expected)}")

    account = client.account() if signing else None
    signer = account.address if account is not None else client.sender()
    nonce = int(client.call("ModelRegistry", "nonces", repo_id, signer))
    epoch = int(client.call("ModelRegistry", "roleEpoch", repo_id))
    deadline = int(timestamp) + seconds
    msg = eip712.PushCommit(repo_id, parent_hash, cid, uri, signer, nonce, deadline, epoch)
    digest = eip712.digest(msg, chain_id, registry)
    out: dict[str, Any] = {
        "ok": True, "command": "commit push", "via": "eip712", "mode": mode,
        "signer": signer, "nonce": nonce, "roleEpoch": epoch, "deadline": deadline,
        "digest": _hex(digest),
    }
    if mode == TransactionMode.PREVIEW.value:
        out["typedData"] = eip712.typed_data(msg, chain_id, registry)
        out["signed"] = False
        return to_jsonable(out)  # type: ignore[no-any-return]

    head = _as_bytes(client.call("ModelRegistry", "headOf", repo_id))
    if head != parent_hash:
        raise CommitError(f"--parent-hash mismatch: headOf is {_hex(head)}")
    if not client.call("ModelRegistry", "isRepoWriter", repo_id, signer):
        raise CommitError(f"isRepoWriter denied: {signer} is not a repository writer")

    chain_digest = _as_bytes(client.call(
        "ModelRegistry", "hashPushCommit", repo_id, parent_hash, cid, uri, signer, deadline))
    if chain_digest != digest:
        raise CommitError(
            f"hashPushCommit mismatch: chain {_hex(chain_digest)} != local {_hex(digest)}")
    if not signing:
        out["typedData"] = eip712.typed_data(msg, chain_id, registry)
        out["signed"] = False
        return to_jsonable(out)  # type: ignore[no-any-return]
    signature = eip712.sign(msg, chain_id, registry, account)
    result = client.write("ModelRegistry", "pushCommitBySig", repo_id, parent_hash, cid, uri,
                          signer, deadline, signature)
    out["signed"] = True
    out["result"] = to_jsonable(result)
    return to_jsonable(out)  # type: ignore[no-any-return]


def register(subparsers: Any) -> None:
    """Add ``commit push`` to a subparsers action."""
    commit = subparsers.add_parser("commit", help="ModelRegistry commits")
    leaves = commit.add_subparsers(dest="commit_command", required=True)
    p = leaves.add_parser("push", help="push a manifest commit")
    p.add_argument("--repo-id", required=True, metavar="0x..")
    p.add_argument("--parent-hash", required=True, metavar="0x..")
    p.add_argument("--manifest-cid", required=True, metavar="CID")
    p.add_argument("--changelog-uri", default="", metavar="URI")
    p.add_argument("--via-eip712", action="store_true", default=False)
    p.add_argument("--deadline-seconds", type=int, default=DEFAULT_DEADLINE_SECONDS)
    add_chain_options(p, write=True)
    p.set_defaults(handler=push)
