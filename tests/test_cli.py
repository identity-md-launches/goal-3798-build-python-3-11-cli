"""Offline dispatcher tests: no sibling commands, accounts, or network needed."""

from __future__ import annotations

import argparse
from collections.abc import Callable
import json
import runpy
import secrets
import sys
from types import SimpleNamespace
from typing import Any

import pytest

from modelhub_cli import __version__, cli


Handler = Callable[[argparse.Namespace], dict[str, Any]]


def stand_in(handler: Handler, name: str = "demo") -> SimpleNamespace:
    def register(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
        group = subparsers.add_parser(name)
        leaves = group.add_subparsers(dest="action", required=True)
        leaf = leaves.add_parser("run")
        leaf.add_argument("--value", default="example")
        leaf.add_argument("--send", action="store_true")
        leaf.set_defaults(handler=handler)

    return SimpleNamespace(register=register)


@pytest.fixture
def install(monkeypatch: pytest.MonkeyPatch) -> Callable[[Handler], argparse.ArgumentParser]:
    real_build = cli.build_parser

    def configure(handler: Handler) -> argparse.ArgumentParser:
        parser = real_build([stand_in(handler)])
        monkeypatch.setattr(cli, "build_parser", lambda: parser)
        return parser

    return configure


def test_stand_ins_skip_imports(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(name: str) -> Any:
        pytest.fail(f"unexpected module import: {name}")

    monkeypatch.setattr(cli, "import_module", forbidden)
    handler: Handler = lambda args: {"value": args.value}
    parser = cli.build_parser(iter([stand_in(handler)]))
    args = parser.parse_args(["demo", "run", "--value", "selected"])
    assert args.handler is handler
    assert args.handler(args) == {"value": "selected"}
    assert parser.prog == "modelhub"
    assert parser.allow_abbrev is False
    cli.build_parser([])


def test_default_registration_order(monkeypatch: pytest.MonkeyPatch) -> None:
    names = ("manifest", "pin", "repo", "commit", "reputation", "staking")
    assert cli.COMMAND_MODULES == names
    imported: list[str] = []

    def fake_import(name: str) -> SimpleNamespace:
        imported.append(name)
        return stand_in(lambda args: {"command": args.command}, name.rsplit(".", 1)[1])

    monkeypatch.setattr(cli, "import_module", fake_import)
    parser = cli.build_parser()
    assert imported == [f"modelhub_cli.{name}" for name in names]
    for name in names:
        args = parser.parse_args([name, "run"])
        assert args.handler(args) == {"command": name}


@pytest.mark.parametrize("result,code", [
    ({"ok": True, "nested": {"items": [1, "model", None]}}, 0),
    ({"ok": False, "missing": ["shard.bin"]}, 1),
    ({"repoId": "public identifier"}, 0),
    ({"ok": None}, 0),
    ({"ok": 0}, 0),
    ({}, 0),
])
def test_dispatch_json_and_status(
    install: Callable[[Handler], argparse.ArgumentParser],
    capsys: pytest.CaptureFixture[str], result: dict[str, Any], code: int,
) -> None:
    seen: list[argparse.Namespace] = []

    def handler(args: argparse.Namespace) -> dict[str, Any]:
        seen.append(args)
        return result

    install(handler)
    assert cli.main(["demo", "run", "--value", "chosen"]) == code
    assert len(seen) == 1
    assert seen[0].value == "chosen"
    output = capsys.readouterr()
    assert output.out == json.dumps(result, indent=2) + "\n"
    assert json.loads(output.out) == result
    assert output.err == ""


@pytest.mark.parametrize("error_type", [ValueError, OSError, RuntimeError, FileNotFoundError])
def test_expected_errors(
    install: Callable[[Handler], argparse.ArgumentParser],
    capsys: pytest.CaptureFixture[str], error_type: type[Exception],
) -> None:
    def handler(args: argparse.Namespace) -> dict[str, Any]:
        raise error_type("clear diagnostic")

    install(handler)
    assert cli.main(["demo", "run"]) == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == "error: clear diagnostic\n"
    assert "Traceback" not in output.err


def test_registration_error(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def broken() -> argparse.ArgumentParser:
        raise RuntimeError("could not register command")

    monkeypatch.setattr(cli, "build_parser", broken)
    assert cli.main([]) == 1
    assert capsys.readouterr().err == "error: could not register command\n"


def test_error_redacts_credentials(
    install: Callable[[Handler], argparse.ArgumentParser], monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    key, token = "0x" + secrets.token_hex(32), secrets.token_urlsafe(24)
    other_key = secrets.token_hex(32)
    monkeypatch.setenv("MODELHUB_PRIVATE_KEY", key)
    monkeypatch.setenv("MODELHUB_IPFS_TOKEN", token)

    def handler(args: argparse.Namespace) -> dict[str, Any]:
        raise RuntimeError(f"failed {key} {token}\n{other_key}")

    install(handler)
    assert cli.main(["demo", "run"]) == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == "error: failed [redacted] [redacted] [redacted]\n"
    assert all(value not in output.err for value in (key, token, other_key))


@pytest.mark.parametrize("argv", [[], ["demo"], ["unknown"], ["demo", "run", "--val", "x"],
                                       ["demo", "run", "--sen"], ["--ver"]])
def test_usage_errors(
    install: Callable[[Handler], argparse.ArgumentParser], capsys: pytest.CaptureFixture[str],
    argv: list[str],
) -> None:
    def handler(args: argparse.Namespace) -> dict[str, Any]:
        pytest.fail("a usage error must not dispatch")

    install(handler)
    with pytest.raises(SystemExit) as caught:
        cli.main(argv)
    assert caught.value.code == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert "error:" in output.err
    assert "Traceback" not in output.err


def test_usage_error_redacts_key(
    install: Callable[[Handler], argparse.ArgumentParser], capsys: pytest.CaptureFixture[str],
) -> None:
    key = secrets.token_hex(32)
    install(lambda args: {})
    with pytest.raises(SystemExit):
        cli.main(["demo", "run", "--private-key", key])
    assert key not in capsys.readouterr().err


@pytest.mark.parametrize("flag", ["--help", "--version"])
def test_help_and_version(
    install: Callable[[Handler], argparse.ArgumentParser], capsys: pytest.CaptureFixture[str], flag: str,
) -> None:
    install(lambda args: {})
    with pytest.raises(SystemExit) as caught:
        cli.main([flag])
    assert caught.value.code == 0
    output = capsys.readouterr()
    assert output.err == ""
    assert "modelhub" in output.out
    if flag == "--version":
        assert output.out == f"modelhub {__version__}\n"


def test_main_reads_sys_argv(
    install: Callable[[Handler], argparse.ArgumentParser], monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    install(lambda args: {"value": args.value})
    monkeypatch.setattr(sys, "argv", ["modelhub", "demo", "run", "--value", "argv"])
    assert cli.main() == 0
    assert json.loads(capsys.readouterr().out) == {"value": "argv"}


@pytest.mark.parametrize("code", [0, 1])
def test_module_entry_point(monkeypatch: pytest.MonkeyPatch, code: int) -> None:
    calls: list[None] = []

    def main(argv: list[str] | None = None) -> int:
        assert argv is None
        calls.append(None)
        return code

    monkeypatch.setattr(cli, "main", main)
    with pytest.raises(SystemExit) as caught:
        runpy.run_module("modelhub_cli", run_name="__main__")
    assert caught.value.code == code
    assert calls == [None]
