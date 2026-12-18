from __future__ import annotations

import argparse
from types import SimpleNamespace
from typing import Any

import pytest
from eth_account import Account

from modelhub_cli import commit, eip712
from modelhub_cli.options import MODEL_REGISTRY_ADDRESS, SEPOLIA_CHAIN_ID

REPO = "0x" + "11" * 32
PARENT = "0x" + "00" * 32


class FakeClient:
    def __init__(self, account: Any = None, *, domain: bytes | None = None,
                 bad_digest: bool = False) -> None:
        self.settings = SimpleNamespace(chain_id=SEPOLIA_CHAIN_ID,
                                        model_registry=MODEL_REGISTRY_ADDRESS)
        self._account = account
        self.domain = domain or eip712.domain_separator(SEPOLIA_CHAIN_ID, MODEL_REGISTRY_ADDRESS)
        self.bad_digest = bad_digest
        self.calls: list[tuple[Any, ...]] = []
        self.writes: list[tuple[Any, ...]] = []
        self.account_used = False

    def call(self, contract: str, fn: str, *args: Any) -> Any:
        self.calls.append((contract, fn, *args))
        if fn == "DOMAIN_SEPARATOR":
            return self.domain
        if fn == "nonces":
            return 3
        if fn == "roleEpoch":
            return 2
        if fn == "hashPushCommit":
            r, p, c, u, s, d = args
            msg = eip712.PushCommit(r, p, c, u, s, 3, d, 2)
            out = eip712.digest(msg, SEPOLIA_CHAIN_ID, MODEL_REGISTRY_ADDRESS)
            return b"\x00" * 32 if self.bad_digest else out
        raise AssertionError(fn)

    def write(self, contract: str, fn: str, *args: Any) -> dict[str, Any]:
        self.writes.append((contract, fn, *args))
        return {"txHash": "0xab", "events": []}

    def account(self) -> Any:
        self.account_used = True
        assert self._account is not None
        return self._account

    def sender(self) -> str:
        return self._account.address

    def latest_block(self) -> tuple[int, int]:
        return 100, 1_700_000_000


def parse(*extra: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    commit.register(parser.add_subparsers())
    return parser.parse_args(["commit", "push", "--repo-id", REPO, "--parent-hash", PARENT,
                              "--manifest-cid", "bafycid", *extra])


def test_direct_push() -> None:
    client = FakeClient(Account.create())
    args = parse("--changelog-uri", "ipfs://log")
    out = args.handler(args, client=client)
    assert out["ok"] and out["via"] == "direct"
    assert client.writes == [("ModelRegistry", "pushCommit", bytes.fromhex("11" * 32),
                              bytes(32), "bafycid", "ipfs://log")]
    assert not client.account_used


def test_eip712_preview_unsigned() -> None:
    client = FakeClient(Account.create())
    args = parse("--via-eip712", "--deadline-seconds", "60")
    out = args.handler(args, client=client)
    assert out["signed"] is False and out["deadline"] == 1_700_000_060
    assert out["typedData"]["primaryType"] == "PushCommit"
    assert out["typedData"]["message"]["nonce"] == 3
    assert not client.account_used and not client.writes


def test_eip712_signed() -> None:
    flag = "--send"
    acct = Account.create()
    client = FakeClient(acct)
    args = parse("--via-eip712", flag)
    out = args.handler(args, client=client)
    assert out["signed"] is True
    (contract, fn, *wargs), = client.writes
    assert fn == "pushCommitBySig" and wargs[4] == acct.address
    msg = eip712.PushCommit(*wargs[:5], 3, wargs[5], 2)
    assert eip712.recover(msg, SEPOLIA_CHAIN_ID, MODEL_REGISTRY_ADDRESS, wargs[6]) == acct.address


def test_refused_domain() -> None:
    client = FakeClient(Account.create(), domain=b"\x01" * 32)
    args = parse("--via-eip712", "--send")
    with pytest.raises(RuntimeError, match="DOMAIN_SEPARATOR"):
        args.handler(args, client=client)
    assert not client.writes and not client.account_used


def test_digest_mismatch() -> None:
    client = FakeClient(Account.create(), bad_digest=True)
    args = parse("--via-eip712", "--send")
    with pytest.raises(RuntimeError, match="hashPushCommit"):
        args.handler(args, client=client)
    assert not client.writes


@pytest.mark.parametrize("extra", [
    ["--repo-id", "0x12"], ["--parent-hash", "11" * 32],
    ["--manifest-cid", ""], ["--manifest-cid", "x" * 129],
    ["--changelog-uri", "u" * 257],
])
def test_input_rules(extra: list[str]) -> None:
    client = FakeClient(Account.create())
    args = parse(*extra)
    with pytest.raises(ValueError):
        args.handler(args, client=client)
    assert not client.calls and not client.writes


def test_eip712_dry_run_unsigned() -> None:
    client = FakeClient(Account.create())
    args = parse("--via-eip712", "--dry-run")
    out = args.handler(args, client=client)
    assert out["signed"] is False and "signature" not in str(out)
    assert not client.writes and not client.account_used
    assert any(c[1] == "hashPushCommit" for c in client.calls)
