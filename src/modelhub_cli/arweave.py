"""Arweave format 2 uploads for model metadata."""
import base64
import json
import mimetypes
from hashlib import sha256, sha384
from typing import Any, Mapping

import requests
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa


class ArweaveError(RuntimeError):
    """Wallet or gateway failure."""


def _encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _decode(value: str) -> bytes:
    return base64.b64decode(value + "=" * (-len(value) % 4), b"-_", validate=True)


def _deep(value: bytes | list[Any]) -> bytes:
    def digest(data: bytes) -> bytes:
        return sha384(data).digest()

    size = str(len(value)).encode()
    if isinstance(value, bytes):
        return digest(digest(b"blob" + size) + digest(value))
    result = digest(b"list" + size)
    for item in value:
        result = digest(result + _deep(item))
    return result


def _root(data: bytes) -> bytes:
    def node(*parts: bytes) -> bytes:
        return sha256(b"".join(sha256(p).digest() for p in parts)).digest()

    if not data:
        return b""
    level = []
    start = 0
    maximum = 256 * 1024
    while True:
        remaining = len(data) - start
        size = min(remaining, maximum)
        # Balance a short tail. Exact multiples retain an empty terminal leaf.
        if maximum < remaining < maximum + 32 * 1024:
            size = (remaining + 1) // 2
        end = start + size
        digest = sha256(data[start:end]).digest()
        level.append((node(digest, end.to_bytes(32, "big")), end))
        if remaining < maximum:
            break
        start = end
    while len(level) > 1:
        parents = []
        for i in range(0, len(level) - 1, 2):
            left, split = level[i]
            right, end = level[i + 1]
            parents.append((node(left, right, split.to_bytes(32, "big")), end))
        level = parents + level[len(parents) * 2:]
    return level[0][0]


def bundle_preview(files: Mapping[str, bytes], index: str = "manifest.json") -> dict[str, Any]:
    """Describe payload sizes without accessing a wallet or gateway."""
    if index not in files:
        raise ValueError(f"Missing index file {index!r}")
    for name, data in files.items():
        if not isinstance(name, str) or not name or not isinstance(data, bytes):
            raise ValueError("Expected nonempty file names and byte payloads")
    return {"index": index, "files": {k: len(v) for k, v in files.items()},
            "transactions": len(files) + 1}


def upload_bundle(files: Mapping[str, bytes], *, wallet: Mapping[str, Any],
                  gateway: str, index: str = "manifest.json",
                  session: Any = None) -> dict[str, Any]:
    """Post files first, then publish the path manifest pointing to them."""
    bundle_preview(files, index)
    try:
        if wallet.get("kty", "RSA") != "RSA":
            raise ValueError
        def number(field: str) -> int:
            return int.from_bytes(_decode(wallet[field]), "big")

        public = rsa.RSAPublicNumbers(number("e"), number("n"))
        key = rsa.RSAPrivateNumbers(
            number("p"), number("q"), number("d"), number("dp"),
            number("dq"), number("qi"), public
        ).private_key()
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ArweaveError("Invalid RSA private JWK") from exc

    http = requests if session is None else session
    base = gateway.rstrip("/")

    def request(path: str, tx: dict[str, Any] | None = None) -> str:
        try:
            if tx is None:
                response = http.get(base + path, timeout=30)
            else:
                response = http.post(base + path, json=tx, timeout=60)
            response.raise_for_status()
            if not 200 <= response.status_code < 300:
                raise ArweaveError(f"{path} returned HTTP {response.status_code}")
            return response.text.strip() if tx is None else ""
        except (OSError, RuntimeError, ValueError) as exc:
            raise ArweaveError(f"Arweave gateway {path} failed: {exc}") from exc

    def send(data: bytes, mime: str) -> str:
        size = str(len(data))
        reward = request("/price/" + size)
        anchor = request("/tx_anchor")
        if not reward.isascii() or not reward.isdecimal() or not anchor:
            raise ArweaveError("Invalid gateway price or anchor")
        try:
            last = _decode(anchor)
        except ValueError as exc:
            raise ArweaveError("Invalid gateway anchor") from exc
        root = _root(data)
        tags = [[b"Content-Type", mime.encode()]]
        message = _deep([b"2", _decode(wallet["n"]), b"", b"0", reward.encode(),
                         last, tags, size.encode(), root])
        signature = key.sign(message, padding.PSS(mgf=padding.MGF1(hashes.SHA256()),
                                                  salt_length=32), hashes.SHA256())
        identifier = _encode(sha256(signature).digest())
        request("/tx", {
            "format": 2, "id": identifier, "signature": _encode(signature),
            "owner": wallet["n"], "target": "", "quantity": "0", "reward": reward,
            "last_tx": anchor, "data": _encode(data), "data_size": size,
            "data_root": _encode(root),
            "tags": [{"name": _encode(k), "value": _encode(v)} for k, v in tags],
        })
        return identifier

    ids = {name: send(data, mimetypes.guess_type(name)[0] or "application/octet-stream")
           for name, data in files.items()}
    manifest = {"manifest": "arweave/paths", "version": "0.1.0",
                "index": {"path": index},
                "paths": {name: {"id": identifier} for name, identifier in ids.items()}}
    payload = json.dumps(manifest, separators=(",", ":")).encode()
    return {"id": send(payload, "application/x.arweave-manifest+json"), "files": ids}
