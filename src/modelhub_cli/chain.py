"""Sepolia RPC boundary and offline transaction previews."""

from __future__ import annotations

import hashlib
import os
from argparse import Namespace
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from .abi import load_abi
from .options import (
    AGENT_REPUTATION_ADAPTER_ADDRESS,
    MODEL_REGISTRY_ADDRESS,
    SECURITY_STAKING_ADDRESS,
    SEPOLIA_CHAIN_ID,
    ChainSettings,
    TransactionMode,
    resolve,
)

if TYPE_CHECKING:
    from eth_account.signers.local import LocalAccount


class ChainError(RuntimeError):
    """A chain check or transaction failed."""


class StakingFrozenError(ChainError):
    """The caller has not acknowledged the v1 staking freeze."""


# SHA-256 of decoded deployed code, including immutables (docs/contracts.md).
_RUNTIME = {
    MODEL_REGISTRY_ADDRESS: "de7c6aafa0e1a4d4c76bfe3baee2977f72cbd354326d6a1e4f8959a207373f02",
    AGENT_REPUTATION_ADAPTER_ADDRESS: "271eaf82e2626458df5ad444ec37805f6037dfbf5f1cf8ec0bcc0c056b482097",
    SECURITY_STAKING_ADDRESS: "f19798c08bff373de124cbb0bc35b2f9a4f79e1c2b979742c718873e9e64faaa",
}


def to_jsonable(value: Any) -> Any:
    """Normalize Web3 mappings, ABI tuples and bytes (including HexBytes)."""
    if isinstance(value, (bytes, bytearray, memoryview)):
        return "0x" + bytes(value).hex()
    if isinstance(value, Mapping):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [to_jsonable(v) for v in value]
    return value


@contextmanager
def _operation(label: str) -> Iterator[None]:
    # Provider errors may contain credential-bearing URLs or request payloads.
    try:
        yield
    except ChainError:
        raise
    except Exception as exc:
        raise ChainError(f"{label} failed ({type(exc).__name__})") from None


def _checksum(address: str) -> str:
    from web3 import Web3

    return Web3.to_checksum_address(address)


def _arguments(inputs: list[dict[str, Any]], args: tuple[Any, ...]) -> tuple[Any, ...]:
    """Normalize lowercase address arguments without altering address-like strings."""
    def convert(spec: dict[str, Any], value: Any) -> Any:
        if spec["type"] == "address":
            return _checksum(value)
        if spec["type"] == "tuple":
            return _arguments(spec["components"], tuple(value))
        return value

    return tuple(convert(spec, arg) for spec, arg in zip(inputs, args, strict=True))


def _events(target: Any, receipt: Mapping[str, Any]) -> list[dict[str, Any]]:
    from eth_utils import event_abi_to_log_topic

    names = {
        event_abi_to_log_topic(entry): entry["name"]
        for entry in target.abi if entry["type"] == "event"
    }
    events = []
    for log in receipt["logs"]:
        if log["address"].lower() != target.address.lower() or not log["topics"]:
            continue
        name = names.get(bytes(log["topics"][0]))
        if name:
            decoded = target.events[name]().process_log(log)
            events.append({"event": name, "args": to_jsonable(decoded["args"])})
    return events


class ChainClient:
    def __init__(
        self, settings: ChainSettings, *, w3: Any = None,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        self.settings = settings
        self._w3 = w3
        self._env = os.environ if environ is None else environ
        self._block: int | str = "latest"

    def account(self) -> LocalAccount:
        from eth_account import Account

        key = self._env.get("MODELHUB_PRIVATE_KEY")
        if not key:
            raise ChainError("MODELHUB_PRIVATE_KEY is required for signing")
        with _operation("Loading MODELHUB_PRIVATE_KEY"):
            account = Account.from_key(key)
        if self.settings.sender and self.settings.sender.lower() != account.address.lower():
            raise ChainError("Configured sender does not match MODELHUB_PRIVATE_KEY")
        return account

    def sender(self) -> str:
        if self.settings.sender:
            return _checksum(self.settings.sender)
        if self.settings.mode == TransactionMode.PREVIEW:
            raise ChainError("Provide --sender for an offline sender address")
        return self.account().address

    def _node(self) -> Any:
        if self._w3 is None:
            from web3 import Web3

            url = self.settings.require_rpc_url()
            with _operation("Connecting to Sepolia"):
                if url.lower().startswith(("ws:", "wss:")):
                    from web3 import LegacyWebSocketProvider

                    provider = LegacyWebSocketProvider(url)
                else:
                    provider = Web3.HTTPProvider(url)
                self._w3 = Web3(provider)
        with _operation("Checking eth_chainId"):
            if self._w3.eth.chain_id != SEPOLIA_CHAIN_ID or self.settings.chain_id != SEPOLIA_CHAIN_ID:
                raise ChainError(f"Expected Sepolia chain ID {SEPOLIA_CHAIN_ID}")
        return self._w3

    def latest_block(self) -> tuple[int, int]:
        """Pin subsequent reads to this snapshot until refreshed or a send."""
        node = self._node()
        with _operation("Reading latest block"):
            block = node.eth.get_block("latest")
            number, timestamp = int(block["number"]), int(block["timestamp"])
            self._block = number
            return number, timestamp

    def _verify(self, target: Any, name: str, block: int | str) -> None:
        from eth_account.messages import hash_domain

        code = self._w3.eth.get_code(target.address, block_identifier=block)
        if not code or code == "0x":
            raise ChainError(f"No code at {name} address {target.address}")
        expected = _RUNTIME.get(target.address.lower())
        if expected and hashlib.sha256(code).hexdigest() != expected:
            raise ChainError(f"{name} runtime hash differs from pinned deployment")
        registry = _checksum(self.settings.model_registry)
        if name != "ModelRegistry":
            linked = target.functions.modelRegistry().call(block_identifier=block)
            if _checksum(linked) != registry:
                raise ChainError(f"{name} links to a different ModelRegistry")
            return
        domain = target.functions.eip712Domain().call(block_identifier=block)
        if (domain[1], domain[2], domain[3], _checksum(domain[4])) != (
            name, "1", SEPOLIA_CHAIN_ID, registry
        ):
            raise ChainError("Unexpected ModelRegistry EIP-712 domain")
        separator = hash_domain({
            "name": name, "version": "1", "chainId": SEPOLIA_CHAIN_ID,
            "verifyingContract": registry,
        })
        if target.functions.DOMAIN_SEPARATOR().call(block_identifier=block) != separator:
            raise ChainError("Unexpected ModelRegistry DOMAIN_SEPARATOR")

    def _bind(
        self, contract: str, function: str, args: tuple[Any, ...], *, offline: bool = False,
    ) -> tuple[Any, Any]:
        from web3 import Web3

        addresses = {
            "ModelRegistry": self.settings.model_registry,
            "AgentReputationAdapter": self.settings.agent_reputation_adapter,
            "SecurityStaking": self.settings.security_staking,
        }
        if contract not in addresses:
            raise ChainError(f"Unknown contract {contract}")
        abi = load_abi(contract, self.settings.abi_dir)
        node = Web3() if offline else self._node()
        with _operation(f"Binding {contract}.{function}"):
            target = node.eth.contract(address=_checksum(addresses[contract]), abi=abi)
            # Published function names are unique across each contract's ABI.
            spec = next(
                (e for e in abi if e["type"] == "function" and e["name"] == function),
                None,
            )
            if spec is None:
                raise ChainError(f"Unknown function {contract}.{function}")
            bound = target.functions[function](*_arguments(spec["inputs"], args))
        if not offline:
            with _operation(f"Verifying {contract}"):
                self._verify(target, contract, self._block)
        return target, bound

    def call(self, contract: str, function: str, *args: Any) -> Any:
        _, bound = self._bind(contract, function, args)
        with _operation(f"Calling {contract}.{function}"):
            return bound.call(block_identifier=self._block)

    def write(self, contract: str, function: str, *args: Any) -> dict[str, Any]:
        if contract == "SecurityStaking" and self.settings.force_v1_staking is not True:
            raise StakingFrozenError("SecurityStaking is frozen pending v2. Requires --force-v1-staking")
        mode = TransactionMode(self.settings.mode)
        if mode == TransactionMode.SEND:
            self._block = "latest"
        target, bound = self._bind(contract, function, args, offline=mode == TransactionMode.PREVIEW)
        with _operation(f"Encoding {contract}.{function}"):
            data = target.encode_abi(function, args=bound.args)
        result = {
            "mode": mode.value, "contract": contract, "address": target.address,
            "function": function, "args": to_jsonable(args), "calldata": data,
        }
        if mode == TransactionMode.PREVIEW:
            return result
        if mode == TransactionMode.DRY_RUN:
            tx = {"from": self.sender()}
            with _operation(f"Simulating {contract}.{function}"):
                result["simulation"] = to_jsonable(bound.call(tx, block_identifier=self._block))
                result["gasEstimate"] = bound.estimate_gas(tx)
            return result
        if mode != TransactionMode.SEND:
            raise ChainError("Only --send permits broadcasting")
        result.update(self._send(target, bound, data))
        return result

    def _send(self, target: Any, bound: Any, data: str) -> dict[str, Any]:
        account = self.account()
        eth = self._w3.eth
        with _operation("Preparing EIP-1559 transaction"):
            base = eth.get_block("latest")["baseFeePerGas"]
            tip = eth.max_priority_fee
            tx = {
                "type": 2, "chainId": SEPOLIA_CHAIN_ID,
                "to": target.address, "data": data, "value": 0,
                "nonce": eth.get_transaction_count(account.address, "pending"),
                "gas": bound.estimate_gas({"from": account.address}),
                "maxPriorityFeePerGas": tip, "maxFeePerGas": 2 * base + tip,
            }
        with _operation("Signing transaction"):
            signed = account.sign_transaction(tx)
        with _operation("Broadcasting transaction"):
            tx_hash = eth.send_raw_transaction(signed.raw_transaction)
        identifier = to_jsonable(tx_hash)
        with _operation(f"Reading receipt for {identifier}"):
            receipt = eth.wait_for_transaction_receipt(tx_hash)
            if receipt["status"] != 1:
                raise ChainError(f"Transaction {identifier} reverted")
            return {
                "txHash": identifier, "status": receipt["status"],
                "blockNumber": receipt["blockNumber"], "events": _events(target, receipt),
            }


def client_from_args(args: Namespace) -> ChainClient:
    return ChainClient(resolve(args))
