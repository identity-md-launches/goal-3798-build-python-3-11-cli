"""End-to-end CLI runs and guard regressions: --send, --force-v1-staking, chain ID."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from eth_account import Account

from modelhub_cli import chain, cli, eip712
from modelhub_cli.options import (
    MODEL_REGISTRY_ADDRESS,
    SEPOLIA_CHAIN_ID,
    ChainSettings,
    TransactionMode,
    resolve,
)

REPO = "0x" + "11" * 32
PARENT = "0x" + "00" * 32
TOKEN = "0x" + "22" * 20
IDENTITY = "0x" + "33" * 20


def _settings(mode: TransactionMode, **extra: Any) -> ChainSettings:
    return resolve(SimpleNamespace(mode=mode, **extra), environ={})


def _run(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, Any, str]:
    code = cli.main(argv)
    out, err = capsys.readouterr()
    return code, (json.loads(out) if out.strip() else None), err


class FakeClient:
    """Read-only stand-in that fails loudly on signing or sending."""

    def __init__(self, mode: TransactionMode = TransactionMode.PREVIEW) -> None:
        self.settings = SimpleNamespace(
            chain_id=SEPOLIA_CHAIN_ID, model_registry=MODEL_REGISTRY_ADDRESS, mode=mode)
        self.real = chain.ChainClient(_settings(TransactionMode.PREVIEW), environ={})
        self.signed = False

    def latest_block(self) -> tuple[int, int]:
        return 100, 1_700_000_000

    def sender(self) -> str:
        return "0x" + "44" * 20

    def account(self) -> Any:
        self.signed = True
        raise AssertionError("account requested")

    def call(self, contract: str, fn: str, *args: Any) -> Any:
        values: dict[str, Any] = {
            "owner": "0x" + "01" * 20, "treasury": "0x" + "02" * 20,
            "disputeResolver": "0x" + "03" * 20, "modelRegistry": MODEL_REGISTRY_ADDRESS,
            "supportedStablecoinCount": 1, "supportedStablecoinAt": TOKEN,
            "isSupportedStablecoin": True, "stablecoinDecimals": 6, "minStakeFor": 10**6,
            "DOMAIN_SEPARATOR": eip712.domain_separator(SEPOLIA_CHAIN_ID, MODEL_REGISTRY_ADDRESS),
            "nonces": 0, "roleEpoch": 0, "headOf": bytes(32), "isRepoWriter": True,
        }
        return values[fn]

    def write(self, contract: str, fn: str, *args: Any) -> dict[str, Any]:
        # Real offline preview encoding; never touches a node.
        return self.real.write(contract, fn, *args)


@pytest.fixture()
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeClient:
    client = FakeClient()
    monkeypatch.setattr(chain, "client_from_args", lambda args: client)
    return client


def test_manifest_build_verify_and_pin_dry_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    model = tmp_path / "model"
    model.mkdir()
    (model / "model.safetensors").write_bytes(b"\x01" * 4096)
    (model / "config.json").write_text("{}")
    (tmp_path / "README.md").write_text("Synthetic model card")
    out = tmp_path / "manifest.json"
    code, _, err = _run(["manifest", "build", str(model), "--out", str(out),
                         "--slug", "acme/test-model"], capsys)
    assert code == 0, err
    code, report, _ = _run(["manifest", "verify", str(out), str(model)], capsys)
    assert code == 0 and report["ok"] is not False
    (model / "model.safetensors").write_bytes(b"\x02" * 4096)
    code, report, _ = _run(["manifest", "verify", str(out), str(model)], capsys)
    assert code == 1 and report["ok"] is False
    code, pinned, err = _run(["pin", str(out), "--provider", "dry-run"], capsys)
    assert code == 0, err
    assert "manifestCID" in json.dumps(pinned)
    assert pinned["readme"] == "included"
    assert {f["name"] for f in pinned["files"]} == {"manifest.json", "README.md"}


def test_previews_over_fake_client(fake: FakeClient, capsys: pytest.CaptureFixture[str]) -> None:
    runs = [
        ["repo", "create", "--slug", "acme/base-model", "--relation", "BASE"],
        ["commit", "push", "--repo-id", REPO, "--parent-hash", PARENT, "--manifest-cid", "bafy"],
        ["commit", "push", "--repo-id", REPO, "--parent-hash", PARENT, "--manifest-cid", "bafy",
         "--via-eip712"],
        ["attest", "submit", "--identity-registry", IDENTITY, "--agent-id", "1",
         "--commit-hash", REPO, "--schema", REPO, "--claim-hash", REPO],
        ["benchmark", "submit", "--identity-registry", IDENTITY, "--agent-id", "1",
         "--commit-hash", REPO, "--reputation-registry", TOKEN, "--subject-agent-id", "2",
         "--value", "5", "--value-decimals", "0", "--result-hash", REPO,
         "--benchmark-tag", "mmlu"],
    ]
    for argv in runs:
        code, out, err = _run(argv, capsys)
        assert code == 0, (argv, err)
        assert "txHash" not in json.dumps(out)
    assert not fake.signed
    code, out, err = _run(["staking", "status"], capsys)
    assert code == 0 and out["supportedStablecoins"][0]["decimals"] == 6
    assert all(issue in err for issue in ("REL-01", "same-commit voting", "SS-02", "SS-06"))


def _node(chain_id: int = SEPOLIA_CHAIN_ID) -> MagicMock:
    w3 = MagicMock()
    w3.eth.chain_id = chain_id
    return w3


@pytest.mark.parametrize("mode", [TransactionMode.PREVIEW, TransactionMode.DRY_RUN])
def test_no_broadcast_or_signature_without_send(mode: TransactionMode) -> None:
    key = Account.create().key.hex()
    w3 = _node()
    client = chain.ChainClient(_settings(mode, sender="0x" + "44" * 20), w3=w3,
                               environ={"MODELHUB_PRIVATE_KEY": key})
    try:
        client.write("ModelRegistry", "pushCommit", bytes(32), bytes(32), "bafy", "")
    except chain.ChainError:
        pass  # dry-run verification against a mock node may refuse; that is fine
    w3.eth.send_raw_transaction.assert_not_called()
    w3.eth.wait_for_transaction_receipt.assert_not_called()


def test_eip712_dry_run_never_signs(capsys: pytest.CaptureFixture[str],
                                    monkeypatch: pytest.MonkeyPatch) -> None:
    client = FakeClient(TransactionMode.DRY_RUN)
    sender = Account.create().address
    public_client = chain.ChainClient(_settings(TransactionMode.DRY_RUN, sender=sender), environ={})
    monkeypatch.setattr(client, "sender", public_client.sender)
    monkeypatch.setattr(eip712, "sign", MagicMock(side_effect=AssertionError("unexpected sign")))
    client.call = lambda c, fn, *a: (  # type: ignore[method-assign]
        eip712.digest(eip712.PushCommit(*a[:5], 0, a[5], 0), SEPOLIA_CHAIN_ID,
                      MODEL_REGISTRY_ADDRESS)
        if fn == "hashPushCommit" else FakeClient.call(client, c, fn, *a))
    client.write = MagicMock()  # type: ignore[method-assign]
    monkeypatch.setattr(chain, "client_from_args", lambda args: client)
    code, out, err = _run(["commit", "push", "--repo-id", REPO, "--parent-hash", PARENT,
                           "--manifest-cid", "bafy", "--via-eip712", "--dry-run",
                           "--sender", sender], capsys)
    assert code == 0, err
    assert out["signed"] is False and not client.signed
    assert out["signer"] == sender and out["typedData"]["primaryType"] == "PushCommit"
    client.write.assert_not_called()


def test_staking_write_blocked_without_force(capsys: pytest.CaptureFixture[str],
                                             fake: FakeClient) -> None:
    for leaf in (["stake", "--commit-hash", REPO, "--token", TOKEN, "--amount", "1"],
                 ["challenge", "--position-id", "1", "--commitment", REPO]):
        code, out, err = _run(["staking", *leaf, "--send"], capsys)
        assert code == 1 and out is None and "force-v1-staking" in err
    w3 = _node()
    client = chain.ChainClient(_settings(TransactionMode.SEND), w3=w3, environ={})
    with pytest.raises(chain.StakingFrozenError):
        client.write("SecurityStaking", "stake", bytes(32), TOKEN, 1)
    w3.eth.send_raw_transaction.assert_not_called()


def test_wrong_chain_id_rejected(capsys: pytest.CaptureFixture[str],
                                 monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MODELHUB_CHAIN_ID", "1")
    code, _, err = _run(["repo", "create", "--slug", "acme/x-model", "--relation", "BASE"],
                        capsys)
    assert code == 1 and "11155111" in err
    with pytest.raises(ValueError):
        resolve(SimpleNamespace(chain_id=1), environ={})
    w3 = _node(chain_id=1)
    client = chain.ChainClient(_settings(TransactionMode.SEND), w3=w3,
                               environ={"MODELHUB_PRIVATE_KEY": Account.create().key.hex()})
    with pytest.raises(chain.ChainError, match="11155111"):
        client.write("ModelRegistry", "pushCommit", bytes(32), bytes(32), "bafy", "")
    w3.eth.send_raw_transaction.assert_not_called()
