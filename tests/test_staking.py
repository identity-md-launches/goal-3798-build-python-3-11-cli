"""Offline coverage for the staking snapshot and v1 write gate."""

import argparse
import hashlib
import json
from typing import Any
from unittest.mock import Mock, call

import pytest
from eth_account import Account
from web3 import Web3

from modelhub_cli import chain, options, staking
from modelhub_cli.abi import load_abi


CONTRACT = "SecurityStaking"
DIGEST = "0x" + hashlib.sha256(b"staking example").hexdigest()


@pytest.fixture
def parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    staking.register(parser.add_subparsers(required=True))
    return parser


@pytest.fixture(params=["stake", "challenge"])
def write_case(request: pytest.FixtureRequest) -> tuple[list[str], str, dict[str, Any]]:
    if request.param == "stake":
        token = Account.create().address
        return (
            ["staking", "stake", "--commit-hash", DIGEST, "--token", token, "--amount", "4200000"],
            "stake",
            {"commitHash": bytes.fromhex(DIGEST[2:]), "token": token, "amount": 4200000},
        )
    return (
        ["staking", "challenge", "--position-id", "28", "--commitment", DIGEST],
        "commitChallenge",
        {"positionId": 28, "commitment": bytes.fromhex(DIGEST[2:])},
    )


def assert_warning(warning: str) -> None:
    assert warning.startswith("WARNING:")
    assert "held pending v2 fixes" in warning
    for finding in ("REL-01", "same-commit voting", "SS-02", "SS-06"):
        assert finding in warning


@pytest.mark.parametrize("token_count", [0, 2])
def test_status(
    parser: argparse.ArgumentParser,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    token_count: int,
) -> None:
    roles = {
        name: Account.create().address
        for name in ("owner", "treasury", "disputeResolver", "modelRegistry")
    }
    tokens = [
        {"token": Account.create().address, "decimals": decimals, "minStakeFor": 5 * 10**decimals}
        for decimals in (6, 18)[:token_count]
    ]
    responses: dict[tuple[object, ...], object] = {(name,): value for name, value in roles.items()}
    responses[("supportedStablecoinCount",)] = token_count
    expected_calls = [call.latest_block(), *(call.call(CONTRACT, name) for name in roles)]
    expected_calls.append(call.call(CONTRACT, "supportedStablecoinCount"))
    for index, entry in enumerate(tokens):
        token = entry["token"]
        for request, response in (
            (("supportedStablecoinAt", index), token),
            (("isSupportedStablecoin", token), True),
            (("stablecoinDecimals", token), entry["decimals"]),
            (("minStakeFor", token), entry["minStakeFor"]),
        ):
            responses[request] = response
            expected_calls.append(call.call(CONTRACT, *request))

    client = Mock(spec=chain.ChainClient)
    client.latest_block.return_value = (28, 900)
    client.call.side_effect = lambda contract, *args: responses[args]
    factory = Mock(return_value=client)
    monkeypatch.setattr(chain, "client_from_args", factory)

    args = parser.parse_args(["staking", "status"])
    result = args.handler(args)

    assert json.loads(json.dumps(result)) == {
        "warning": staking.WARNING,
        **roles,
        "supportedStablecoins": tokens,
    }
    captured = capsys.readouterr()
    assert captured.err == f"{staking.WARNING}\n"
    assert captured.out == ""
    assert_warning(result["warning"])
    factory.assert_called_once_with(args)
    assert client.mock_calls == expected_calls


@pytest.mark.parametrize("mode", [[], ["--dry-run"], ["--send"]])
def test_write_refuses_without_force(
    parser: argparse.ArgumentParser,
    monkeypatch: pytest.MonkeyPatch,
    write_case: tuple[list[str], str, dict[str, Any]],
    mode: list[str],
) -> None:
    command, _, _ = write_case
    args = parser.parse_args([*command, *mode])
    factory = Mock(side_effect=AssertionError("unexpected client construction"))
    monkeypatch.setattr(chain, "client_from_args", factory)

    with pytest.raises(chain.StakingFrozenError, match="--force-v1-staking") as caught:
        args.handler(args)
    assert_warning(str(caught.value))
    factory.assert_not_called()

    client = Mock(spec=chain.ChainClient)
    with pytest.raises(chain.StakingFrozenError, match="--force-v1-staking"):
        args.handler(args, client=client)
    assert client.mock_calls == []


def test_force_alone_previews_without_rpc_or_signing(
    parser: argparse.ArgumentParser,
    monkeypatch: pytest.MonkeyPatch,
    write_case: tuple[list[str], str, dict[str, Any]],
) -> None:
    command, function_name, expected_arguments = write_case
    args = parser.parse_args([*command, "--force-v1-staking"])
    settings = options.resolve(args, {})
    client = chain.ChainClient(settings, environ={})
    rpc = Mock(side_effect=AssertionError("unexpected RPC access"))
    account = Mock(side_effect=AssertionError("unexpected signing account access"))
    monkeypatch.setattr(client, "_node", rpc)
    monkeypatch.setattr(client, "account", account)
    factory = Mock(return_value=client)
    monkeypatch.setattr(chain, "client_from_args", factory)

    result = args.handler(args)

    assert result["mode"] == "preview"
    assert result["contract"] == CONTRACT
    assert result["function"] == function_name
    abi = Web3().eth.contract(abi=load_abi(CONTRACT))
    function, decoded = abi.decode_function_input(result["calldata"])
    assert function.fn_name == function_name
    assert decoded == expected_arguments
    factory.assert_called_once_with(args)
    rpc.assert_not_called()
    account.assert_not_called()
