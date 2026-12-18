"""Offline release and external artifact tests."""

import hashlib
import json
from pathlib import Path

import pytest

from modelhub_cli import abi

DIGESTS = {
    "ModelRegistry": "abd4a4bc3fec791c6230877c01e99605e0ae51de211f05724279f2ec05e97481",
    "AgentReputationAdapter": "a330c2e492b3289a882d3574c3e6111aad142b3e1bf75fefeccbe9fc8a81b162",
    "SecurityStaking": "d2f0c7273f4802dfd99d1c5e55d3007b2a1be886f2c1035aa06a1e705e669be8",
}


@pytest.mark.parametrize("name", DIGESTS)
def test_release(name: str) -> None:
    root = abi.resources.files("modelhub_cli").joinpath("abis").joinpath("26d45bc")
    raw = root.joinpath(name + ".json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == DIGESTS[name]
    entries = abi.load_abi(name)
    assert entries == json.loads(raw)
    entries.clear()
    assert abi.load_abi(name)


@pytest.mark.parametrize("name", DIGESTS)
@pytest.mark.parametrize("artifact", [True, False])
def test_override(tmp_path: Path, name: str, artifact: bool) -> None:
    entries = abi.load_abi(name)[::-1]
    obj = {
        "contractName": name,
        "revision": "26d45bc",
        "metadata": json.dumps({"commit": abi.REVISION, "settings": {
            "compilationTarget": {name + ".sol": name}
        }}),
        "abi": entries,
    }
    (tmp_path / f"{name}.json").write_text(json.dumps(obj if artifact else entries))
    assert abi.load_abi(name, str(tmp_path)) == entries


def test_absent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(FileNotFoundError, match=r"26d45bc.*ModelRegistry\.json"):
        abi.load_abi("ModelRegistry", tmp_path)
    monkeypatch.setattr(abi.resources, "files", lambda package: tmp_path)
    with pytest.raises(FileNotFoundError, match=r"26d45bc.*ModelRegistry\.json"):
        abi.load_abi("ModelRegistry")


@pytest.mark.parametrize("name", ["../ModelRegistry", "modelregistry", "Unknown"])
def test_name(name: str) -> None:
    with pytest.raises(ValueError, match="26d45bc"):
        abi.load_abi(name)


@pytest.mark.parametrize("raw", [
    b"\xff", b"{", b"[]", b"null", b"NaN", b"{}", b'{"abi":{}}', b"[1]", b"[{}]",
    b'{"abi":[],"abi":[]}', b'[{"type":"function","inputs":"bad"}]',
])
def test_malformed(tmp_path: Path, raw: bytes) -> None:
    (tmp_path / "SecurityStaking.json").write_bytes(raw)
    with pytest.raises(ValueError, match=r"26d45bc.*SecurityStaking\.json"):
        abi.load_abi("SecurityStaking", tmp_path)


@pytest.mark.parametrize("extra", [
    {"name": "SecurityStaking"}, {"contractName": "ModelRegistry"},
    {"revision": "26d45bc0"}, {"metadata": {"gitCommit": "bad"}},
    {"metadata": {"settings": {"compilationTarget": {"a.sol": "Other"}}}},
    {"metadata": {"settings": []}}, {"metadata": None}, {"commit": 123},
])
def test_metadata(tmp_path: Path, extra: dict) -> None:
    name = "AgentReputationAdapter"
    obj = dict(abi=abi.load_abi(name), **extra)
    (tmp_path / f"{name}.json").write_text(json.dumps(obj))
    with pytest.raises(ValueError, match=name):
        abi.load_abi(name, tmp_path)


def test_tuple_and_wrong_contract(tmp_path: Path) -> None:
    name = "AgentReputationAdapter"
    entries = abi.load_abi(name)
    submit = next(item for item in entries if item.get("name") == "submitBenchmark")
    submit["inputs"][0]["components"][5]["type"] = "uint128"
    for invalid in [entries, abi.load_abi("ModelRegistry")]:
        (tmp_path / f"{name}.json").write_text(json.dumps(invalid))
        with pytest.raises(ValueError, match="signatures"):
            abi.load_abi(name, tmp_path)
