"""Offline tests for ``repo create`` with a recording client and a fake RPC."""

from __future__ import annotations

import argparse
import json
from typing import Any

import pytest
from eth_abi import encode
from eth_account import Account
from eth_account.messages import hash_domain
from eth_utils import keccak
from web3 import Web3
from web3.providers import BaseProvider

from modelhub_cli import chain, repo
from modelhub_cli.options import SEPOLIA_CHAIN_ID, resolve

REG = "ModelRegistry"
SLUG = "acme/llama-3.1_8b"
REPO_ID = keccak(text=SLUG)
BASE_ID = keccak(text="acme/base")
BASE_HEX = "0x" + BASE_ID.hex()
ZERO = bytes(32)
MODES = {"preview": (), "dry-run": ("--dry-run",), "send": ("--send",)}
DERIVED = {"FINETUNE": 1, "QUANTIZED": 2, "ADAPTER": 3, "MERGE": 4}


class FakeClient:
    """Records the client calls in order and knows a fixed set of repositories."""

    def __init__(self, *existing: bytes) -> None:
        self.existing = existing
        self.log: list[tuple[Any, ...]] = []

    def call(self, contract: str, function: str, *args: Any) -> bool:
        assert (contract, function) == (REG, "repoExists")
        self.log.append(("call", *args))
        return args[0] in self.existing

    def write(self, contract: str, function: str, *args: Any) -> dict[str, Any]:
        self.log.append(("write", contract, function, *args))
        return {"calldata": "0x1234"}


def parse(*argv: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    repo.register(parser.add_subparsers(required=True))
    return parser.parse_args(["repo", "create", *argv])


def run(client: Any, *argv: str) -> dict[str, Any]:
    args = parse(*argv)
    return args.handler(args, client=client)


@pytest.mark.parametrize("slug", ["abc", "0-9", "a" * 96, "a._/-b", "a--b", SLUG])
def test_valid_slug(slug: str) -> None:
    client = FakeClient()
    result = run(client, "--slug", slug, "--relation", "BASE")
    assert client.log == [("write", REG, "createRepo", slug, ZERO, 0)]
    assert result["repoId"] == "0x" + keccak(text=slug).hex()


@pytest.mark.parametrize("slug", [
    "", "ab", "a" * 97, "Abc", "abC", "-abc", "abc-", ".abc", "abc/", "_abc", "abc_",
    "a b", "a\\b", "a@b", "modèle", "a\u0661b", "abc\n", "\nabc",
])
def test_invalid_slug(slug: str) -> None:
    client = FakeClient()
    with pytest.raises(ValueError, match="--slug must be 3-96"):
        run(client, f"--slug={slug}", "--relation", "BASE", "--send")
    assert not client.log


@pytest.mark.parametrize("relation, value", DERIVED.items())
def test_derived_relation(relation: str, value: int) -> None:
    client = FakeClient(BASE_ID)
    result = run(client, "--slug", SLUG, "--relation", relation, "--base-repo-id", BASE_HEX)
    assert client.log == [("write", REG, "createRepo", SLUG, BASE_ID, value)]
    assert type(client.log[0][-1]) is int
    assert result == {
        "calldata": "0x1234", "repoId": "0x" + REPO_ID.hex(), "slug": SLUG,
        "relation": relation, "baseRepoId": BASE_HEX,
    }


@pytest.mark.parametrize("relation", DERIVED)
@pytest.mark.parametrize("base, message", [
    (None, "requires --base-repo-id"),
    ("0x" + "00" * 32, "must not be zero"),
    ("", "64 hexadecimal"),
    (BASE_HEX[2:], "64 hexadecimal"),
    (BASE_HEX[:-2], "64 hexadecimal"),
    (BASE_HEX + "00", "64 hexadecimal"),
    (BASE_HEX + "\n", "64 hexadecimal"),
    ("0x" + "zz" * 32, "64 hexadecimal"),
])
def test_invalid_base(relation: str, base: str | None, message: str) -> None:
    client = FakeClient()
    extra = () if base is None else (f"--base-repo-id={base}",)
    with pytest.raises(ValueError, match=message):
        run(client, "--slug", SLUG, "--relation", relation, "--send", *extra)
    assert not client.log


@pytest.mark.parametrize("base", [BASE_HEX, "0x" + "00" * 32])
def test_base_relation_takes_no_base(base: str) -> None:
    client = FakeClient(BASE_ID)
    with pytest.raises(ValueError, match="BASE takes no --base-repo-id"):
        run(client, "--slug", SLUG, "--relation", "BASE", "--base-repo-id", base, "--send")
    assert not client.log


@pytest.mark.parametrize("argv", [
    ("--slug", SLUG), ("--relation", "BASE"),
    ("--slug", SLUG, "--relation", "base"), ("--slug", SLUG, "--relation", "0"),
    ("--slug", SLUG, "--relation", "BASE", "--dry-run", "--send"),
])
def test_usage_errors(argv: tuple[str, ...]) -> None:
    with pytest.raises(SystemExit) as exc:
        parse(*argv)
    assert exc.value.code == 2


@pytest.mark.parametrize("flag", ["--dry-run", "--send"])
def test_checks_precede_write(flag: str) -> None:
    client = FakeClient(BASE_ID)
    run(client, "--slug", SLUG, "--relation", "MERGE", "--base-repo-id", BASE_HEX, flag)
    assert client.log == [
        ("call", REPO_ID), ("call", BASE_ID),
        ("write", REG, "createRepo", SLUG, BASE_ID, 4),
    ]
    client = FakeClient()
    run(client, "--slug", SLUG, "--relation", "BASE", flag)
    assert client.log == [("call", REPO_ID), ("write", REG, "createRepo", SLUG, ZERO, 0)]


@pytest.mark.parametrize("flag", ["--dry-run", "--send"])
def test_existing_slug_refused(flag: str) -> None:
    client = FakeClient(REPO_ID, BASE_ID)
    with pytest.raises(ValueError, match="already exists"):
        run(client, "--slug", SLUG, "--relation", "ADAPTER", "--base-repo-id", BASE_HEX, flag)
    assert client.log == [("call", REPO_ID)]


@pytest.mark.parametrize("flag", ["--dry-run", "--send"])
def test_missing_base_refused(flag: str) -> None:
    client = FakeClient()
    with pytest.raises(ValueError, match=f"Base repository {BASE_HEX} does not exist"):
        run(client, "--slug", SLUG, "--relation", "ADAPTER", "--base-repo-id", BASE_HEX, flag)
    assert client.log == [("call", REPO_ID), ("call", BASE_ID)]


def selector(signature: str) -> str:
    return "0x" + keccak(text=signature)[:4].hex()


class FakeRPC(BaseProvider):
    """Serves the registry reads and accepts one createRepo transaction."""

    def __init__(self, registry: str, owner: str) -> None:
        super().__init__()
        self.registry = Web3.to_checksum_address(registry)
        self.owner = owner
        self.methods: list[str] = []
        domain = {"name": REG, "version": "1", "chainId": SEPOLIA_CHAIN_ID,
                  "verifyingContract": self.registry}
        self.reads = {
            selector("eip712Domain()"): encode(
                ["bytes1", "string", "string", "uint256", "address", "bytes32", "uint256[]"],
                [b"\x0f", REG, "1", SEPOLIA_CHAIN_ID, self.registry, ZERO, []],
            ),
            selector("DOMAIN_SEPARATOR()"): hash_domain(domain),
            selector("createRepo(string,bytes32,uint8)"): REPO_ID,
        }

    def eth_call(self, data: str) -> str:
        if data[:10] == selector("repoExists(bytes32)"):
            return Web3.to_hex(encode(["bool"], [data[10:] == BASE_ID.hex()]))
        return Web3.to_hex(self.reads[data[:10]])

    def receipt(self, tx_hash: str) -> dict[str, Any]:
        log = {
            "address": self.registry, "logIndex": "0x0", "transactionIndex": "0x0",
            "transactionHash": tx_hash, "blockHash": Web3.to_hex(ZERO),
            "blockNumber": hex(21), "removed": False,
            "topics": [
                Web3.to_hex(keccak(text="RepoCreated(bytes32,address,bytes32,uint8,string)")),
                Web3.to_hex(REPO_ID), Web3.to_hex(encode(["address"], [self.owner])), BASE_HEX,
            ],
            "data": Web3.to_hex(encode(["uint8", "string"], [2, SLUG])),
        }
        return {"status": "0x1", "transactionHash": tx_hash, "blockNumber": hex(21), "logs": [log]}

    def make_request(self, method: Any, params: Any) -> Any:
        self.methods.append(method)
        result: Any
        if method == "eth_call":
            result = self.eth_call(params[0]["data"])
        elif method == "eth_sendRawTransaction":
            result = Web3.to_hex(keccak(hexstr=params[0]))
        elif method == "eth_getTransactionReceipt":
            result = self.receipt(params[0])
        else:
            result = {
                "eth_chainId": hex(SEPOLIA_CHAIN_ID), "eth_getCode": "0x60",
                "eth_getBlockByNumber": {"number": hex(20), "timestamp": hex(900),
                                         "baseFeePerGas": hex(100)},
                "eth_getTransactionCount": hex(3), "eth_estimateGas": hex(70000),
                "eth_maxPriorityFeePerGas": hex(4),
            }[method]
        return {"jsonrpc": "2.0", "id": 1, "result": result}


@pytest.mark.parametrize("mode, flags", MODES.items())
def test_modes_through_chain_client(
    mode: str, flags: tuple[str, ...], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without a client the handler builds one and ABI-encodes the real call."""
    account = Account.create()
    registry = Account.create().address
    rpc = FakeRPC(registry, account.address)

    def client_from_args(args: argparse.Namespace) -> chain.ChainClient:
        env = {"MODELHUB_PRIVATE_KEY": account.key.hex()}
        return chain.ChainClient(resolve(args, {}), w3=Web3(rpc), environ=env)

    monkeypatch.setattr(chain, "client_from_args", client_from_args)
    args = parse("--slug", SLUG, "--relation", "QUANTIZED", "--base-repo-id", BASE_HEX,
                 "--model-registry", registry, *flags)
    result = json.loads(json.dumps(args.handler(args)))

    assert result["mode"] == mode
    assert result["repoId"] == "0x" + REPO_ID.hex()
    assert result["args"] == [SLUG, BASE_HEX, 2]
    assert result["calldata"] == (
        selector("createRepo(string,bytes32,uint8)")
        + encode(["string", "bytes32", "uint8"], [SLUG, BASE_ID, 2]).hex()
    )
    assert rpc.methods.count("eth_sendRawTransaction") == (mode == "send")
    if mode == "preview":
        assert not rpc.methods
    elif mode == "dry-run":
        assert result["simulation"] == result["repoId"]
    else:
        assert result["events"] == [{"event": "RepoCreated", "args": {
            "repoId": result["repoId"], "owner": account.address, "baseRepoId": BASE_HEX,
            "relation": 2, "slug": SLUG,
        }}]
