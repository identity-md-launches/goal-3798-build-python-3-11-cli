"""Offline ModelRegistry v1 identifiers and EIP-712 signing."""

import re
from dataclasses import dataclass
from typing import Any

from eth_abi import encode
from eth_account import Account
from eth_account.messages import SignableMessage
from eth_account.signers.local import LocalAccount
from eth_keys.exceptions import BadSignature
from eth_utils import keccak
from hexbytes import HexBytes

from .options import _validate_address

_DOMAIN = (
    ("name", "string"), ("version", "string"),
    ("chainId", "uint256"), ("verifyingContract", "address"),
)
_PUSH = (
    ("repoId", "bytes32"), ("parentHash", "bytes32"),
    ("manifestCID", "string"), ("changelogURI", "string"),
    ("signer", "address"), ("nonce", "uint256"),
    ("deadline", "uint256"), ("roleEpoch", "uint64"),
)
_COMMIT = (
    ("chainId", "uint256"), ("registry", "address"),
    ("repoId", "bytes32"), ("parentHash", "bytes32"), ("index", "uint64"),
    ("manifestCID", "string"), ("changelogURI", "string"),
)
_Fields = tuple[tuple[str, str], ...]


def _hash(name: str, fields: _Fields, values: tuple[Any, ...]) -> bytes:
    declaration = ",".join(f"{kind} {field}" for field, kind in fields)
    types = ["bytes32"]
    words: list[Any] = [keccak(text=f"{name}({declaration})")]
    for (_, kind), value in zip(fields, values, strict=True):
        if kind == "string":
            kind, value = "bytes32", keccak(text=value)
        types.append(kind)
        words.append(value)
    return keccak(encode(types, words))


def _uint(value: int, bits: int, field: str) -> None:
    if type(value) is not int or not 0 <= value < 2**bits:
        raise ValueError(f"{field} must be a uint{bits}")


def _validate_commit(repo_id: bytes, parent_hash: bytes, manifest_cid: str,
                     changelog_uri: str) -> None:
    for field, data in (("repo_id", repo_id), ("parent_hash", parent_hash)):
        if not isinstance(data, bytes) or len(data) != 32:
            raise ValueError(f"{field} must be 32 bytes")
    for field, value, low, high in (
        ("manifest_cid", manifest_cid, 1, 128),
        ("changelog_uri", changelog_uri, 0, 256),
    ):
        if not isinstance(value, str) or not low <= len(value.encode()) <= high:
            raise ValueError(f"{field} must be {low}–{high} UTF-8 bytes")


@dataclass(frozen=True)
class PushCommit:
    repo_id: bytes
    parent_hash: bytes
    manifest_cid: str
    changelog_uri: str
    signer: str
    nonce: int
    deadline: int
    role_epoch: int

    def __post_init__(self) -> None:
        _validate_commit(self.repo_id, self.parent_hash, self.manifest_cid, self.changelog_uri)
        _validate_address(self.signer, "signer")
        _uint(self.nonce, 256, "nonce")
        _uint(self.deadline, 256, "deadline")
        _uint(self.role_epoch, 64, "role_epoch")

    def _values(self) -> tuple[Any, ...]:
        return (self.repo_id, self.parent_hash, self.manifest_cid, self.changelog_uri,
                self.signer, self.nonce, self.deadline, self.role_epoch)


def repo_id(slug: str) -> bytes:
    if not isinstance(slug, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._/-]{1,94}[a-z0-9]", slug):
        raise ValueError("invalid ModelRegistry slug")
    return keccak(text=slug)


def commit_hash(chain_id: int, registry: str, repo_id: bytes, parent_hash: bytes,
                index: int, manifest_cid: str, changelog_uri: str) -> bytes:
    _uint(chain_id, 256, "chain_id")
    _validate_address(registry, "registry")
    _validate_commit(repo_id, parent_hash, manifest_cid, changelog_uri)
    _uint(index, 64, "index")
    return _hash("ModelCommit", _COMMIT, (
        chain_id, registry, repo_id, parent_hash, index, manifest_cid, changelog_uri,
    ))


def _domain(chain_id: int, registry: str) -> tuple[str, str, int, str]:
    _uint(chain_id, 256, "chain_id")
    _validate_address(registry, "registry")
    return "ModelRegistry", "1", chain_id, registry


def domain_separator(chain_id: int, registry: str) -> bytes:
    return _hash("EIP712Domain", _DOMAIN, _domain(chain_id, registry))


def struct_hash(msg: PushCommit) -> bytes:
    return _hash("PushCommit", _PUSH, msg._values())


def digest(msg: PushCommit, chain_id: int, registry: str) -> bytes:
    return keccak(b"\x19\x01" + domain_separator(chain_id, registry) + struct_hash(msg))


def typed_data(msg: PushCommit, chain_id: int, registry: str) -> dict[str, Any]:
    """Return JSON-compatible wallet data, keeping dynamic strings unhashed."""
    message = dict(zip(dict(_PUSH), msg._values(), strict=True))
    for key in ("repoId", "parentHash"):
        message[key] = "0x" + bytes(message[key]).hex()
    return {
        "types": {
            name: [{"name": field, "type": kind} for field, kind in fields]
            for name, fields in (("EIP712Domain", _DOMAIN), ("PushCommit", _PUSH))
        },
        "primaryType": "PushCommit",
        "domain": dict(zip(dict(_DOMAIN), _domain(chain_id, registry), strict=True)),
        "message": message,
    }


def _signable(msg: PushCommit, chain_id: int, registry: str) -> SignableMessage:
    return SignableMessage(HexBytes(b"\x01"), domain_separator(chain_id, registry), struct_hash(msg))


def sign(msg: PushCommit, chain_id: int, registry: str, account: LocalAccount) -> bytes:
    """Sign as the named EOA and return r || s || v."""
    if account.address.lower() != msg.signer.lower():
        raise ValueError("account address must match signer")
    return bytes(account.sign_message(_signable(msg, chain_id, registry)).signature)


def recover(msg: PushCommit, chain_id: int, registry: str, signature: bytes) -> str:
    """Recover the EOA address. Callers compare it with the expected signer."""
    if not isinstance(signature, bytes) or len(signature) != 65:
        raise ValueError("signature must be 65 bytes")
    payload = _signable(msg, chain_id, registry)
    try:
        return Account.recover_message(payload, signature=signature)
    except (BadSignature, ValueError) as exc:
        raise ValueError("invalid EOA signature") from exc
