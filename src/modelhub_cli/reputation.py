"""Submit attestations and benchmark feedback to AgentReputationAdapter."""
from __future__ import annotations

import argparse
import re
from typing import TYPE_CHECKING, Any

from . import options

if TYPE_CHECKING:
    from .chain import ChainClient

_ADAPTER = "AgentReputationAdapter"


def register(subparsers: argparse._SubParsersAction) -> None:
    for name in ("attest", "benchmark"):
        group = subparsers.add_parser(name)
        parser = group.add_subparsers(required=True).add_parser("submit")
        parser.add_argument("--identity-registry", required=True)
        parser.add_argument("--agent-id", required=True, type=int)
        parser.add_argument("--commit-hash", required=True)
        if name == "attest":
            parser.add_argument("--schema", required=True)
            parser.add_argument("--claim-hash", required=True)
            parser.add_argument("--claim-uri", default="")
        else:
            parser.add_argument("--reputation-registry", required=True)
            parser.add_argument("--subject-agent-id", required=True, type=int)
            parser.add_argument("--value", required=True, type=int)
            parser.add_argument("--value-decimals", required=True, type=int)
            parser.add_argument("--result-hash", required=True)
            parser.add_argument("--benchmark-tag", required=True)
            parser.add_argument("--result-uri", default="")
        options.add_chain_options(parser, write=True)
        parser.set_defaults(handler=submit, reputation_command=name)


def _hash(value: str, name: str) -> str:
    if not re.fullmatch(r"0x[0-9a-fA-F]{64}", value):
        raise ValueError(f"{name} must be a 0x-prefixed bytes32 value")
    return value


def _text(value: str, name: str, minimum: int = 0, maximum: int = 256) -> str:
    if not minimum <= len(value.encode("utf-8")) <= maximum:
        raise ValueError(f"{name} must contain {minimum}-{maximum} UTF-8 bytes")
    return value


def submit(args: argparse.Namespace, *, client: ChainClient | None = None) -> dict[str, Any]:
    benchmark = args.reputation_command == "benchmark"
    identity = options._validate_address(args.identity_registry, "identityRegistry")
    commit = _hash(args.commit_hash, "commitHash")
    agent = args.agent_id
    if not 0 <= agent < 2**256:
        raise ValueError("agentId must fit uint256")

    params: tuple[Any, ...]
    if benchmark:
        reputation = options._validate_address(args.reputation_registry, "reputationRegistry")
        subject = args.subject_agent_id
        if not 0 <= subject < 2**256:
            raise ValueError("subjectAgentId must fit uint256")
        if subject == agent:
            raise ValueError("subjectAgentId must differ from agentId")
        if not -(2**127) <= args.value < 2**127:
            raise ValueError("value must fit int128")
        if not 0 <= args.value_decimals <= 18:
            raise ValueError("valueDecimals must be 0-18")
        params = ((
            identity, reputation, agent, subject, commit, args.value, args.value_decimals,
            _hash(args.result_hash, "resultHash"),
            _text(args.benchmark_tag, "benchmarkTag", 1, 64),
            _text(args.result_uri, "resultURI"),
        ),)
        function, event = "submitBenchmark", "BenchmarkRecorded"
        fields = ("benchmarkId", "feedbackIndex")
    else:
        params = (
            identity, agent, commit, _hash(args.schema, "schema"),
            _hash(args.claim_hash, "claimHash"), _text(args.claim_uri, "claimURI"),
        )
        function, event = "attest", "AttestationRecorded"
        fields = ("attestationId",)

    if client is None:
        from . import chain
        client = chain.client_from_args(args)
    if args.mode != options.TransactionMode.PREVIEW:
        if not client.call("ModelRegistry", "commitExists", commit):
            raise ValueError("commit does not exist in ModelRegistry")
        if not client.call(_ADAPTER, "isAgentAuthority", identity, agent, client.sender()):
            raise ValueError("sender lacks authority over agent")

    result = client.write(_ADAPTER, function, *params)
    if args.mode == options.TransactionMode.SEND:
        for log in result.get("events", []):
            if log["event"] == event and all(k in log["args"] for k in fields):
                return {**result, **{k: log["args"][k] for k in fields}}
        raise RuntimeError(f"Transaction {result.get('txHash')} mined without complete {event}")
    return result
