"""Offline RPC tests with in-memory identities and real Web3 ABI encoding."""

from argparse import Namespace
from dataclasses import replace
import json
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from eth_abi import encode
from eth_account import Account
from eth_account.messages import hash_domain
from eth_account.signers.local import LocalAccount
from eth_account.typed_transactions import TypedTransaction
from hexbytes import HexBytes
from web3 import Web3
from web3.providers import BaseProvider

from modelhub_cli import chain
from modelhub_cli.options import SEPOLIA_CHAIN_ID, ChainSettings, TransactionMode, resolve

REG = "ModelRegistry"
STAKE = "SecurityStaking"
ADAPTER = "AgentReputationAdapter"
CREATE = ("sample", bytes(32), 0)
REPO_ID = Web3.keccak(text="sample")


@pytest.fixture
def settings() -> ChainSettings:
    return resolve(Namespace(
        model_registry=Account.create().address,
        security_staking=Account.create().address,
        agent_reputation_adapter=Account.create().address,
        sender=Account.create().address,
    ), {})


class FakeRPC(BaseProvider):
    def __init__(self, settings: ChainSettings) -> None:
        super().__init__()
        self.registry = Web3.to_checksum_address(settings.model_registry)
        self.chain_id = SEPOLIA_CHAIN_ID
        self.code = "0x60"
        self.calls: list[tuple[str, Any]] = []
        self.raw: list[HexBytes] = []
        self.status = 1
        self.logs: list[dict[str, Any]] = []
        domain = {"name": REG, "version": "1", "chainId": self.chain_id,
                  "verifyingContract": self.registry}
        self.responses = {
            "eip712Domain()": encode(
                ["bytes1", "string", "string", "uint256", "address", "bytes32", "uint256[]"],
                [b"\x0f", REG, "1", self.chain_id, self.registry, bytes(32), []],
            ),
            "DOMAIN_SEPARATOR()": hash_domain(domain),
            "modelRegistry()": encode(["address"], [self.registry]),
            "repoCount()": encode(["uint256"], [9]),
            "createRepo(string,bytes32,uint8)": REPO_ID,
            "owner()": encode(["address"], [settings.sender]),
        }

    def make_request(self, method: Any, params: Any) -> Any:
        self.calls.append((method, params))
        result: Any
        if method == "eth_call":
            selector = params[0]["data"][:10]
            result = next(Web3.to_hex(v) for sig, v in self.responses.items()
                          if Web3.to_hex(Web3.keccak(text=sig)[:4]) == selector)
        elif method == "eth_sendRawTransaction":
            self.raw.append(HexBytes(params[0]))
            result = Web3.to_hex(Web3.keccak(self.raw[-1]))
        elif method == "eth_getTransactionReceipt":
            result = {"status": hex(self.status), "transactionHash": params[0],
                      "blockNumber": hex(21), "logs": self.logs}
        else:
            result = {
                "eth_chainId": hex(self.chain_id), "eth_getCode": self.code,
                "eth_getBlockByNumber": {"number": hex(20), "timestamp": hex(900),
                                         "baseFeePerGas": hex(100)},
                "eth_getTransactionCount": hex(3), "eth_estimateGas": hex(70000),
                "eth_maxPriorityFeePerGas": hex(4),
            }[method]
        return {"jsonrpc": "2.0", "id": 1, "result": result}


@pytest.fixture
def rpc(settings: ChainSettings) -> FakeRPC:
    return FakeRPC(settings)


@pytest.fixture
def no_sign(monkeypatch: pytest.MonkeyPatch) -> Mock:
    guard = Mock(side_effect=AssertionError("unexpected signing"))
    monkeypatch.setattr(LocalAccount, "sign_transaction", guard)
    return guard


def test_preview(settings: ChainSettings, rpc: FakeRPC, no_sign: Mock,
                 monkeypatch: pytest.MonkeyPatch) -> None:
    loader = Mock(wraps=chain.load_abi)
    monkeypatch.setattr(chain, "load_abi", loader)
    env = Mock()
    client = chain.ChainClient(settings, w3=Web3(rpc), environ=env)
    result = client.write(REG, "createRepo", *CREATE)
    loader.assert_called_once_with(REG, settings.abi_dir)
    selector = Web3.keccak(text="createRepo(string,bytes32,uint8)")[:4]
    assert result == {
        "mode": "preview", "contract": REG, "address": rpc.registry,
        "function": "createRepo", "args": ["sample", Web3.to_hex(bytes(32)), 0],
        "calldata": Web3.to_hex(selector + encode(["string", "bytes32", "uint8"], CREATE)),
    }
    assert not rpc.calls
    env.get.assert_not_called()
    no_sign.assert_not_called()


def test_preview_tuple(settings: ChainSettings) -> None:
    client = chain.ChainClient(settings, environ={})
    args = (settings.model_registry, settings.security_staking, 1, 2, REPO_ID,
            -5, 1, REPO_ID, "tag", "")
    result = client.write(ADAPTER, "submitBenchmark", args)
    assert json.loads(json.dumps(result))["args"][0][4] == Web3.to_hex(REPO_ID)


def test_dry_run(settings: ChainSettings, rpc: FakeRPC, no_sign: Mock) -> None:
    settings = replace(settings, mode=TransactionMode.DRY_RUN)
    client = chain.ChainClient(settings, w3=Web3(rpc), environ={})
    result = client.write(REG, "createRepo", *CREATE)
    assert result["mode"] == "dry-run"
    assert result["simulation"] == Web3.to_hex(REPO_ID)
    assert result["gasEstimate"] == 70000
    for method in ("eth_call", "eth_estimateGas"):
        tx = [p[0] for m, p in rpc.calls if m == method][-1]
        assert tx["from"].lower() == settings.sender
        assert tx["data"] == result["calldata"]
    assert not rpc.raw
    no_sign.assert_not_called()


@pytest.mark.parametrize("mode", list(TransactionMode))
def test_frozen(settings: ChainSettings, mode: TransactionMode, rpc: FakeRPC) -> None:
    client = chain.ChainClient(replace(settings, mode=mode), w3=Web3(rpc), environ={})
    with pytest.raises(chain.StakingFrozenError, match="--force-v1-staking"):
        client.write(STAKE, "stake")
    assert not rpc.calls


def test_force_only_unlocks_preview(settings: ChainSettings, rpc: FakeRPC) -> None:
    client = chain.ChainClient(replace(settings, force_v1_staking=True), w3=Web3(rpc), environ={})
    assert client.write(STAKE, "transferOwnership", settings.sender)["mode"] == "preview"
    assert not rpc.calls


def test_snapshot_and_staking_reads(settings: ChainSettings, rpc: FakeRPC) -> None:
    client = chain.ChainClient(settings, w3=Web3(rpc), environ={})
    assert client.latest_block() == (20, 900)
    assert client.call(REG, "repoCount") == 9
    assert client.call(STAKE, "owner").lower() == settings.sender
    assert all(p[1] == hex(20) for m, p in rpc.calls if m == "eth_call")
    assert [p[0].lower() for m, p in rpc.calls if m == "eth_getCode"] == [
        settings.model_registry, settings.security_staking,
    ]


@pytest.mark.parametrize("action", ["call", "write"])
@pytest.mark.parametrize("failure", ["chain ID", "No code", "runtime hash", "DOMAIN_SEPARATOR"])
def test_checks_before_use(settings: ChainSettings, rpc: FakeRPC, failure: str, action: str) -> None:
    if failure == "chain ID":
        rpc.chain_id = 1
    elif failure == "No code":
        rpc.code = "0x"
    elif failure == "runtime hash":
        settings = resolve(Namespace(), {})
    else:
        rpc.responses["DOMAIN_SEPARATOR()"] = REPO_ID
    client = chain.ChainClient(replace(settings, mode=TransactionMode.SEND), w3=Web3(rpc), environ={})
    with pytest.raises(chain.ChainError, match=failure):
        if action == "write":
            client.write(REG, "createRepo", *CREATE)
        else:
            client.call(REG, "repoCount")
    assert not rpc.raw
    if failure == "chain ID":
        assert all(m == "eth_chainId" for m, _ in rpc.calls)


def test_bad_link(settings: ChainSettings, rpc: FakeRPC) -> None:
    rpc.responses["modelRegistry()"] = encode(["address"], [settings.sender])
    with pytest.raises(chain.ChainError, match="different ModelRegistry"):
        chain.ChainClient(settings, w3=Web3(rpc), environ={}).call(ADAPTER, "modelRegistry")


@pytest.mark.parametrize("error", ["missing", "invalid", "mismatch"])
def test_key_errors(settings: ChainSettings, rpc: FakeRPC, error: str) -> None:
    key = Web3.to_hex(Account.create().key)
    env = {} if error == "missing" else {"MODELHUB_PRIVATE_KEY": key + ("!" if error == "invalid" else "")}
    client = chain.ChainClient(replace(settings, mode=TransactionMode.SEND), w3=Web3(rpc), environ=env)
    with pytest.raises(chain.ChainError, match="MODELHUB_PRIVATE_KEY") as caught:
        client.write(REG, "createRepo", *CREATE)
    assert key not in str(caught.value)
    assert not rpc.raw


@pytest.mark.parametrize("status", [0, 1])
def test_send(settings: ChainSettings, rpc: FakeRPC, status: int) -> None:
    account = Account.create()
    key = Web3.to_hex(account.key)
    client = chain.ChainClient(
        replace(settings, mode=TransactionMode.SEND, sender=None),
        w3=Web3(rpc), environ={"MODELHUB_PRIVATE_KEY": key},
    )
    assert client.sender() == account.address
    rpc.status = status
    log = {
        "address": rpc.registry, "logIndex": hex(1), "blockNumber": hex(21),
        "transactionIndex": hex(0), "blockHash": Web3.to_hex(Web3.keccak(text="block")),
        "transactionHash": Web3.to_hex(Web3.keccak(text="transaction")),
        "topics": [
            Web3.to_hex(Web3.keccak(text="RepoCreated(bytes32,address,bytes32,uint8,string)")),
            Web3.to_hex(REPO_ID), Web3.to_hex(encode(["address"], [account.address])),
            Web3.to_hex(bytes(32)),
        ],
        "data": Web3.to_hex(encode(["uint8", "string"], [0, "sample"])),
    }
    rpc.logs = [dict(log, address=settings.security_staking), log]
    if not status:
        with pytest.raises(chain.ChainError, match="reverted"):
            client.write(REG, "createRepo", *CREATE)
        assert len(rpc.raw) == 1
        return
    result = client.write(REG, "createRepo", *CREATE)
    raw, = rpc.raw
    assert Account.recover_transaction(raw) == account.address
    tx = TypedTransaction.from_bytes(raw).as_dict()
    assert tx["chainId"] == SEPOLIA_CHAIN_ID and tx["type"] == 2
    assert tx["nonce"] == 3 and tx["gas"] == 70000
    assert tx["maxFeePerGas"] == 204 and tx["maxPriorityFeePerGas"] == 4
    assert Web3.to_checksum_address(tx["to"]) == rpc.registry
    assert Web3.to_hex(tx["data"]) == result["calldata"]
    assert [p[1] for m, p in rpc.calls if m == "eth_getTransactionCount"] == ["pending"]
    assert result["txHash"] == Web3.to_hex(Web3.keccak(raw))
    assert result["status"] == 1 and result["blockNumber"] == 21
    event, = result["events"]
    assert event["event"] == "RepoCreated"
    assert event["args"]["repoId"] == Web3.to_hex(REPO_ID)
    assert event["args"]["owner"] == account.address
    assert key[2:] not in json.dumps(result)


def test_lazy_client(settings: ChainSettings, monkeypatch: pytest.MonkeyPatch) -> None:
    args = Namespace()
    resolver = Mock(return_value=settings)
    monkeypatch.setattr(chain, "resolve", resolver)
    client = chain.client_from_args(args)
    resolver.assert_called_once_with(args)
    assert client.write(REG, "createRepo", *CREATE)["mode"] == "preview"
    with pytest.raises(ValueError, match="RPC URL"):
        client.latest_block()


def test_override_abi(settings: ChainSettings, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = replace(settings, abi_dir=Path("interfaces"))
    loader = Mock(return_value=[{
        "name": "record", "type": "function", "stateMutability": "nonpayable",
        "inputs": [{"name": "id", "type": "bytes32"}], "outputs": [],
    }])
    monkeypatch.setattr(chain, "load_abi", loader)
    result = chain.ChainClient(settings, environ={}).write(ADAPTER, "record", REPO_ID)
    loader.assert_called_once_with(ADAPTER, settings.abi_dir)
    assert result["address"].lower() == settings.agent_reputation_adapter
    assert result["calldata"] == Web3.to_hex(Web3.keccak(text="record(bytes32)")[:4] + REPO_ID)


def test_dry_run_with_account(settings: ChainSettings, rpc: FakeRPC, no_sign: Mock) -> None:
    account = Account.create()
    client = chain.ChainClient(
        replace(settings, mode=TransactionMode.DRY_RUN, sender=None),
        w3=Web3(rpc), environ={"MODELHUB_PRIVATE_KEY": Web3.to_hex(account.key)},
    )
    client.write(REG, "createRepo", *CREATE)
    assert [p[0]["from"] for m, p in rpc.calls if m == "eth_estimateGas"] == [account.address]
    no_sign.assert_not_called()
    assert not rpc.raw


def test_wrong_domain(settings: ChainSettings, rpc: FakeRPC) -> None:
    rpc.responses["eip712Domain()"] = rpc.responses["eip712Domain()"].replace(
        b"ModelRegistry", b"OtherRegistry"
    )
    with pytest.raises(chain.ChainError, match="EIP-712 domain"):
        chain.ChainClient(settings, w3=Web3(rpc), environ={}).call(REG, "repoCount")
