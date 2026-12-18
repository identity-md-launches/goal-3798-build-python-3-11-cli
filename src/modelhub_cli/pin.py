"""``pin`` command: bundle a manifest (and optional README) and return a manifestCID.

Providers:

* ``dry-run``: offline CIDv1 (raw codec, sha2-256, base32) of the manifest bytes,
  marked ``"preview": true`` so it is never mistaken for a provider receipt.
* ``ipfs``: posts both files to an IPFS HTTP API ``add`` endpoint wrapped in a
  directory (CIDv1) and returns the directory CID.  Uploads only with ``--send``.
* ``arweave``: loads a JWK wallet and calls :func:`modelhub_cli.arweave.upload_bundle`.
  Uploads only with ``--send``.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any, Final, Mapping

from .options import TransactionMode, add_mode

SCHEMA: Final = "modelhub.manifest/1"
PROVIDERS: Final = ("ipfs", "arweave", "dry-run")
ENV_IPFS_API: Final = "MODELHUB_IPFS_API"
ENV_IPFS_TOKEN: Final = "MODELHUB_IPFS_TOKEN"
ENV_ARWEAVE_WALLET: Final = "MODELHUB_ARWEAVE_WALLET"
ENV_ARWEAVE_GATEWAY: Final = "MODELHUB_ARWEAVE_GATEWAY"
DEFAULT_ARWEAVE_GATEWAY: Final = "https://arweave.net"
MAX_CID_BYTES: Final = 128
MANIFEST_NAME: Final = "manifest.json"
README_NAME: Final = "README.md"
_TIMEOUT: Final = 120


class PinError(RuntimeError):
    """A provider failed or returned an unusable receipt."""


def cid_v1_raw(data: bytes) -> str:
    """Return the CIDv1 (raw codec 0x55, sha2-256, multibase base32 lower) of ``data``."""

    digest = hashlib.sha256(data).digest()
    binary = bytes([0x01, 0x55, 0x12, 0x20]) + digest
    return "b" + base64.b32encode(binary).decode("ascii").lower().rstrip("=")


def check_cid(cid: object) -> str:
    """Require a manifestCID of 1-128 UTF-8 bytes (the ModelRegistry bound)."""

    if not isinstance(cid, str):
        raise PinError("provider returned no manifestCID")
    size = len(cid.encode("utf-8"))
    if not 1 <= size <= MAX_CID_BYTES:
        raise PinError(f"manifestCID must be 1-{MAX_CID_BYTES} UTF-8 bytes, got {size}")
    return cid


def select_readme(manifest_path: str | Path, readme_path: str | Path | None) -> Path | None:
    """Select only the explicit README or the manifest's immediate sibling."""
    candidate = Path(readme_path) if readme_path is not None else Path(manifest_path).parent / README_NAME
    try:
        mode = candidate.lstat().st_mode
    except FileNotFoundError:
        if readme_path is not None:
            raise
        return None
    if not stat.S_ISREG(mode):
        raise ValueError(f"README must be a regular file, not a symlink: {candidate}")
    return candidate


def load_bundle(manifest_path: str | Path, readme_path: str | Path | None = None) -> dict[str, bytes]:
    """Read and check the manifest (schema field) and optional README; return name->bytes."""

    data = Path(manifest_path).read_bytes()
    try:
        manifest = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"manifest {manifest_path} is not valid UTF-8 JSON: {exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("schema") != SCHEMA:
        raise ValueError(f"manifest schema must be {SCHEMA!r}")
    files: dict[str, bytes] = {MANIFEST_NAME: data}
    selected = select_readme(manifest_path, readme_path)
    if selected is not None:
        files[README_NAME] = selected.read_bytes()
    return files


def _summary(files: Mapping[str, bytes]) -> list[dict[str, Any]]:
    return [
        {"name": name, "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}
        for name, body in files.items()
    ]


def _default_session() -> Any:
    import requests  # imported lazily so offline paths never need it

    return requests.Session()


def pin_dry_run(files: Mapping[str, bytes]) -> dict[str, Any]:
    """Offline preview: CIDv1 of the manifest bytes only."""

    cid = check_cid(cid_v1_raw(files[MANIFEST_NAME]))
    return {
        "ok": True,
        "provider": "dry-run",
        "preview": True,
        "manifestCID": cid,
        "cidKind": "CIDv1 raw sha2-256 base32 of manifest bytes",
        "files": _summary(files),
    }


def pin_ipfs(
    files: Mapping[str, bytes],
    *,
    api: str,
    token: str | None = None,
    send: bool = False,
    session: Any = None,
) -> dict[str, Any]:
    """Add files to an IPFS HTTP API wrapped in a directory; return the directory CID."""

    if not api or not api.startswith(("http://", "https://")):
        raise ValueError(f"IPFS API must be an http(s) URL; pass --ipfs-api or set {ENV_IPFS_API}")
    url = api.rstrip("/")
    if not url.endswith("/api/v0/add"):
        url += "/api/v0/add"
    if not send:
        return {
            "ok": True,
            "provider": "ipfs",
            "preview": True,
            "uploaded": False,
            "wouldUpload": {"endpoint": url, "files": _summary(files)},
            "manifestCID": None,
            "receipt": None,
            "message": "pass --send to upload",
        }
    sess = session if session is not None else _default_session()
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    params = {"wrap-with-directory": "true", "cid-version": "1", "pin": "true"}
    multipart = [
        ("file", (name, body, "application/octet-stream")) for name, body in files.items()
    ]
    try:
        response = sess.post(url, params=params, files=multipart, headers=headers, timeout=_TIMEOUT)
    except OSError as exc:
        raise PinError(f"IPFS add request failed: {exc}") from exc
    status = getattr(response, "status_code", 0)
    if not 200 <= int(status) < 300:
        raise PinError(f"IPFS add returned HTTP {status}: {str(getattr(response, 'text', ''))[:200]}")
    entries: list[dict[str, Any]] = []
    for line in str(response.text).splitlines():
        if line.strip():
            try:
                entry = json.loads(line)
            except json.JSONDecodeError as exc:
                raise PinError(f"IPFS add returned invalid JSON: {line[:200]}") from exc
            if isinstance(entry, dict):
                entries.append(entry)
    by_name = {e.get("Name"): e for e in entries}
    directory = by_name.get("")
    if directory is None:
        raise PinError("IPFS add response has no wrapping directory entry")
    missing = [name for name in files if name not in by_name]
    if missing:
        raise PinError(f"IPFS add response is missing {', '.join(missing)}")
    cid = check_cid(directory.get("Hash"))
    return {
        "ok": True,
        "provider": "ipfs",
        "preview": False,
        "uploaded": True,
        "manifestCID": cid,
        "receipt": {
            "directory": {"Hash": cid, "Size": directory.get("Size")},
            "files": {n: {"Hash": by_name[n].get("Hash"), "Size": by_name[n].get("Size")} for n in files},
        },
    }


def load_wallet(path: str | Path) -> dict[str, Any]:
    """Load a JWK wallet file (never printed or returned)."""

    try:
        wallet = json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Arweave wallet {path} is not valid JSON") from exc
    if not isinstance(wallet, dict) or wallet.get("kty") != "RSA" or "n" not in wallet:
        raise ValueError("Arweave wallet must be an RSA JWK")
    return wallet


def pin_arweave(
    files: Mapping[str, bytes],
    *,
    wallet_path: str | None,
    gateway: str = DEFAULT_ARWEAVE_GATEWAY,
    send: bool = False,
    session: Any = None,
) -> dict[str, Any]:
    """Upload the bundle to Arweave via :mod:`modelhub_cli.arweave` (only when ``send``)."""

    from . import arweave

    if not send:
        return {
            "ok": True,
            "provider": "arweave",
            "preview": True,
            "uploaded": False,
            "wouldUpload": {"gateway": gateway, "bundle": arweave.bundle_preview(files, index=MANIFEST_NAME)},
            "manifestCID": None,
            "receipt": None,
            "message": "pass --send to upload",
        }
    if not wallet_path:
        raise ValueError(f"an Arweave wallet is required; pass --arweave-wallet or set {ENV_ARWEAVE_WALLET}")
    wallet = load_wallet(wallet_path)
    receipt = arweave.upload_bundle(files, wallet=wallet, gateway=gateway, index=MANIFEST_NAME, session=session)
    cid = check_cid(receipt.get("id") if isinstance(receipt, Mapping) else None)
    returned_files = receipt.get("files")
    if not isinstance(returned_files, Mapping) or any(
        not isinstance(returned_files.get(name), str) or not returned_files[name]
        for name in files
    ):
        raise PinError("Arweave receipt is missing uploaded files")
    return {
        "ok": True,
        "provider": "arweave",
        "preview": False,
        "uploaded": True,
        "manifestCID": cid,
        "receipt": {"id": cid, "files": dict(receipt.get("files", {}))},
    }


def run(args: argparse.Namespace, environ: Mapping[str, str] | None = None, session: Any = None) -> dict[str, Any]:
    """Handler for ``pin``; ``environ`` and ``session`` are injectable for tests."""

    env = os.environ if environ is None else environ
    files = load_bundle(args.manifest, getattr(args, "readme", None))
    def finish(result: dict[str, Any]) -> dict[str, Any]:
        result["readme"] = "included" if README_NAME in files else "omitted: no sibling README.md; manifest only"
        return result

    send = getattr(args, "mode", TransactionMode.PREVIEW) == TransactionMode.SEND
    provider = args.provider
    if provider == "dry-run":
        return finish(pin_dry_run(files))
    if provider == "ipfs":
        api = getattr(args, "ipfs_api", None) or env.get(ENV_IPFS_API)
        if not api:
            raise ValueError(f"pass --ipfs-api or set {ENV_IPFS_API}")
        return finish(pin_ipfs(files, api=api, token=env.get(ENV_IPFS_TOKEN) or None, send=send, session=session))
    if provider == "arweave":
        wallet = getattr(args, "arweave_wallet", None) or env.get(ENV_ARWEAVE_WALLET)
        gateway = getattr(args, "arweave_gateway", None) or env.get(ENV_ARWEAVE_GATEWAY) or DEFAULT_ARWEAVE_GATEWAY
        return finish(pin_arweave(files, wallet_path=wallet, gateway=gateway, send=send, session=session))
    raise ValueError(f"unknown provider {provider!r}; choose one of {', '.join(PROVIDERS)}")



def _handler(args: argparse.Namespace) -> dict[str, Any]:
    return run(args)


def register(subparsers: Any) -> argparse.ArgumentParser:
    """Add the ``pin`` command leaf."""

    parser: argparse.ArgumentParser = subparsers.add_parser("pin", help="pin manifest + README, return manifestCID")
    parser.add_argument("manifest", metavar="manifest.json")
    parser.add_argument("--provider", required=True, choices=PROVIDERS)
    parser.add_argument("--readme", metavar="README.md", default=None)
    parser.add_argument("--ipfs-api", metavar="URL", default=None, help=f"IPFS HTTP API (env {ENV_IPFS_API})")
    parser.add_argument("--arweave-wallet", metavar="JWK", default=None, help=f"JWK file (env {ENV_ARWEAVE_WALLET})")
    parser.add_argument("--arweave-gateway", metavar="URL", default=None, help=f"default {DEFAULT_ARWEAVE_GATEWAY}")
    add_mode(parser)
    parser.set_defaults(handler=_handler)
    return parser
