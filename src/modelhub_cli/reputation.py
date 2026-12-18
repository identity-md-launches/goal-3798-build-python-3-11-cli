"""Submit attestations and benchmark feedback to AgentReputationAdapter."""

from __future__ import annotations

import argparse
import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from . import options

if TYPE_CHECKING:
    from .chain import ChainClient

_ADAPTER = "AgentReputationAdapter"


def register(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``attest submit`` and ``benchmark submit`` with shared write modes."""
    for name in ("attest", "benchmark"):
        group = subparsers.add_parser(name, help=f"{name} records on AgentReputationAdapter")
        parser = group.add_subparsers(required=True).add_parser(
            "submit", help="preview, simulate, or send a record",
        )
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


def _hash(value: object, name: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"0x[0-9a-fA-F]{64}", value):
        raise ValueError(f"{name} must be a 0x-prefixed bytes32 value")
    return value


def _text(value: object, name: str, minimum: int = 0, maximum: int = 256) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{name} must be UTF-8 text")
    try:
        size = len(value.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise ValueError(f"{name} must be valid UTF-8 text") from exc
    if not minimum <= size <= maximum:
        raise ValueError(f"{name} must contain {minimum}-{maximum} UTF-8 bytes")
    return value


def _integer(value: object, name: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be an integer in {minimum}..{maximum}")
    return value


def submit(args: argparse.Namespace, *, client: ChainClient | None = None) -> dict[str, Any]:
    """Validate and submit the leaf selected by :func:`register`.

    Preview only encodes the call. Dry-run and send first check the commit and
    sender's agent authority; the adapter enforces its remaining contract rules
    during simulation/gas estimation. Execution and signing belong to the chain
    client. Sent IDs come from receipt events, never counters or simulations.
    """
    if getattr(args, "reputation_command", None) not in {"attest", "benchmark"}:
        raise ValueError("expected attest submit or benchmark submit")
    try:
        mode = options.TransactionMode(getattr(args, "mode", options.TransactionMode.PREVIEW))
    except (TypeError, ValueError) as exc:
        raise ValueError("mode must be preview, dry-run, or send") from exc

    benchmark = args.reputation_command == "benchmark"
    identity = options._validate_address(args.identity_registry, "identityRegistry")
    commit = _hash(args.commit_hash, "commitHash")
    agent = _integer(args.agent_id, "agentId (uint256)", 0, 2**256 - 1)

    params: tuple[Any, ...]
    if benchmark:
        reputation = options._validate_address(args.reputation_registry, "reputationRegistry")
        subject = _integer(args.subject_agent_id, "subjectAgentId (uint256)", 0, 2**256 - 1)
        if subject == agent:
            raise ValueError("subjectAgentId must differ from agentId")
        value = _integer(args.value, "value (int128)", -(2**127), 2**127 - 1)
        decimals = _integer(args.value_decimals, "valueDecimals", 0, 18)
        params = ((
            identity, reputation, agent, subject, commit, value, decimals,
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
    if mode != options.TransactionMode.PREVIEW:
        if not client.call("ModelRegistry", "commitExists", commit):
            raise ValueError("commit does not exist in ModelRegistry")
        if not client.call(_ADAPTER, "isAgentAuthority", identity, agent, client.sender()):
            raise ValueError("sender lacks authority over agent")

    result = client.write(_ADAPTER, function, *params)
    if mode == options.TransactionMode.SEND and result.get("ok") is not False:
        for log in result.get("events", ()) or ():
            if not isinstance(log, Mapping) or log.get("event") != event:
                continue
            values = log.get("args")
            if isinstance(values, Mapping) and all(k in values for k in fields):
                return {**result, **{k: values[k] for k in fields}}
        raise RuntimeError(f"Transaction {result.get('txHash')} mined without complete {event}")
    return result
