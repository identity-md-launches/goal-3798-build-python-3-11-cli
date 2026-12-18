"""Argument helpers and lazy, validated Sepolia settings for :mod:`modelhub_cli`.

The public entry points are :func:`add_chain_options`, :func:`add_mode`, and
:func:`resolve`.  They deliberately do not contact an RPC endpoint: callers
that actually need chain access must call :meth:`ChainSettings.require_rpc_url`.
"""

from __future__ import annotations

import argparse
import os
import re
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Final, Mapping
from urllib.parse import urlparse


SEPOLIA_CHAIN_ID: Final = 11_155_111
"""The only supported network chain ID (Ethereum Sepolia)."""

MODEL_REGISTRY_ADDRESS: Final = "0x733e096be00cd6c20ef0ee06258f4bf48ff3324b"
"""Pinned immutable, ownerless ModelRegistry deployment address."""

AGENT_REPUTATION_ADAPTER_ADDRESS: Final = "0xfd79f7f9e45f8cdafa5950c000f3a83a83fac026"
"""Pinned append-only, ownerless AgentReputationAdapter deployment address."""

SECURITY_STAKING_ADDRESS: Final = "0xbdff2623234cc113f38011cffd5b0eb2c42a5ad5"
"""Pinned frozen SecurityStaking deployment address."""

ENV_RPC_URL: Final = "MODELHUB_RPC_URL"
ENV_ABI_DIR: Final = "MODELHUB_ABI_DIR"
ENV_SENDER: Final = "MODELHUB_SENDER"
ENV_MODEL_REGISTRY: Final = "MODELHUB_MODEL_REGISTRY"
ENV_AGENT_REPUTATION_ADAPTER: Final = "MODELHUB_AGENT_REPUTATION_ADAPTER"
ENV_SECURITY_STAKING: Final = "MODELHUB_SECURITY_STAKING"

# The *_ADDRESS spellings are accepted for interoperability with deployment
# tooling.  If both spellings are supplied they must resolve to the same value.
_ADDRESS_ENV_ALIASES: Final[dict[str, tuple[str, ...]]] = {
    "model_registry": (ENV_MODEL_REGISTRY, "MODELHUB_MODEL_REGISTRY_ADDRESS"),
    "agent_reputation_adapter": (
        ENV_AGENT_REPUTATION_ADAPTER,
        "MODELHUB_AGENT_REPUTATION_ADAPTER_ADDRESS",
    ),
    "security_staking": (ENV_SECURITY_STAKING, "MODELHUB_SECURITY_STAKING_ADDRESS"),
}

_ADDRESS_RE: Final = re.compile(r"^0x[0-9a-fA-F]{40}$")
_ZERO_ADDRESS: Final = "0x" + "0" * 40
_MASK_64: Final = (1 << 64) - 1


class ConfigurationError(ValueError):
    """Raised when CLI/environment settings cannot safely target Sepolia."""


class TransactionMode(StrEnum):
    """Transaction execution mode selected by ``--dry-run`` or ``--send``."""

    PREVIEW = "preview"
    DRY_RUN = "dry-run"
    SEND = "send"


@dataclass(frozen=True, slots=True)
class ChainSettings:
    """Resolved chain settings, with CLI values taking precedence over environment.

    Fields are ``chain_id``, ``model_registry``, ``agent_reputation_adapter``,
    ``security_staking``, ``rpc_url``, ``abi_dir``, ``sender``, ``mode``, and
    ``force_v1_staking``.  The three contract fields are public addresses;
    ``sender`` is likewise only a public address, never a key or signature.
    ``rpc_url`` is intentionally optional so manifest and other offline commands
    do not need a provider.  Chain clients should call :meth:`require_rpc_url`
    immediately before building an RPC connection.  No signing material is kept
    in this object; ``sender`` is only a public Ethereum address.
    """

    chain_id: int
    model_registry: str
    agent_reputation_adapter: str
    security_staking: str
    rpc_url: str | None = field(repr=False)
    abi_dir: Path | None = None
    sender: str | None = None
    mode: TransactionMode = TransactionMode.PREVIEW
    force_v1_staking: bool = False

    @property
    def model_registry_address(self) -> str:
        """ModelRegistry address, retained as an explicit integration alias."""

        return self.model_registry

    @property
    def agent_reputation_adapter_address(self) -> str:
        """AgentReputationAdapter address, retained as an integration alias."""

        return self.agent_reputation_adapter

    @property
    def security_staking_address(self) -> str:
        """SecurityStaking address, retained as an explicit integration alias."""

        return self.security_staking

    def require_rpc_url(self) -> str:
        """Return the configured RPC URL or raise only when chain access is attempted."""

        if self.rpc_url is None:
            raise ConfigurationError(
                "an RPC URL is required for chain access; pass --rpc-url or set "
                f"{ENV_RPC_URL}"
            )
        return self.rpc_url


def add_mode(parser: argparse.ArgumentParser) -> None:
    """Add exclusive write-mode flags: ``--dry-run`` and ``--send``.

    With neither flag the resulting ``args.mode`` is ``"preview"``.  Preview
    performs no send and is the default for all command leaves that opt in.
    """

    # Do not let ``--send`` be silently parsed as the shared ``--sender`` flag.
    parser.allow_abbrev = False
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        dest="mode",
        action="store_const",
        const=TransactionMode.DRY_RUN,
        default=TransactionMode.PREVIEW,
        help="build and display a transaction without broadcasting it",
    )
    mode.add_argument(
        "--send",
        dest="mode",
        action="store_const",
        const=TransactionMode.SEND,
        help="allow this write command to broadcast a transaction",
    )


def add_chain_options(
    parser: argparse.ArgumentParser, *, write: bool = False, staking: bool = False
) -> None:
    """Add shared chain settings to a command parser.

    The CLI options are ``--rpc-url``, ``--abi-dir``, ``--sender``,
    ``--model-registry``, ``--agent-reputation-adapter``, and
    ``--security-staking``.  Their environment fallbacks are respectively
    ``MODELHUB_RPC_URL``, ``MODELHUB_ABI_DIR``, ``MODELHUB_SENDER``,
    ``MODELHUB_MODEL_REGISTRY``, ``MODELHUB_AGENT_REPUTATION_ADAPTER``, and
    ``MODELHUB_SECURITY_STAKING``.  The three ``*_ADDRESS`` environment
    spellings are compatible address aliases.

    Set ``write=True`` only on write command leaves to expose :func:`add_mode`.
    Set ``staking=True`` only on staking command parsers to expose the explicit
    ``--force-v1-staking`` acknowledgement.  The acknowledgement has no
    environment equivalent and does not select ``--send``.
    """

    # Exact option matching avoids aliases such as --send becoming --sender.
    parser.allow_abbrev = False
    parser.add_argument("--rpc-url", metavar="URL", default=None, help="Sepolia RPC URL")
    parser.add_argument("--abi-dir", metavar="DIR", default=None, help="directory containing ABI JSON")
    parser.add_argument("--sender", metavar="ADDRESS", default=None, help="public sender address")
    parser.add_argument(
        "--model-registry", metavar="ADDRESS", default=None, help="ModelRegistry override"
    )
    parser.add_argument(
        "--agent-reputation-adapter",
        metavar="ADDRESS",
        default=None,
        help="AgentReputationAdapter override",
    )
    parser.add_argument(
        "--security-staking", metavar="ADDRESS", default=None, help="SecurityStaking override"
    )
    if write:
        add_mode(parser)
    if staking:
        parser.add_argument(
            "--force-v1-staking",
            action="store_true",
            default=False,
            help="explicitly acknowledge frozen SecurityStaking v1 for a staking interface",
        )


def resolve(
    args: argparse.Namespace, environ: Mapping[str, str] | None = None
) -> ChainSettings:
    """Resolve and validate settings as CLI, then environment, then pinned values.

    ``environ`` is injectable for deterministic callers and tests; omitted uses
    :data:`os.environ`.  Resolution is offline and never requires an RPC URL.
    ``MODELHUB_CHAIN_ID`` is not an override: when present it must equal
    ``11155111``.
    """

    env = os.environ if environ is None else environ
    _assert_pinned_chain(args, env)

    model_registry = _resolve_address(
        args, env, "model_registry", MODEL_REGISTRY_ADDRESS
    )
    reputation = _resolve_address(
        args, env, "agent_reputation_adapter", AGENT_REPUTATION_ADAPTER_ADDRESS
    )
    staking = _resolve_address(args, env, "security_staking", SECURITY_STAKING_ADDRESS)
    _reject_contract_aliases(model_registry, reputation, staking)

    rpc_url = _resolve_scalar(args, env, "rpc_url", ENV_RPC_URL)
    if rpc_url is not None:
        rpc_url = _validate_rpc_url(rpc_url, "RPC URL")

    abi_dir_value = _resolve_scalar(args, env, "abi_dir", ENV_ABI_DIR)
    abi_dir = _validate_abi_dir(abi_dir_value) if abi_dir_value is not None else None

    sender_value = _resolve_scalar(args, env, "sender", ENV_SENDER)
    sender = _validate_address(sender_value, "sender") if sender_value is not None else None

    mode = _resolve_mode(getattr(args, "mode", TransactionMode.PREVIEW))
    force = getattr(args, "force_v1_staking", False)
    if not isinstance(force, bool):
        raise ConfigurationError("force_v1_staking must be a boolean")

    return ChainSettings(
        chain_id=SEPOLIA_CHAIN_ID,
        model_registry=model_registry,
        agent_reputation_adapter=reputation,
        security_staking=staking,
        rpc_url=rpc_url,
        abi_dir=abi_dir,
        sender=sender,
        mode=mode,
        force_v1_staking=force,
    )


def _resolve_address(
    args: argparse.Namespace,
    env: Mapping[str, str],
    field_name: str,
    pinned: str,
) -> str:
    cli_value = getattr(args, field_name, None)
    if cli_value is not None:
        return _validate_address(cli_value, f"--{field_name.replace('_', '-')}")

    candidates = [(name, env[name]) for name in _ADDRESS_ENV_ALIASES[field_name] if name in env]
    if not candidates:
        return pinned
    parsed = [(_validate_address(value, name), name) for name, value in candidates]
    if len({address for address, _ in parsed}) != 1:
        names = ", ".join(name for _, name in parsed)
        raise ConfigurationError(f"conflicting address environment aliases: {names}")
    return parsed[0][0]


def _resolve_scalar(
    args: argparse.Namespace, env: Mapping[str, str], field_name: str, env_name: str
) -> str | None:
    """Return a CLI value when supplied, otherwise a non-empty env value."""

    value = getattr(args, field_name, None)
    if value is not None:
        if not isinstance(value, str):
            raise ConfigurationError(f"--{field_name.replace('_', '-')} must be text")
        return value
    return env.get(env_name)


def _assert_pinned_chain(args: argparse.Namespace, env: Mapping[str, str]) -> None:
    """Reject attempted chain-ID overrides while accepting the pinned value itself."""

    supplied = getattr(args, "chain_id", None)
    if supplied is None:
        supplied = env.get("MODELHUB_CHAIN_ID")
    if supplied is None:
        return
    try:
        chain_id = int(supplied)
    except (TypeError, ValueError) as exc:
        raise ConfigurationError("chain ID must be pinned to 11155111") from exc
    if chain_id != SEPOLIA_CHAIN_ID:
        raise ConfigurationError("modelhub-cli only supports Sepolia chain ID 11155111")


def _resolve_mode(value: object) -> TransactionMode:
    if isinstance(value, TransactionMode):
        return value
    try:
        return TransactionMode(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ConfigurationError("mode must be preview, dry-run, or send") from exc


def _validate_abi_dir(value: str) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError("ABI directory must be a non-empty path")
    return Path(value).expanduser()


def _validate_rpc_url(value: str, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ConfigurationError(f"{label} must be a non-empty HTTP(S) or WS(S) URL")
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https", "ws", "wss"} or not parsed.netloc:
        raise ConfigurationError(f"{label} must be a non-empty HTTP(S) or WS(S) URL")
    return value


def _validate_address(value: object, label: str) -> str:
    if not isinstance(value, str) or not _ADDRESS_RE.fullmatch(value):
        raise ConfigurationError(f"{label} must be a 20-byte 0x-prefixed hexadecimal address")
    if value == _ZERO_ADDRESS or value.lower() == _ZERO_ADDRESS:
        raise ConfigurationError(f"{label} cannot be the zero address")
    hex_part = value[2:]
    if not (hex_part.islower() or hex_part.isupper()) and not _is_eip55_checksum(value):
        raise ConfigurationError(f"{label} has an invalid mixed-case EIP-55 checksum")
    return "0x" + hex_part.lower()


def _reject_contract_aliases(*addresses: str) -> None:
    if len(set(addresses)) != len(addresses):
        raise ConfigurationError("contract address overrides must not alias one another")


def _is_eip55_checksum(address: str) -> bool:
    lower = address[2:].lower()
    digest = _keccak_256(lower.encode("ascii")).hex()
    for index, char in enumerate(address[2:]):
        if char.isalpha():
            expected_upper = int(digest[index], 16) >= 8
            if char.isupper() != expected_upper:
                return False
    return True


def _keccak_256(data: bytes) -> bytes:
    """Compute Keccak-256 without making address validation depend on web3."""

    rate = 136
    padded = bytearray(data)
    padded.append(0x01)  # Keccak padding (distinct from SHA3's 0x06).
    padded.extend(b"\x00" * ((rate - len(padded) % rate - 1) % rate))
    padded.append(0x80)
    state = [0] * 25
    for offset in range(0, len(padded), rate):
        block = padded[offset : offset + rate]
        for index, byte in enumerate(block):
            state[index // 8] ^= byte << (8 * (index % 8))
        _keccak_f1600(state)
    return b"".join(word.to_bytes(8, "little") for word in state)[:32]


def _keccak_f1600(state: list[int]) -> None:
    rotation = (
        (0, 36, 3, 41, 18),
        (1, 44, 10, 45, 2),
        (62, 6, 43, 15, 61),
        (28, 55, 25, 21, 56),
        (27, 20, 39, 8, 14),
    )
    round_constants = (
        0x0000000000000001, 0x0000000000008082, 0x800000000000808A,
        0x8000000080008000, 0x000000000000808B, 0x0000000080000001,
        0x8000000080008081, 0x8000000000008009, 0x000000000000008A,
        0x0000000000000088, 0x0000000080008009, 0x000000008000000A,
        0x000000008000808B, 0x800000000000008B, 0x8000000000008089,
        0x8000000000008003, 0x8000000000008002, 0x8000000000000080,
        0x000000000000800A, 0x800000008000000A, 0x8000000080008081,
        0x8000000000008080, 0x0000000080000001, 0x8000000080008008,
    )
    for constant in round_constants:
        column = [
            state[x] ^ state[x + 5] ^ state[x + 10] ^ state[x + 15] ^ state[x + 20]
            for x in range(5)
        ]
        d = [column[(x - 1) % 5] ^ _rotl64(column[(x + 1) % 5], 1) for x in range(5)]
        for x in range(5):
            for y in range(5):
                state[x + 5 * y] = (state[x + 5 * y] ^ d[x]) & _MASK_64

        rotated = [0] * 25
        for x in range(5):
            for y in range(5):
                rotated[y + 5 * ((2 * x + 3 * y) % 5)] = _rotl64(
                    state[x + 5 * y], rotation[x][y]
                )

        for x in range(5):
            for y in range(5):
                state[x + 5 * y] = (
                    rotated[x + 5 * y]
                    ^ ((~rotated[(x + 1) % 5 + 5 * y]) & rotated[(x + 2) % 5 + 5 * y])
                ) & _MASK_64
        state[0] ^= constant


def _rotl64(value: int, amount: int) -> int:
    return ((value << amount) | (value >> (64 - amount))) & _MASK_64 if amount else value
