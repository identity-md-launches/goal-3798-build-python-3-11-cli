"""Offline interoperability tests for ModelRegistry v1."""

import json
from dataclasses import replace
from typing import Any

import pytest
from eth_abi import encode
from eth_account import Account
from eth_account.messages import encode_typed_data
from eth_account.signers.local import LocalAccount
from eth_utils import keccak

from modelhub_cli.eip712 import (
    PushCommit, commit_hash, digest, domain_separator, recover, repo_id, sign,
    struct_hash, typed_data,
)
from modelhub_cli.options import MODEL_REGISTRY_ADDRESS as REGISTRY
from modelhub_cli.options import SEPOLIA_CHAIN_ID as CHAIN


@pytest.fixture
def account() -> LocalAccount:
    return Account.create()


@pytest.fixture
def msg(account: LocalAccount) -> PushCommit:
    return PushCommit(repo_id("org//v1.2-a_b"), keccak(b"parent"), "cid-é", "",
                      account.address, 2**200, 2**256 - 1, 2**64 - 1)


@pytest.mark.parametrize("uri", ["", "ipfs://notes/更新"])
def test_manual_hashes(msg: PushCommit, uri: str) -> None:
    msg = replace(msg, changelog_uri=uri)
    assert msg.repo_id == keccak(b"org//v1.2-a_b")
    cid_hash = keccak("cid-é".encode())
    uri_hash = keccak(uri.encode())
    domain = keccak(encode(
        ["bytes32", "bytes32", "bytes32", "uint256", "address"],
        [keccak(b"EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)"),
         keccak(b"ModelRegistry"), keccak(b"1"), CHAIN, REGISTRY],
    ))
    push = keccak(encode(
        ["bytes32"] * 5 + ["address", "uint256", "uint256", "uint64"],
        [keccak(b"PushCommit(bytes32 repoId,bytes32 parentHash,string manifestCID,"
                b"string changelogURI,address signer,uint256 nonce,uint256 deadline,uint64 roleEpoch)"),
         msg.repo_id, msg.parent_hash, cid_hash, uri_hash, msg.signer,
         msg.nonce, msg.deadline, msg.role_epoch],
    ))
    index = 2**64 - 1
    commit = keccak(encode(
        ["bytes32", "uint256", "address", "bytes32", "bytes32", "uint64", "bytes32", "bytes32"],
        [keccak(b"ModelCommit(uint256 chainId,address registry,bytes32 repoId,bytes32 parentHash,"
                b"uint64 index,string manifestCID,string changelogURI)"),
         CHAIN, REGISTRY, msg.repo_id, msg.parent_hash, index, cid_hash, uri_hash],
    ))
    assert domain_separator(CHAIN, REGISTRY) == domain
    assert struct_hash(msg) == push
    assert digest(msg, CHAIN, REGISTRY) == keccak(b"\x19\x01" + domain + push)
    assert commit_hash(CHAIN, REGISTRY, msg.repo_id, msg.parent_hash,
                       index, msg.manifest_cid, uri) == commit


def test_wallet_round_trip(msg: PushCommit, account: LocalAccount) -> None:
    data = json.loads(json.dumps(typed_data(msg, CHAIN, REGISTRY)))
    assert data["message"]["manifestCID"] == msg.manifest_cid
    assert data["message"]["changelogURI"] == ""
    encoded = encode_typed_data(full_message=data)
    assert digest(msg, CHAIN, REGISTRY) == keccak(
        b"\x19" + encoded.version + encoded.header + encoded.body
    )
    signature = sign(msg, CHAIN, REGISTRY, account)
    assert len(signature) == 65 and signature[-1] in (27, 28)
    assert Account.recover_message(encoded, signature=signature) == account.address
    assert recover(msg, CHAIN, REGISTRY, signature) == account.address
    assert recover(msg, CHAIN + 1, REGISTRY, signature) != account.address
    with pytest.raises(ValueError, match="signer"):
        sign(msg, CHAIN, REGISTRY, Account.create())


def test_digest_binds_all_fields(msg: PushCommit) -> None:
    original = digest(msg, CHAIN, REGISTRY)
    changes: dict[str, Any] = {
        "repo_id": keccak(b"other"), "parent_hash": bytes(32),
        "manifest_cid": "other", "changelog_uri": "notes",
        "signer": Account.create().address, "nonce": 0, "deadline": 0, "role_epoch": 0,
    }
    for field, value in changes.items():
        assert digest(replace(msg, **{field: value}), CHAIN, REGISTRY) != original, field
    assert digest(msg, CHAIN + 1, REGISTRY) != original
    assert digest(msg, CHAIN, Account.create().address) != original


@pytest.mark.parametrize("slug", ["ab", "a" * 97, "aBc", "-ab", "ab.", "aéb", "abc\n"])
def test_invalid_slug(slug: str) -> None:
    with pytest.raises(ValueError, match="slug"):
        repo_id(slug)


@pytest.mark.parametrize(("field", "bad"), [
    ("repo_id", bytes(31)), ("parent_hash", bytes(33)), ("repo_id", "x" * 32),
    ("manifest_cid", ""), ("manifest_cid", "é" * 65), ("changelog_uri", "é" * 129),
    ("signer", "0x1234"), ("nonce", True), ("nonce", 2**256), ("deadline", -1),
    ("deadline", 2**256), ("role_epoch", 2**64), ("role_epoch", -1),
])
def test_invalid_message(msg: PushCommit, field: str, bad: Any) -> None:
    with pytest.raises(ValueError, match=field):
        replace(msg, **{field: bad})


@pytest.mark.parametrize("bad", [-1, 2**256, False, 1.5])
def test_invalid_uints(msg: PushCommit, bad: Any) -> None:
    with pytest.raises(ValueError, match="chain_id"):
        typed_data(msg, bad, REGISTRY)
    with pytest.raises(ValueError, match="index"):
        commit_hash(CHAIN, REGISTRY, msg.repo_id, msg.parent_hash, bad, "a", "")


def test_commit_limits(msg: PushCommit) -> None:
    assert len(commit_hash(CHAIN, REGISTRY, repo_id("a" * 96), bytes(32),
                           0, "é" * 64, "é" * 128)) == 32
    with pytest.raises(ValueError, match="index"):
        commit_hash(CHAIN, REGISTRY, msg.repo_id, bytes(32), 2**64, "a", "")
    with pytest.raises(ValueError, match="parent_hash"):
        commit_hash(CHAIN, REGISTRY, msg.repo_id, b"", 0, "a", "")
    with pytest.raises(ValueError, match="registry"):
        domain_separator(CHAIN, "0x" + "zz" * 20)


@pytest.mark.parametrize("signature", [bytes(64), bytes(65), bytes(66)])
def test_invalid_signature(msg: PushCommit, signature: bytes) -> None:
    with pytest.raises(ValueError, match="signature"):
        recover(msg, CHAIN, REGISTRY, signature)
