"""Focused offline tests for modelhub-cli's shared option resolution."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pytest


sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from modelhub_cli.options import (  # noqa: E402
    AGENT_REPUTATION_ADAPTER_ADDRESS,
    MODEL_REGISTRY_ADDRESS,
    SECURITY_STAKING_ADDRESS,
    SEPOLIA_CHAIN_ID,
    ChainSettings,
    ConfigurationError,
    TransactionMode,
    add_chain_options,
    add_mode,
    resolve,
)


def _args(**overrides: object) -> argparse.Namespace:
    values: dict[str, object] = {
        "model_registry": None,
        "agent_reputation_adapter": None,
        "security_staking": None,
        "rpc_url": None,
        "abi_dir": None,
        "sender": None,
        "mode": TransactionMode.PREVIEW,
        "force_v1_staking": False,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


def _synthetic_rpc_url() -> str:
    return "https://" + ".".join(("provider", "example", "invalid"))


def test_exact_sepolia_defaults_are_pinned_and_offline() -> None:
    settings = resolve(_args(), {})

    assert settings.chain_id == SEPOLIA_CHAIN_ID == 11_155_111
    assert settings.model_registry == MODEL_REGISTRY_ADDRESS
    assert settings.agent_reputation_adapter == AGENT_REPUTATION_ADAPTER_ADDRESS
    assert settings.security_staking == SECURITY_STAKING_ADDRESS
    assert settings.rpc_url is None
    assert settings.mode is TransactionMode.PREVIEW
    assert settings.force_v1_staking is False


def test_environment_injection_resolves_every_supported_scalar() -> None:
    env = {
        "MODELHUB_MODEL_REGISTRY": "0x0000000000000000000000000000000000000001",
        "MODELHUB_AGENT_REPUTATION_ADAPTER": "0x0000000000000000000000000000000000000002",
        "MODELHUB_SECURITY_STAKING": "0x0000000000000000000000000000000000000003",
        "MODELHUB_RPC_URL": _synthetic_rpc_url(),
        "MODELHUB_ABI_DIR": "generated/abis",
        "MODELHUB_SENDER": "0x0000000000000000000000000000000000000004",
    }

    settings = resolve(_args(), env)

    assert settings.model_registry.endswith("0001")
    assert settings.agent_reputation_adapter.endswith("0002")
    assert settings.security_staking.endswith("0003")
    assert settings.rpc_url == _synthetic_rpc_url()
    assert settings.abi_dir == Path("generated/abis")
    assert settings.sender and settings.sender.endswith("0004")


def test_cli_precedence_skips_conflicting_environment_values() -> None:
    cli_registry = "0x000000000000000000000000000000000000000a"
    args = _args(model_registry=cli_registry, rpc_url=_synthetic_rpc_url())
    env = {
        "MODELHUB_MODEL_REGISTRY": "not-an-address",
        "MODELHUB_MODEL_REGISTRY_ADDRESS": "also-not-an-address",
        "MODELHUB_RPC_URL": "not-a-url",
    }

    settings = resolve(args, env)

    assert settings.model_registry == cli_registry
    assert settings.rpc_url == _synthetic_rpc_url()


def test_address_environment_aliases_must_agree() -> None:
    with pytest.raises(ConfigurationError, match="conflicting address environment aliases"):
        resolve(
            _args(),
            {
                "MODELHUB_MODEL_REGISTRY": "0x0000000000000000000000000000000000000001",
                "MODELHUB_MODEL_REGISTRY_ADDRESS": "0x0000000000000000000000000000000000000002",
            },
        )


def test_chain_access_requires_rpc_only_when_requested() -> None:
    settings = resolve(_args(), {})

    with pytest.raises(ConfigurationError, match="--rpc-url"):
        settings.require_rpc_url()


@pytest.mark.parametrize(
    "field,value",
    [
        ("model_registry", "0x0000000000000000000000000000000000000000"),
        ("model_registry", "0x1234"),
        ("sender", "not-an-address"),
        ("rpc_url", "not a url"),
        ("abi_dir", ""),
    ],
)
def test_malformed_overrides_are_rejected(field: str, value: str) -> None:
    with pytest.raises(ConfigurationError):
        resolve(_args(**{field: value}), {})


def test_bad_mixed_case_checksum_is_rejected_but_eip55_is_accepted() -> None:
    known_checksum = "0x52908400098527886E0F7030069857D2E4169EE7"
    settings = resolve(_args(sender=known_checksum), {})
    assert settings.sender == known_checksum.lower()

    with pytest.raises(ConfigurationError, match="EIP-55"):
        resolve(_args(sender="0x52908400098527886E0F7030069857D2E4169Ee7"), {})


def test_contract_address_alias_collisions_are_rejected() -> None:
    same = "0x0000000000000000000000000000000000000001"
    with pytest.raises(ConfigurationError, match="must not alias"):
        resolve(_args(model_registry=same, security_staking=same), {})


def test_chain_id_cannot_be_overridden() -> None:
    with pytest.raises(ConfigurationError, match="only supports Sepolia"):
        resolve(_args(chain_id=1), {})
    assert resolve(_args(chain_id="11155111"), {}).chain_id == SEPOLIA_CHAIN_ID


def test_mode_options_are_exclusive_and_default_to_preview() -> None:
    parser = argparse.ArgumentParser()
    add_mode(parser)

    assert parser.parse_args([]).mode is TransactionMode.PREVIEW
    assert parser.parse_args(["--dry-run"]).mode is TransactionMode.DRY_RUN
    assert parser.parse_args(["--send"]).mode is TransactionMode.SEND
    with pytest.raises(SystemExit):
        parser.parse_args(["--dry-run", "--send"])


def test_write_and_staking_option_guards() -> None:
    read_parser = argparse.ArgumentParser()
    add_chain_options(read_parser)
    with pytest.raises(SystemExit):
        read_parser.parse_args(["--send"])
    with pytest.raises(SystemExit):
        read_parser.parse_args(["--send", "0x0000000000000000000000000000000000000001"])
    with pytest.raises(SystemExit):
        read_parser.parse_args(["--force-v1-staking"])

    staking_parser = argparse.ArgumentParser()
    add_chain_options(staking_parser, staking=True)
    staking_args = staking_parser.parse_args(["--force-v1-staking"])
    assert resolve(staking_args, {}).force_v1_staking is True
    assert resolve(staking_args, {}).mode is TransactionMode.PREVIEW

    write_parser = argparse.ArgumentParser()
    add_chain_options(write_parser, write=True)
    assert resolve(write_parser.parse_args(["--send"]), {}).mode is TransactionMode.SEND


def test_settings_exposes_chain_facing_address_aliases() -> None:
    settings = resolve(_args(), {})
    assert isinstance(settings, ChainSettings)
    assert settings.model_registry_address == settings.model_registry
    assert settings.agent_reputation_adapter_address == settings.agent_reputation_adapter
    assert settings.security_staking_address == settings.security_staking
