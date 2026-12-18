"""Offline contract boundary tests."""
import argparse
from unittest.mock import Mock, call

import pytest

from modelhub_cli.reputation import register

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


def parse(benchmark: bool, mode: str = "", **updates: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    register(parser.add_subparsers(required=True))
    fields = {"identity-registry": IDENTITY, "agent-id": "0", "commit-hash": COMMIT}
    fields.update(BENCH if benchmark else ATTEST)
    fields.update(updates)
    argv = ["benchmark" if benchmark else "attest", "submit"]
    argv.extend(f"--{key}={value}" for key, value in fields.items())
    return parser.parse_args(argv + ([mode] if mode else []))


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
def test_invalid(field: str, bad: str) -> None:
    args = parse(field in BENCH, "--send", **{field: bad})
    client = Mock()
    with pytest.raises(ValueError):
        args.handler(args, client=client)
    assert not client.method_calls


@pytest.mark.parametrize("benchmark", [False, True])
@pytest.mark.parametrize("exists", [False, True])
def test_preflight(benchmark: bool, exists: bool) -> None:
    args = parse(benchmark, "--dry-run")
    client = Mock()
    client.call.side_effect = [exists, False]
    with pytest.raises(ValueError, match="authority" if exists else "commit"):
        args.handler(args, client=client)
    assert client.call.call_count == 1 + int(exists)
    client.write.assert_not_called()


def test_missing_event() -> None:
    args = parse(True, "--send")
    client = Mock()
    client.write.return_value = {"events": [], "txHash": COMMIT}
    with pytest.raises(RuntimeError, match=COMMIT):
        args.handler(args, client=client)
