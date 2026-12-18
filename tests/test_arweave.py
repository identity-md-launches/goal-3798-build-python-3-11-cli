import json
from base64 import urlsafe_b64decode, urlsafe_b64encode
from hashlib import sha256, sha384
from typing import Any
from unittest.mock import Mock

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from modelhub_cli import arweave as ar


def encode(data: bytes) -> str:
    return urlsafe_b64encode(data).decode().rstrip("=")


def decode(value: str) -> bytes:
    return urlsafe_b64decode(value + "===")


@pytest.fixture(scope="module")
def account() -> tuple[rsa.RSAPublicKey, dict[str, str]]:
    key = rsa.generate_private_key(65537, 4096)
    p = key.private_numbers()
    values = dict(n=p.public_numbers.n, e=p.public_numbers.e, p=p.p, q=p.q,
                  d=p.d, dp=p.dmp1, dq=p.dmq1, qi=p.iqmp)
    return key.public_key(), {"kty": "RSA", **{
        k: encode(v.to_bytes((v.bit_length() + 7) // 8, "big"))
        for k, v in values.items()}}


def digest(value: bytes) -> bytes:
    return sha384(value).digest()


def sequence(*items: bytes) -> bytes:
    result = digest(f"list{len(items)}".encode())
    for item in items:
        result = digest(result + item)
    return result


def blob(value: bytes) -> bytes:
    return digest(digest(f"blob{len(value)}".encode()) + digest(value))


def h(data: bytes) -> bytes:
    return sha256(data).digest()


def leaf(data: bytes, end: int) -> bytes:
    return h(h(h(data)) + h(end.to_bytes(32, "big")))


def test_upload(account: tuple[rsa.RSAPublicKey, dict[str, str]]) -> None:
    public, wallet = account
    files = {"manifest.json": b"{}", "README.md": b"hello"}
    session = Mock()
    anchor = encode(b"a" * 48)
    session.get.side_effect = lambda url, **kw: Mock(
        status_code=200, text=anchor if url.endswith("/tx_anchor") else "123")
    session.post.return_value.status_code = 200
    result = ar.upload_bundle(files, wallet=wallet, gateway="gateway/", session=session)
    assert session.post.call_count == 3
    assert session.get.call_count == 6
    bodies = []
    for call, mime in zip(session.post.call_args_list, [
        b"application/json", b"text/markdown", b"application/x.arweave-manifest+json"
    ]):
        assert call.args == ("gateway/tx",)
        tx = call.kwargs["json"]
        data = decode(tx["data"])
        bodies.append(data)
        assert tx["format"] == 2 and tx["owner"] == wallet["n"]
        assert tx["reward"] == "123" and tx["last_tx"] == anchor
        assert tx["data_size"] == str(len(data))
        assert tx["tags"] == [{"name": encode(b"Content-Type"), "value": encode(mime)}]
        root = leaf(data, len(data))
        assert decode(tx["data_root"]) == root
        session.get.assert_any_call(f"gateway/price/{len(data)}", timeout=30)
        message = sequence(blob(b"2"), blob(decode(tx["owner"])), blob(b""), blob(b"0"),
                           blob(b"123"), blob(decode(anchor)),
                           sequence(sequence(blob(b"Content-Type"), blob(mime))),
                           blob(tx["data_size"].encode()), blob(root))
        sig = decode(tx["signature"])
        assert encode(h(sig)) == tx["id"]
        public.verify(sig, message, padding.PSS(mgf=padding.MGF1(hashes.SHA256()),
                                               salt_length=32), hashes.SHA256())
    assert bodies[:2] == list(files.values())
    ids = [c.kwargs["json"]["id"] for c in session.post.call_args_list]
    assert result == {"id": ids[-1], "files": dict(zip(files, ids))}
    assert json.loads(bodies[-1]) == {
        "manifest": "arweave/paths", "version": "0.1.0", "index": {"path": "manifest.json"},
        "paths": {k: {"id": v} for k, v in result["files"].items()}}


@pytest.mark.parametrize("extra", [0, 1, 32768])
def test_chunks(extra: int) -> None:
    maximum = 262144
    data = b"x" * (maximum + extra)
    split = 131073 if extra == 1 else maximum
    assert ar._root(data) == h(h(leaf(data[:split], split)) +
                               h(leaf(data[split:], len(data))) + h(split.to_bytes(32, "big")))
    assert ar._root(b"") == b""


@pytest.mark.parametrize("method", ["get", "post"])
def test_failure(account: tuple[rsa.RSAPublicKey, dict[str, str]], method: str) -> None:
    session = Mock()
    session.get.return_value = Mock(status_code=200, text="1234")
    getattr(session, method).side_effect = OSError("offline")
    with pytest.raises(ar.ArweaveError, match="offline"):
        ar.upload_bundle({"manifest.json": b"{}"}, wallet=account[1],
                         gateway="gateway", session=session)


def test_preview(monkeypatch: pytest.MonkeyPatch) -> None:
    http = Mock()
    monkeypatch.setattr(ar, "requests", http)
    assert ar.bundle_preview({"custom": b""}, "custom")["transactions"] == 2
    with pytest.raises(ValueError):
        ar.bundle_preview({})
    assert not http.mock_calls
