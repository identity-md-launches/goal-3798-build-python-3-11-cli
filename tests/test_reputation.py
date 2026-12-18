"""Offline validation, ABI encoding, preflight and receipt tests for reputation."""

from __future__ import annotations

import argparse
import json
from typing import Any
from unittest.mock import Mock, call

import pytest
from eth_abi import encode
from eth_account import Account
from eth_account.messages import hash_domain
from eth_account.signers.local import LocalAccount
from eth_utils import event_abi_to_log_topic
from hexbytes import HexBytes
from web3 import Web3
from web3.providers import BaseProvider

from modelhub_cli import chain, options
from modelhub_cli.abi import load_abi
from modelhub_cli.reputation import register, submit

IDENTITY = "0x" + "ab" * 20
REP = "0x" + "cd" * 20
COMMIT, SCHEMA, CLAIM = ["0x" + x * 64 for x in "123"]
ADAPTER = "AgentReputationAdapter"
ATTEST = {"schema": SCHEMA, "claim-hash": CLAIM, "claim-uri": "é" * 128}
BENCH = {
    "reputation-registry": REP, "subject-agent-id": "1", "value": "-2",
    "value-decimals": "18", "result-hash": CLAIM, "benchmark-tag": "é" * 32,
    "result-uri": "",
}


def parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    register(parser.add_subparsers(required=True))
    return parser


def argv(benchmark: bool, mode: str = "", **updates: str | None) -> list[str]:
    fields = {"identity-registry": IDENTITY, "agent-id": "0", "commit-hash": COMMIT}
    fields.update(BENCH if benchmark else ATTEST)
    fields.update(updates)
    result = ["benchmark" if benchmark else "attest", "submit"]
    result.extend(f"--{key}={value}" for key, value in fields.items() if value is not None)
    return result + ([mode] if mode else [])


def parse(benchmark: bool, mode: str = "", **updates: str | None) -> argparse.Namespace:
    return parser().parse_args(argv(benchmark, mode, **updates))


@pytest.fixture(autouse=True)
def no_http(monkeypatch: pytest.MonkeyPatch) -> Mock:
    guard = Mock(side_effect=AssertionError("tests must not make HTTP requests"))
    monkeypatch.setattr("requests.sessions.Session.request", guard)
    return guard


@pytest.mark.parametrize("benchmark", [False, True])
@pytest.mark.parametrize("mode", ["", "--dry-run", "--send"])
def test_submit(benchmark: bool, mode: str) -> None:
    args = parse(benchmark, mode)
    client = Mock()
    client.sender.return_value = REP
    client.call.return_value = True
    if benchmark:
        write = call.write(ADAPTER, "submitBenchmark", (
            IDENTITY, REP, 0, 1, COMMIT, -2, 18, CLAIM, "é" * 32, "",
        ))
        event = "BenchmarkRecorded"
        ids = {"benchmarkId": 0, "feedbackIndex": 13}
    else:
        write = call.write(ADAPTER, "attest", IDENTITY, 0, COMMIT, SCHEMA, CLAIM, "é" * 128)
        event = "AttestationRecorded"
        ids = {"attestationId": 0}
    receipt = {"events": [{"event": "Other"}, {"event": event, "args": ids}]}
    client.write.return_value = receipt if mode == "--send" else {}
    result = args.handler(args, client=client)
    checks = [
        call.call("ModelRegistry", "commitExists", COMMIT),
        call.sender(), call.call(ADAPTER, "isAgentAuthority", IDENTITY, 0, REP),
    ]
    assert client.method_calls == (checks if mode else []) + [write]
    assert result == ({**receipt, **ids} if mode == "--send" else {})


@pytest.mark.parametrize("field,bad", [
    ("identity-registry", REP[:-1]), ("reputation-registry", "0x" + "0" * 40),
    ("agent-id", "-1"), ("subject-agent-id", str(2**256)), ("subject-agent-id", "0"),
    ("commit-hash", COMMIT[:-1]), ("schema", SCHEMA[2:]), ("claim-hash", CLAIM + "0"),
    ("result-hash", "0x" + "z" * 64), ("value", str(2**127)),
    ("value", str(-2**127 - 1)), ("value-decimals", "-1"), ("value-decimals", "19"),
    ("benchmark-tag", ""), ("benchmark-tag", "é" * 32 + "a"),
    ("claim-uri", "é" * 129), ("result-uri", "é" * 128 + "a"),
])
@pytest.mark.parametrize("mode", ["", "--dry-run", "--send"])
def test_invalid(field: str, bad: str, mode: str, monkeypatch: pytest.MonkeyPatch) -> None:
    args = parse(field in BENCH, mode, **{field: bad})
    client = Mock()
    factory = Mock(return_value=client)
    monkeypatch.setattr(chain, "client_from_args", factory)
    with pytest.raises(ValueError):
        args.handler(args)
    factory.assert_not_called()
    assert not client.method_calls


@pytest.mark.parametrize("benchmark", [False, True])
@pytest.mark.parametrize("exists", [False, True])
@pytest.mark.parametrize("mode", ["--dry-run", "--send"])
def test_preflight(benchmark: bool, exists: bool, mode: str) -> None:
    args = parse(benchmark, mode)
    client = Mock()
    client.sender.return_value = REP
    client.call.side_effect = [exists, False]
    with pytest.raises(ValueError, match="authority" if exists else "commit"):
        args.handler(args, client=client)
    expected = [call.call("ModelRegistry", "commitExists", COMMIT)]
    if exists:
        expected += [call.sender(), call.call(ADAPTER, "isAgentAuthority", IDENTITY, 0, REP)]
    assert client.method_calls == expected
    client.write.assert_not_called()


@pytest.mark.parametrize("benchmark", [False, True])
@pytest.mark.parametrize("events", [None, [], [{}], [{"event": "Other"}], "incomplete"])
def test_missing_event(benchmark: bool, events: Any) -> None:
    args = parse(benchmark, "--send")
    if events == "incomplete":
        events = [{
            "event": "BenchmarkRecorded" if benchmark else "AttestationRecorded",
            "args": {"benchmarkId": 4} if benchmark else {},
        }]
    client = Mock()
    client.write.return_value = {"events": events, "txHash": COMMIT}
    with pytest.raises(RuntimeError, match=COMMIT):
        args.handler(args, client=client)


@pytest.mark.parametrize("benchmark,field", [
    (False, "identity-registry"), (False, "agent-id"), (False, "commit-hash"),
    (False, "schema"), (False, "claim-hash"),
    (True, "identity-registry"), (True, "agent-id"), (True, "commit-hash"),
    (True, "reputation-registry"), (True, "subject-agent-id"), (True, "value"),
    (True, "value-decimals"), (True, "result-hash"), (True, "benchmark-tag"),
])
def test_required_arguments(benchmark: bool, field: str) -> None:
    with pytest.raises(SystemExit) as caught:
        parse(benchmark, **{field: None})
    assert caught.value.code == 2


@pytest.mark.parametrize("benchmark", [False, True])
def test_parser_and_optional_uri(benchmark: bool) -> None:
    uri = "result-uri" if benchmark else "claim-uri"
    args = parse(benchmark, **{uri: None})
    assert args.handler is submit
    assert args.mode == options.TransactionMode.PREVIEW
    assert getattr(args, uri.replace("-", "_")) == ""
    with pytest.raises(SystemExit) as caught:
        parser().parse_args(argv(benchmark) + ["--send", "--dry-run"])
    assert caught.value.code == 2
    with pytest.raises(SystemExit) as caught:
        parser().parse_args(["benchmark" if benchmark else "attest"])
    assert caught.value.code == 2


@pytest.mark.parametrize("benchmark,field", [
    (False, "agent-id"), (True, "subject-agent-id"),
    (True, "value"), (True, "value-decimals"),
])
def test_cli_integers_are_not_rounded(benchmark: bool, field: str) -> None:
    with pytest.raises(SystemExit) as caught:
        parse(benchmark, **{field: "1.5"})
    assert caught.value.code == 2


@pytest.mark.parametrize("benchmark,field,label", [
    (False, "identity_registry", "identityRegistry"),
    (True, "identity_registry", "identityRegistry"),
    (True, "reputation_registry", "reputationRegistry"),
])
@pytest.mark.parametrize("bad", [
    None, 1, "", "0x" + "0" * 40, IDENTITY[2:], IDENTITY + "0",
    "0x" + "g" * 40, "0xaB" + "ab" * 19, IDENTITY + "\n",
])
def test_invalid_addresses(benchmark: bool, field: str, label: str, bad: object) -> None:
    args = parse(benchmark)
    setattr(args, field, bad)
    client = Mock()
    with pytest.raises(ValueError, match=label):
        submit(args, client=client)
    assert not client.method_calls


@pytest.mark.parametrize("benchmark,field,label", [
    (False, "commit_hash", "commitHash"), (True, "commit_hash", "commitHash"),
    (False, "schema", "schema"), (False, "claim_hash", "claimHash"),
    (True, "result_hash", "resultHash"),
])
@pytest.mark.parametrize("bad", [
    None, bytes(32), "", COMMIT[2:], COMMIT[:-1], COMMIT + "0",
    "0x" + "g" * 64, "0X" + "1" * 64, COMMIT + "\n",
])
def test_invalid_bytes32(benchmark: bool, field: str, label: str, bad: object) -> None:
    args = parse(benchmark)
    setattr(args, field, bad)
    client = Mock()
    with pytest.raises(ValueError, match=label):
        submit(args, client=client)
    assert not client.method_calls


@pytest.mark.parametrize("benchmark,field,label,minimum,maximum", [
    (False, "agent_id", "agentId", 0, 2**256 - 1),
    (True, "agent_id", "agentId", 0, 2**256 - 1),
    (True, "subject_agent_id", "subjectAgentId", 0, 2**256 - 1),
    (True, "value", "value", -(2**127), 2**127 - 1),
    (True, "value_decimals", "valueDecimals", 0, 18),
])
@pytest.mark.parametrize("case", ["underflow", "overflow", "float", "boolean", "text", "none"])
def test_invalid_integers(
    benchmark: bool, field: str, label: str, minimum: int, maximum: int, case: str,
) -> None:
    args = parse(benchmark)
    bad = {"underflow": minimum - 1, "overflow": maximum + 1,
           "float": 0.5, "boolean": True, "text": "2", "none": None}[case]
    setattr(args, field, bad)
    client = Mock()
    with pytest.raises(ValueError, match=label):
        submit(args, client=client)
    assert not client.method_calls


@pytest.mark.parametrize("field,label", [
    ("claim_uri", "claimURI"), ("result_uri", "resultURI"),
    ("benchmark_tag", "benchmarkTag"),
])
@pytest.mark.parametrize("bad", [None, b"text", "\ud800", "\udcff", "🙂" * 65])
def test_invalid_text(field: str, label: str, bad: object) -> None:
    args = parse(field != "claim_uri")
    setattr(args, field, bad)
    client = Mock()
    with pytest.raises(ValueError, match=label):
        submit(args, client=client)
    assert not client.method_calls


@pytest.mark.parametrize("benchmark,updates", [
    (False, {"agent-id": "0", "claim-uri": ""}),
    (False, {"agent-id": str(2**256 - 1), "claim-uri": "🙂" * 64}),
    (False, {"claim-uri": "a" * 256, "schema": "0x" + "0" * 64,
             "claim-hash": "0x" + "AB" * 32}),
    (True, {"agent-id": "1", "subject-agent-id": "0", "value": str(-(2**127)),
            "value-decimals": "0", "benchmark-tag": "a", "result-uri": ""}),
    (True, {"subject-agent-id": str(2**256 - 1), "value": str(2**127 - 1),
            "value-decimals": "18", "benchmark-tag": "a" * 64, "result-uri": "a" * 256}),
    (True, {"agent-id": str(2**256 - 1), "benchmark-tag": "🙂" * 16,
            "result-uri": "🙂" * 64, "result-hash": "0x" + "0" * 64}),
])
def test_valid_boundaries(benchmark: bool, updates: dict[str, str]) -> None:
    args = parse(benchmark, **updates)
    client = Mock()
    client.write.return_value = {"mode": "preview"}
    assert submit(args, client=client) == {"mode": "preview"}
    client.write.assert_called_once()
    client.call.assert_not_called()
    client.sender.assert_not_called()


@pytest.mark.parametrize("address", [IDENTITY, "0x" + "AB" * 20, Web3.to_checksum_address(IDENTITY)])
def test_address_normalization(address: str) -> None:
    args = parse(True, **{"identity-registry": address, "reputation-registry": address})
    client = Mock()
    submit(args, client=client)
    assert client.write.call_args.args[2][:2] == (IDENTITY, IDENTITY)


@pytest.mark.parametrize("benchmark", [False, True])
def test_default_and_invalid_modes(benchmark: bool) -> None:
    args = parse(benchmark)
    del args.mode
    client = Mock()
    client.write.return_value = {"mode": "preview"}
    assert submit(args, client=client) == {"mode": "preview"}
    client.call.assert_not_called()
    client.sender.assert_not_called()
    client.reset_mock()
    args.mode = "broadcast"
    with pytest.raises(ValueError, match="mode"):
        submit(args, client=client)
    assert not client.method_calls


def test_unknown_command() -> None:
    args = parse(False)
    args.reputation_command = "unknown"
    client = Mock()
    with pytest.raises(ValueError, match="attest submit or benchmark submit"):
        submit(args, client=client)
    assert not client.method_calls


@pytest.mark.parametrize("benchmark", [False, True])
@pytest.mark.parametrize("mode", ["", "--dry-run", "--send"])
def test_lazy_client_factory(
    benchmark: bool, mode: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    args = parse(benchmark, mode, **{"model-registry": Account.create().address,
                                   "agent-reputation-adapter": Account.create().address})
    client = Mock()
    ids = {"benchmarkId": 0, "feedbackIndex": 21} if benchmark else {"attestationId": 0}
    event = "BenchmarkRecorded" if benchmark else "AttestationRecorded"
    client.write.return_value = {"events": [{"event": event, "args": ids}]}
    factory = Mock(return_value=client)
    monkeypatch.setattr(chain, "client_from_args", factory)
    result = submit(args)
    factory.assert_called_once_with(args)
    if mode == "--send":
        assert all(result[field] == value for field, value in ids.items())
    else:
        assert ids.keys().isdisjoint(result)


@pytest.mark.parametrize("benchmark", [False, True])
@pytest.mark.parametrize("stage", ["commit", "sender", "authority", "write"])
def test_client_failures_stop_submission(benchmark: bool, stage: str) -> None:
    args = parse(benchmark, "--send")
    client = Mock()
    error = RuntimeError(f"{stage} unavailable")
    if stage == "commit":
        client.call.side_effect = error
    elif stage == "sender":
        client.sender.side_effect = error
    elif stage == "authority":
        client.call.side_effect = [True, error]
    else:
        client.write.side_effect = error
    with pytest.raises(RuntimeError, match=f"{stage} unavailable") as caught:
        submit(args, client=client)
    assert caught.value is error
    assert client.write.call_count == (1 if stage == "write" else 0)
    client.account.assert_not_called()


def test_failed_write_result_is_preserved() -> None:
    args = parse(True, "--send")
    client = Mock()
    failure = {"ok": False, "error": "submission failed"}
    client.write.return_value = failure
    assert submit(args, client=client) == failure


class ReputationRPC(BaseProvider):
    """In-memory provider: real ABI encoding, no node or HTTP service."""

    def __init__(self, settings: options.ChainSettings) -> None:
        super().__init__()
        registry = settings.model_registry
        self.calls: list[tuple[str, Any]] = []
        self.logs: list[dict[str, Any]] = []
        self.status = 1
        self.responses = {
            "eip712Domain()": encode(
                ["bytes1", "string", "string", "uint256", "address", "bytes32", "uint256[]"],
                [b"\x0f", "ModelRegistry", "1", settings.chain_id, registry, bytes(32), []],
            ),
            "DOMAIN_SEPARATOR()": hash_domain({
                "name": "ModelRegistry", "version": "1", "chainId": settings.chain_id,
                "verifyingContract": registry,
            }),
            "modelRegistry()": encode(["address"], [registry]),
            "commitExists(bytes32)": encode(["bool"], [True]),
            "isAgentAuthority(address,uint256,address)": encode(["bool"], [True]),
            "attest(address,uint256,bytes32,bytes32,bytes32,string)": encode(["uint256"], [900]),
            "submitBenchmark((address,address,uint256,uint256,bytes32,int128,uint8,bytes32,string,string))":
                encode(["uint256", "uint64"], [900, 2]),
        }

    def make_request(self, method: Any, params: Any) -> dict[str, Any]:
        self.calls.append((method, params))
        result: Any
        if method == "eth_call":
            selector = params[0]["data"][:10]
            result = next(
                Web3.to_hex(data) for signature, data in self.responses.items()
                if Web3.to_hex(Web3.keccak(text=signature)[:4]) == selector
            )
        elif method == "eth_sendRawTransaction":
            result = Web3.to_hex(Web3.keccak(HexBytes(params[0])))
        elif method == "eth_getTransactionReceipt":
            result = {"status": hex(self.status), "transactionHash": params[0],
                      "blockNumber": hex(21), "logs": self.logs}
        else:
            result = {
                "eth_chainId": hex(options.SEPOLIA_CHAIN_ID), "eth_getCode": "0x60",
                "eth_getBlockByNumber": {"number": hex(20), "timestamp": hex(900),
                                         "baseFeePerGas": hex(100)},
                "eth_getTransactionCount": hex(3), "eth_estimateGas": hex(70000),
                "eth_maxPriorityFeePerGas": hex(4),
            }[method]
        return {"jsonrpc": "2.0", "id": 1, "result": result}


def event_log(abi: dict[str, Any], address: str, values: dict[str, Any]) -> dict[str, Any]:
    indexed = [field for field in abi["inputs"] if field["indexed"]]
    data = [field for field in abi["inputs"] if not field["indexed"]]
    return {
        "address": Web3.to_checksum_address(address), "logIndex": hex(0),
        "blockNumber": hex(21), "transactionIndex": hex(0),
        "blockHash": Web3.to_hex(Web3.keccak(text="test block")),
        "transactionHash": Web3.to_hex(Web3.keccak(text="test transaction")),
        "topics": [Web3.to_hex(event_abi_to_log_topic(abi))] + [
            Web3.to_hex(encode([field["type"]], [values[field["name"]]])) for field in indexed
        ],
        "data": Web3.to_hex(encode(
            [field["type"] for field in data], [values[field["name"]] for field in data],
        )),
    }


@pytest.mark.parametrize("benchmark", [False, True])
@pytest.mark.parametrize("mode", ["", "--dry-run", "--send"])
def test_real_client_abi_and_modes(
    benchmark: bool, mode: str, monkeypatch: pytest.MonkeyPatch, no_http: Mock,
) -> None:
    account = Account.create()
    args = parse(benchmark, mode, **{
        "model-registry": Account.create().address,
        "agent-reputation-adapter": Account.create().address,
        "sender": account.address,
    })
    settings = options.resolve(args, {})
    rpc = ReputationRPC(settings)
    fixtures = {name: load_abi(name) for name in (ADAPTER, "ModelRegistry")}
    loader = Mock(side_effect=lambda name, abi_dir: fixtures[name])
    monkeypatch.setattr(chain, "load_abi", loader)
    event = "BenchmarkRecorded" if benchmark else "AttestationRecorded"
    ids = {"benchmarkId": 0, "feedbackIndex": 13} if benchmark else {"attestationId": 0}
    values = {
        **ids, "commitHash": HexBytes(COMMIT), "identityRegistry": IDENTITY,
        "reputationRegistry": REP, "agentId": 0, "subjectAgentId": 1,
        "attester": account.address, "schema": HexBytes(SCHEMA), "claimHash": HexBytes(CLAIM),
        "claimURI": ATTEST["claim-uri"], "value": -2, "valueDecimals": 18,
        "benchmarkTag": BENCH["benchmark-tag"],
    }
    event_abi = next(entry for entry in fixtures[ADAPTER]
                     if entry["type"] == "event" and entry["name"] == event)
    # A same-signature log at another address must not supply the returned IDs.
    other_ids = {name: 999 for name in ids}
    rpc.logs = [event_log(event_abi, REP, {**values, **other_ids}),
                event_log(event_abi, settings.agent_reputation_adapter, values)]
    env = {"MODELHUB_PRIVATE_KEY": Web3.to_hex(account.key)} if mode == "--send" else {}
    client = chain.ChainClient(settings, w3=Web3(rpc), environ=env)
    if mode != "--send":
        monkeypatch.setattr(LocalAccount, "sign_transaction", Mock(
            side_effect=AssertionError("preview and dry-run must not sign"),
        ))
        monkeypatch.setattr(client, "account", Mock(side_effect=AssertionError("no key needed")))
    factory = Mock(return_value=client)
    monkeypatch.setattr(chain, "client_from_args", factory)
    result = submit(args)
    factory.assert_called_once_with(args)

    if benchmark:
        signature = "submitBenchmark((address,address,uint256,uint256,bytes32,int128,uint8,bytes32,string,string))"
        types = ["(address,address,uint256,uint256,bytes32,int128,uint8,bytes32,string,string)"]
        inputs = [(IDENTITY, REP, 0, 1, HexBytes(COMMIT), -2, 18, HexBytes(CLAIM), "é" * 32, "")]
    else:
        signature = "attest(address,uint256,bytes32,bytes32,bytes32,string)"
        types = ["address", "uint256", "bytes32", "bytes32", "bytes32", "string"]
        inputs = [IDENTITY, 0, HexBytes(COMMIT), HexBytes(SCHEMA), HexBytes(CLAIM), "é" * 128]
    assert result["calldata"] == Web3.to_hex(Web3.keccak(text=signature)[:4] + encode(types, inputs))
    assert result["mode"] == (mode.removeprefix("--") if mode else "preview")
    assert result["address"].lower() == settings.agent_reputation_adapter
    assert json.loads(json.dumps(result)) == result
    loader.assert_any_call(ADAPTER, settings.abi_dir)
    no_http.assert_not_called()
    sent = [params for method, params in rpc.calls if method == "eth_sendRawTransaction"]
    assert len(sent) == (1 if mode == "--send" else 0)
    if not mode:
        assert not rpc.calls
    elif mode == "--dry-run":
        assert result["simulation"] == ([900, 2] if benchmark else 900)
        assert result["gasEstimate"] == 70000
    if mode == "--send":
        assert all(result[field] == value for field, value in ids.items())
        assert result["status"] == 1
        assert len(result["events"]) == 1
    else:
        assert ids.keys().isdisjoint(result)
