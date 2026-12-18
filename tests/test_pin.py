from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from modelhub_cli import arweave, pin


class FakeResponse:
    def __init__(self, status_code: int, text: str) -> None:
        self.status_code = status_code
        self.text = text


class FakeSession:
    def __init__(self, response: FakeResponse | Exception) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append({"url": url, **kwargs})
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    pin.register(parser.add_subparsers(dest="command"))
    return parser.parse_args(argv)


@pytest.fixture()
def bundle(tmp_path: Path) -> tuple[Path, Path]:
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"schema": "modelhub.manifest/1", "repo": {"slug": "abc"}}))
    readme = tmp_path / "README.md"
    readme.write_text("# model\n")
    return manifest, readme


def ipfs_ok() -> FakeResponse:
    lines = [
        {"Name": "manifest.json", "Hash": "bafkmanifest", "Size": "10"},
        {"Name": "README.md", "Hash": "bafkreadme", "Size": "8"},
        {"Name": "", "Hash": "bafydirectory", "Size": "100"},
    ]
    return FakeResponse(200, "\n".join(json.dumps(x) for x in lines))


def test_cid_v1_raw_matches_spec() -> None:
    cid = pin.cid_v1_raw(b"")
    assert cid == "bafkreihdwdcefgh4dqkjv67uzcmw7ojee6xedzdetojuzjevtenxquvyku"
    data = b"hello"
    body = cid[1:].upper()
    raw = base64.b32decode(body + "=" * (-len(body) % 8))
    assert raw[:4] == bytes([1, 0x55, 0x12, 0x20])
    assert pin.cid_v1_raw(data).startswith("bafkrei")


def test_dry_run_preview(bundle: tuple[Path, Path]) -> None:
    manifest, readme = bundle
    args = parse(["pin", str(manifest), "--provider", "dry-run"])
    result = args.handler(args)
    assert result["preview"] is True and result["ok"] is True
    assert result["manifestCID"] == pin.cid_v1_raw(manifest.read_bytes())
    assert [f["name"] for f in result["files"]] == ["manifest.json", "README.md"]


def test_ipfs_preview_without_send(bundle: tuple[Path, Path]) -> None:
    manifest, readme = bundle
    session = FakeSession(ipfs_ok())
    args = parse(["pin", str(manifest), "--provider", "ipfs", "--ipfs-api", "https://ipfs.example"])
    result = pin.run(args, environ={}, session=session)
    assert session.calls == []
    assert result["uploaded"] is False and result["manifestCID"] is None
    assert result["wouldUpload"]["endpoint"] == "https://ipfs.example/api/v0/add"


def test_ipfs_send(bundle: tuple[Path, Path]) -> None:
    manifest, readme = bundle
    session = FakeSession(ipfs_ok())
    args = parse(["pin", str(manifest), "--provider", "ipfs", "--send"])
    env = {"MODELHUB_IPFS_API": "https://ipfs.example/", "MODELHUB_IPFS_TOKEN": "tkn"}
    result = pin.run(args, environ=env, session=session)
    assert result["manifestCID"] == "bafydirectory" and result["preview"] is False
    call = session.calls[0]
    assert call["headers"] == {"Authorization": "Bearer tkn"}
    assert call["params"]["wrap-with-directory"] == "true" and call["params"]["cid-version"] == "1"
    assert [f[1][0] for f in call["files"]] == ["manifest.json", "README.md"]
    assert result["receipt"]["files"]["README.md"]["Hash"] == "bafkreadme"


@pytest.mark.parametrize(
    "response",
    [FakeResponse(500, "boom"), FakeResponse(200, "not json"), FakeResponse(200, json.dumps({"Name": "manifest.json", "Hash": "x"})), ConnectionError("down")],
)
def test_ipfs_errors(bundle: tuple[Path, Path], response: Any) -> None:
    manifest, _ = bundle
    args = parse(["pin", str(manifest), "--provider", "ipfs", "--send", "--ipfs-api", "https://ipfs.example"])
    with pytest.raises(pin.PinError):
        pin.run(args, environ={}, session=FakeSession(response))


def test_ipfs_requires_api(bundle: tuple[Path, Path]) -> None:
    args = parse(["pin", str(bundle[0]), "--provider", "ipfs", "--send"])
    with pytest.raises(ValueError):
        pin.run(args, environ={})


def test_ipfs_rejects_long_cid(bundle: tuple[Path, Path]) -> None:
    lines = [{"Name": "manifest.json", "Hash": "a"}, {"Name": "README.md", "Hash": "r"}, {"Name": "", "Hash": "b" * 129}]
    session = FakeSession(FakeResponse(200, "\n".join(json.dumps(x) for x in lines)))
    args = parse(["pin", str(bundle[0]), "--provider", "ipfs", "--send", "--ipfs-api", "https://i.example"])
    with pytest.raises(pin.PinError, match="1-128"):
        pin.run(args, environ={}, session=session)


def test_check_cid_bounds() -> None:
    assert pin.check_cid("x" * 128)
    for bad in ("", "é" * 65, None):
        with pytest.raises(pin.PinError):
            pin.check_cid(bad)


def test_schema_checked(tmp_path: Path) -> None:
    bad = tmp_path / "m.json"
    bad.write_text(json.dumps({"schema": "other/1"}))
    with pytest.raises(ValueError, match="schema"):
        pin.run(parse(["pin", str(bad), "--provider", "dry-run"]), environ={})
    bad.write_text("{nope")
    with pytest.raises(ValueError):
        pin.run(parse(["pin", str(bad), "--provider", "dry-run"]), environ={})


def test_missing_files(tmp_path: Path, bundle: tuple[Path, Path]) -> None:
    with pytest.raises(OSError):
        pin.run(parse(["pin", str(tmp_path / "none.json"), "--provider", "dry-run"]), environ={})
    with pytest.raises(OSError):
        pin.run(parse(["pin", str(bundle[0]), "--provider", "dry-run", "--readme", str(tmp_path / "x.md")]), environ={})


def test_arweave_preview_no_wallet(bundle: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: Any, **k: Any) -> Any:
        raise AssertionError("must not upload")

    monkeypatch.setattr(arweave, "upload_bundle", boom)
    monkeypatch.setattr(arweave, "bundle_preview", lambda files, index="manifest.json": {"index": index, "n": len(files)})
    result = pin.run(parse(["pin", str(bundle[0]), "--provider", "arweave"]), environ={})
    assert result["uploaded"] is False
    assert result["wouldUpload"]["bundle"] == {"index": "manifest.json", "n": 2}


def test_arweave_send(bundle: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    wallet = tmp_path / "w.json"
    wallet.write_text(json.dumps({"kty": "RSA", "n": "AQAB", "e": "AQAB"}))
    seen: dict[str, Any] = {}

    def fake_upload(files: Any, *, wallet: Any, gateway: str, index: str = "manifest.json", session: Any = None) -> dict[str, Any]:
        seen.update(files=dict(files), wallet=wallet, gateway=gateway, index=index)
        return {"id": "pathtx", "files": {"manifest.json": "t1", "README.md": "t2"}}

    monkeypatch.setattr(arweave, "upload_bundle", fake_upload)
    args = parse(["pin", str(bundle[0]), "--provider", "arweave", "--send"])
    env = {"MODELHUB_ARWEAVE_WALLET": str(wallet), "MODELHUB_ARWEAVE_GATEWAY": "https://gw.example"}
    result = pin.run(args, environ=env)
    assert result["manifestCID"] == "pathtx" and result["receipt"]["files"]["README.md"] == "t2"
    assert seen["gateway"] == "https://gw.example" and seen["index"] == "manifest.json"
    assert set(seen["files"]) == {"manifest.json", "README.md"}
    assert "n" not in json.dumps(result.get("receipt", {})) or "AQAB" not in json.dumps(result)


def test_arweave_send_errors(bundle: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    args = parse(["pin", str(bundle[0]), "--provider", "arweave", "--send"])
    with pytest.raises(ValueError, match="wallet"):
        pin.run(args, environ={})
    wallet = tmp_path / "w.json"
    wallet.write_text(json.dumps({"kty": "EC"}))
    with pytest.raises(ValueError):
        pin.run(args, environ={"MODELHUB_ARWEAVE_WALLET": str(wallet)})
    wallet.write_text(json.dumps({"kty": "RSA", "n": "AQAB"}))

    def failing(*a: Any, **k: Any) -> Any:
        raise arweave.ArweaveError("gateway down")

    monkeypatch.setattr(arweave, "upload_bundle", failing)
    with pytest.raises(RuntimeError, match="gateway down"):
        pin.run(args, environ={"MODELHUB_ARWEAVE_WALLET": str(wallet)})


def test_send_and_dry_run_exclusive(bundle: tuple[Path, Path]) -> None:
    with pytest.raises(SystemExit):
        parse(["pin", str(bundle[0]), "--provider", "ipfs", "--send", "--dry-run"])
    with pytest.raises(SystemExit):
        parse(["pin", str(bundle[0]), "--provider", "s3"])


def test_sibling_readme(bundle: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    manifest, readme = bundle
    elsewhere = manifest.parent / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    (elsewhere / "README.md").write_text("wrong cwd")
    (manifest.parent / "weights.bin").write_bytes(b"weights")
    result = pin.run(parse(["pin", str(manifest), "--provider", "dry-run"]), environ={})
    assert [f["name"] for f in result["files"]] == ["manifest.json", "README.md"]
    assert result["files"][1]["sha256"] == hashlib.sha256(readme.read_bytes()).hexdigest()
    assert result["readme"] == "included"
    nested = manifest.parent / "nested"
    nested.mkdir()
    moved = nested / "manifest.json"
    moved.write_bytes(manifest.read_bytes())
    result = pin.run(parse(["pin", str(moved), "--provider", "dry-run"]), environ={})
    assert [f["name"] for f in result["files"]] == ["manifest.json"]
    assert "omitted" in result["readme"]


def test_readme_override(bundle: tuple[Path, Path]) -> None:
    manifest, sibling = bundle
    explicit = manifest.parent / "custom.md"
    explicit.write_text("override")
    sibling.unlink()
    sibling.symlink_to("missing")
    assert pin.load_bundle(manifest, explicit)["README.md"] == b"override"
    with pytest.raises(FileNotFoundError):
        pin.load_bundle(manifest, manifest.parent / "absent.md")


@pytest.mark.parametrize("kind", ["symlink", "dangling", "directory"])
@pytest.mark.parametrize("provider", ["ipfs", "arweave"])
def test_readme_symlink(bundle: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, kind: str, provider: str) -> None:
    manifest, readme = bundle
    readme.unlink()
    if kind == "directory":
        readme.mkdir()
    else:
        readme.symlink_to(manifest if kind == "symlink" else "absent")
    def forbidden(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("unsafe README reached provider")
    monkeypatch.setattr(arweave, "upload_bundle", forbidden)
    session = FakeSession(ipfs_ok())
    args = parse(["pin", str(manifest), "--provider", provider, "--send", "--ipfs-api", "https://ipfs.example"])
    with pytest.raises(ValueError, match="regular file"):
        pin.run(args, environ={}, session=session)
    assert session.calls == []
    with pytest.raises(ValueError, match="regular file"):
        pin.load_bundle(manifest, readme)


@pytest.mark.parametrize("provider", ["ipfs", "arweave"])
def test_incomplete_receipt(bundle: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, provider: str) -> None:
    monkeypatch.setattr(pin, "load_wallet", lambda path: {})
    monkeypatch.setattr(arweave, "upload_bundle", lambda *a, **k: {"id": "paths", "files": {"manifest.json": "tx"}})
    response = FakeResponse(200, '\n'.join(json.dumps(e) for e in [
        {"Name": "manifest.json", "Hash": "manifest"},
        {"Name": "", "Hash": "directory"},
    ]))
    args = parse(["pin", str(bundle[0]), "--provider", provider, "--send", "--ipfs-api", "https://ipfs.example", "--arweave-wallet", "mock"])
    with pytest.raises(pin.PinError, match="missing"):
        pin.run(args, environ={}, session=FakeSession(response))
