"""Read SecurityStaking status and gate access to frozen v1 writes."""

from __future__ import annotations

import argparse
import sys
from typing import TYPE_CHECKING, Any, Final

from . import options

if TYPE_CHECKING:
    from .chain import ChainClient


WARNING: Final = (
    "WARNING: Staking is held pending v2 fixes for REL-01, same-commit voting, "
    "SS-02, and SS-06."
)
_CONTRACT: Final = "SecurityStaking"
_MAX_SUPPORTED_STABLECOINS: Final = 32  # docs/contracts.md


def register(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register the staking command group."""
    staking = subparsers.add_parser("staking", help="inspect frozen SecurityStaking v1")
    commands = staking.add_subparsers(dest="staking_command", required=True)

    status_parser = commands.add_parser("status", help="read staking roles and supported tokens")
    options.add_chain_options(status_parser)
    status_parser.set_defaults(handler=status)

    stake_parser = commands.add_parser("stake", help="stake a supported stablecoin on a commit")
    options.add_chain_options(stake_parser, write=True, staking=True)
    stake_parser.add_argument("--commit-hash", required=True, help="commit hash (hex bytes32)")
    stake_parser.add_argument("--token", required=True, help="supported stablecoin address")
    stake_parser.add_argument("--amount", required=True, type=int, help="amount in raw token units")
    stake_parser.set_defaults(handler=stake)

    challenge_parser = commands.add_parser("challenge", help="submit a challenge commitment")
    options.add_chain_options(challenge_parser, write=True, staking=True)
    challenge_parser.add_argument("--position-id", required=True, type=int)
    challenge_parser.add_argument(
        "--commitment", required=True, help="challenge commitment (hex bytes32)"
    )
    challenge_parser.set_defaults(handler=challenge)


def status(args: argparse.Namespace, *, client: ChainClient | None = None) -> dict[str, Any]:
    """Read roles and stablecoin parameters at a single block."""
    print(WARNING, file=sys.stderr)
    if client is None:
        from . import chain

        client = chain.client_from_args(args)

    client.latest_block()
    result = {
        "warning": WARNING,
        "owner": client.call(_CONTRACT, "owner"),
        "treasury": client.call(_CONTRACT, "treasury"),
        "disputeResolver": client.call(_CONTRACT, "disputeResolver"),
        "modelRegistry": client.call(_CONTRACT, "modelRegistry"),
    }
    count = client.call(_CONTRACT, "supportedStablecoinCount")
    if not 0 <= count <= _MAX_SUPPORTED_STABLECOINS:
        raise RuntimeError(f"Unexpected SecurityStaking supported stablecoin count: {count}")

    tokens = []
    for index in range(count):
        token = client.call(_CONTRACT, "supportedStablecoinAt", index)
        if not client.call(_CONTRACT, "isSupportedStablecoin", token):
            raise RuntimeError(f"SecurityStaking lists {token} as an unsupported stablecoin")
        tokens.append({
            "token": token,
            "decimals": client.call(_CONTRACT, "stablecoinDecimals", token),
            "minStakeFor": client.call(_CONTRACT, "minStakeFor", token),
        })
    result["supportedStablecoins"] = tokens
    return result


def _write_client(args: argparse.Namespace, client: ChainClient | None) -> ChainClient:
    from . import chain

    if getattr(args, "force_v1_staking", False) is not True:
        raise chain.StakingFrozenError(f"{WARNING} Pass --force-v1-staking to proceed.")
    return chain.client_from_args(args) if client is None else client


def stake(args: argparse.Namespace, *, client: ChainClient | None = None) -> dict[str, Any]:
    """Prepare or execute the stake call using the selected write mode."""
    client = _write_client(args, client)
    return client.write(_CONTRACT, "stake", args.commit_hash, args.token, args.amount)


def challenge(args: argparse.Namespace, *, client: ChainClient | None = None) -> dict[str, Any]:
    """Prepare or execute commitChallenge using the selected write mode."""
    client = _write_client(args, client)
    return client.write(_CONTRACT, "commitChallenge", args.position_id, args.commitment)
