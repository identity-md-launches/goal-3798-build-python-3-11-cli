"""Deterministic, offline ModelHub manifest construction and verification."""

from __future__ import annotations

import argparse
import hashlib
import math
import json
import os
import re
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Any, Final


SCHEMA: Final = "modelhub.manifest/1"
SLUG_PATTERN: Final = re.compile(r"[a-z0-9][a-z0-9._/-]{1,94}[a-z0-9]\Z", re.ASCII)
INFO_HASH_V1_PATTERN: Final = re.compile(r"[0-9a-fA-F]{40}\Z", re.ASCII)
INFO_HASH_V2_PATTERN: Final = re.compile(r"[0-9a-fA-F]{64}\Z", re.ASCII)
RELATIONS: Final = frozenset({"BASE", "FINETUNE", "QUANTIZED", "ADAPTER", "MERGE"})

# Manifest limits are deliberately CLI policy, rather than claims about the contract.
MAX_NAME_BYTES: Final = 256
MAX_DESCRIPTION_BYTES: Final = 8_192
MAX_LICENSE_BYTES: Final = 256
MAX_BASE_BYTES: Final = 128
MAX_BUILD_NAME_BYTES: Final = 256
MAX_PATH_BYTES: Final = 1_024
MAX_LINKS: Final = 64
MAX_HARDWARE_FIELDS: Final = 64
MAX_BUILDS: Final = 256
MAX_SHARDS: Final = 100_000
MAX_MANIFEST_BYTES: Final = 16 * 1024 * 1024
HASH_CHUNK_SIZE: Final = 1024 * 1024

_REPO_FIELDS: Final = ("slug", "name", "description", "license", "relation", "base")
_RESERVED_FILES: Final = frozenset({"modelhub.json"})


def build_manifest(
    directory: str | os.PathLike[str],
    *,
    meta: str | os.PathLike[str] | Mapping[str, Any] | None = None,
    slug: str | None = None,
    name: str | None = None,
    description: str | None = None,
    license: str | None = None,
    relation: str | None = None,
    base: str | None = None,
    links: Mapping[str, Any] | None = None,
    hardware: Mapping[str, Any] | None = None,
    exclude_paths: Sequence[str | os.PathLike[str]] = (),
) -> dict[str, Any]:
    """Build and return a deterministic ``modelhub.manifest/1`` dictionary.

    Metadata is loaded from *meta*, or from ``modelhub.json`` in *directory*.
    Explicit keyword values override metadata. Files directly in *directory* form
    build ``default``; each immediate subdirectory forms one additional build.
    Symlinks and non-regular filesystem entries are rejected.
    """

    root = _directory(directory)
    metadata, metadata_path = _load_metadata(root, meta)
    overrides = {
        "slug": slug,
        "name": name,
        "description": description,
        "license": license,
        "relation": relation,
        "base": base,
    }
    repo_source = metadata.get("repo", metadata)
    if not isinstance(repo_source, Mapping):
        raise ValueError("metadata 'repo' must be an object")
    repo: dict[str, Any] = {
        key: overrides[key] if overrides[key] is not None else repo_source.get(key)
        for key in _REPO_FIELDS
    }
    repo = {key: value for key, value in repo.items() if value is not None}
    _validate_repo(repo)

    manifest_links = links if links is not None else metadata.get("links", {})
    manifest_hardware = hardware if hardware is not None else metadata.get("hardware", {})
    checked_links = _validate_object("links", manifest_links, MAX_LINKS)
    checked_hardware = _validate_object("hardware", manifest_hardware, MAX_HARDWARE_FIELDS)

    excluded = {_resolved_optional(root, value) for value in exclude_paths}
    if metadata_path is not None:
        excluded.add(metadata_path)
    groups = _scan_groups(root, excluded)
    definitions, output_key = _build_definitions(metadata)
    unknown = sorted(set(definitions) - set(groups))
    if unknown:
        raise ValueError(f"metadata describes builds with no directory: {', '.join(unknown)}")
    if len(groups) > MAX_BUILDS:
        raise ValueError(f"build count exceeds MAX_BUILDS ({MAX_BUILDS})")

    entries: list[dict[str, Any]] = []
    shard_count = 0
    for build_name in sorted(groups):
        _bounded_string("build name", build_name, MAX_BUILD_NAME_BYTES, allow_empty=False)
        definition = definitions.get(build_name, {})
        entry: dict[str, Any] = {"name": build_name}
        for key, pattern in (("infoHashV1", INFO_HASH_V1_PATTERN), ("infoHashV2", INFO_HASH_V2_PATTERN)):
            value = definition.get(key)
            if value is not None:
                if not isinstance(value, str) or pattern.fullmatch(value) is None:
                    bits = 40 if key.endswith("V1") else 64
                    raise ValueError(f"{build_name}.{key} must be exactly {bits} hexadecimal characters")
                entry[key] = value.lower()
        shards: list[dict[str, Any]] = []
        for index, (relative, path) in enumerate(groups[build_name]):
            size, digest = _hash_file(path)
            shards.append({"index": index, "path": relative, "bytes": size, "sha256": digest})
        entry["shards"] = shards
        shard_count += len(shards)
        entries.append(entry)
    if shard_count > MAX_SHARDS:
        raise ValueError(f"shard count exceeds MAX_SHARDS ({MAX_SHARDS})")

    result: dict[str, Any] = {"schema": SCHEMA, "repo": repo}
    if checked_links:
        result["links"] = checked_links
    if checked_hardware:
        result["hardware"] = checked_hardware
    result[output_key] = entries
    serialize_manifest(result)
    return result


def verify_manifest(
    manifest: Mapping[str, Any],
    directory: str | os.PathLike[str],
    *,
    exclude_paths: Sequence[str | os.PathLike[str]] = (),
) -> dict[str, Any]:
    """Verify shard paths, sizes, and SHA-256 digests without network access."""

    root = _directory(directory)
    serialize_manifest(manifest)
    if manifest.get("schema") != SCHEMA:
        raise ValueError(f"manifest schema must be {SCHEMA!r}")
    _validate_loaded(manifest)
    collection = _manifest_collection(manifest)
    listed: set[str] = set()
    missing: list[str] = []
    size_mismatches: list[dict[str, Any]] = []
    hash_mismatches: list[dict[str, str]] = []
    expected_index = 0
    for entry in collection:
        if not isinstance(entry, Mapping):
            raise ValueError("each build must be an object")
        shards = entry.get("shards")
        if not isinstance(shards, list):
            raise ValueError("each build must contain a shards array")
        expected_index = 0
        for shard in shards:
            if not isinstance(shard, Mapping):
                raise ValueError("each shard must be an object")
            index = shard.get("index")
            if not isinstance(index, int) or isinstance(index, bool) or index != expected_index:
                raise ValueError("shard indexes must be contiguous and start at zero within each build")
            expected_index += 1
            relative = _safe_relative(shard.get("path"))
            if relative in listed:
                raise ValueError(f"duplicate shard path: {relative}")
            listed.add(relative)
            expected_size = shard.get("bytes")
            expected_hash = shard.get("sha256")
            if not isinstance(expected_size, int) or isinstance(expected_size, bool) or expected_size < 0:
                raise ValueError(f"invalid byte size for shard {relative}")
            if not isinstance(expected_hash, str) or re.fullmatch(r"[0-9a-f]{64}", expected_hash) is None:
                raise ValueError(f"invalid SHA-256 for shard {relative}")
            path = _contained_file(root, relative)
            if path is None:
                missing.append(relative)
                continue
            actual_size, actual_hash = _hash_file(path)
            if actual_size != expected_size:
                size_mismatches.append(
                    {"path": relative, "expected": expected_size, "actual": actual_size}
                )
            if actual_hash != expected_hash:
                hash_mismatches.append(
                    {"path": relative, "expected": expected_hash, "actual": actual_hash}
                )

    excluded = {_resolved_optional(root, value) for value in exclude_paths}
    metadata_path = root / "modelhub.json"
    excluded.add(metadata_path.resolve(strict=False))
    actual = {relative for _, relative, _ in _scan_files(root, excluded)}
    unlisted = sorted(actual - listed)
    missing.sort()
    result: dict[str, Any] = {
        "ok": not (missing or unlisted or size_mismatches or hash_mismatches),
        "missing": missing,
        "unlisted": unlisted,
        "size_mismatches": size_mismatches,
        "sha256_mismatches": hash_mismatches,
    }
    return result


def register(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``manifest build`` and ``manifest verify`` argparse commands."""

    manifest_parser = subparsers.add_parser("manifest", help="build or verify an offline manifest")
    commands = manifest_parser.add_subparsers(dest="manifest_command", required=True)

    build = commands.add_parser("build", help="build a manifest from a model directory")
    build.add_argument("directory", metavar="DIR")
    build.add_argument("--out", default="manifest.json", metavar="FILE")
    build.add_argument("--meta", metavar="FILE")
    build.add_argument("--slug")
    build.add_argument("--name")
    build.add_argument("--description")
    build.add_argument("--license")
    build.add_argument("--relation", choices=sorted(RELATIONS))
    build.add_argument("--base")
    build.set_defaults(handler=_handle_build)

    verify = commands.add_parser("verify", help="verify manifest shards offline")
    verify.add_argument("manifest", metavar="MANIFEST")
    verify.add_argument("directory", metavar="DIR")
    verify.set_defaults(handler=_handle_verify)


def _handle_build(args: argparse.Namespace) -> dict[str, Any]:
    out = Path(args.out)
    manifest = build_manifest(
        args.directory,
        meta=args.meta,
        slug=args.slug,
        name=args.name,
        description=args.description,
        license=args.license,
        relation=args.relation,
        base=args.base,
        exclude_paths=(out,),
    )
    payload = serialize_manifest(manifest)
    out.write_bytes(payload)
    return {"ok": True, "out": str(out), "manifest": manifest}


def _handle_verify(args: argparse.Namespace) -> dict[str, Any]:
    path = Path(args.manifest)
    value = load_manifest(path)
    return verify_manifest(value, args.directory, exclude_paths=(path,))


def _directory(value: str | os.PathLike[str]) -> Path:
    path = Path(value)
    if not path.is_dir():
        raise ValueError(f"model directory does not exist or is not a directory: {path}")
    return path.resolve(strict=True)


def _load_metadata(
    root: Path, meta: str | os.PathLike[str] | Mapping[str, Any] | None
) -> tuple[dict[str, Any], Path | None]:
    if isinstance(meta, Mapping):
        return dict(meta), None
    path = Path(meta).resolve(strict=False) if meta is not None else root / "modelhub.json"
    if meta is None and not path.exists():
        return {}, None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid metadata JSON in {path}: {exc.msg}") from exc
    if not isinstance(value, dict):
        raise ValueError("metadata JSON must contain an object")
    return value, path.resolve(strict=True)


def _validate_repo(repo: Mapping[str, Any]) -> None:
    slug = repo.get("slug")
    if not isinstance(slug, str) or SLUG_PATTERN.fullmatch(slug) is None:
        raise ValueError(
            "slug must be 3-96 ASCII bytes, begin and end with an alphanumeric, "
            "and contain only lowercase letters, digits, '.', '_', '/', or '-'"
        )
    for key, limit in (
        ("name", MAX_NAME_BYTES),
        ("description", MAX_DESCRIPTION_BYTES),
        ("license", MAX_LICENSE_BYTES),
        ("base", MAX_BASE_BYTES),
    ):
        if key in repo:
            _bounded_string(key, repo[key], limit, allow_empty=key in {"description", "base"})
    relation = repo.get("relation")
    if relation is not None and relation not in RELATIONS:
        raise ValueError(f"relation must be one of: {', '.join(sorted(RELATIONS))}")


def _validate_object(name: str, value: Any, maximum: int) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ValueError(f"{name} must be an object")
    if len(value) > maximum:
        raise ValueError(f"{name} count exceeds maximum ({maximum})")
    result: dict[str, Any] = {}
    for key in sorted(value):
        if not isinstance(key, str) or not key:
            raise ValueError(f"{name} keys must be non-empty strings")
        item = value[key]
        if not isinstance(item, (str, int, float, bool)) and item is not None:
            raise ValueError(f"{name}.{key} must be a JSON scalar")
        if isinstance(item, str):
            _bounded_string(f"{name}.{key}", item, MAX_DESCRIPTION_BYTES, allow_empty=True)
        result[key] = item
    return result


def _build_definitions(metadata: Mapping[str, Any]) -> tuple[dict[str, Mapping[str, Any]], str]:
    keys = [key for key in ("builds", "quantizations") if key in metadata]
    if len(keys) > 1:
        raise ValueError("metadata must use either 'builds' or 'quantizations', not both")
    output_key = keys[0] if keys else "builds"
    raw = metadata.get(output_key, {})
    if isinstance(raw, list):
        converted: dict[str, Mapping[str, Any]] = {}
        for item in raw:
            if not isinstance(item, Mapping) or not isinstance(item.get("name"), str):
                raise ValueError(f"metadata {output_key} list entries require a string name")
            if item["name"] in converted:
                raise ValueError(f"duplicate metadata build name: {item['name']}")
            converted[item["name"]] = item
        return converted, output_key
    if not isinstance(raw, Mapping):
        raise ValueError(f"metadata '{output_key}' must be an object or array")
    definitions: dict[str, Mapping[str, Any]] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not isinstance(value, Mapping):
            raise ValueError(f"metadata '{output_key}' must map names to objects")
        definitions[key] = value
    return definitions, output_key


def _walk_error(exc: OSError) -> None:
    raise ValueError(f"cannot read model directory: {exc}") from exc


def _scan_files(root: Path, excluded: set[Path]) -> list[tuple[str | None, str, Path]]:
    """Return ``(group, relative, path)``; group is None for root-level files."""

    found: list[tuple[str | None, str, Path]] = []
    try:
        children = sorted(root.iterdir(), key=lambda path: path.name)
    except OSError as exc:
        raise ValueError(f"cannot read model directory: {exc}") from exc
    for child in children:
        if child.is_symlink():
            raise ValueError(f"symlinks are not allowed in model directories: {child}")
        resolved = child.resolve(strict=True)
        if resolved in excluded or child.name in _RESERVED_FILES:
            continue
        if child.is_file():
            found.append((None, _relative_path(root, child), child))
        elif child.is_dir():
            files: list[tuple[str | None, str, Path]] = []
            for current, dir_names, file_names in os.walk(child, onerror=_walk_error, followlinks=False):
                current_path = Path(current)
                dir_names.sort()
                file_names.sort()
                for dirname in dir_names:
                    if (current_path / dirname).is_symlink():
                        raise ValueError(f"symlinks are not allowed in model directories: {current_path / dirname}")
                for filename in file_names:
                    path = current_path / filename
                    if path.is_symlink():
                        raise ValueError(f"symlinks are not allowed in model directories: {path}")
                    resolved_file = path.resolve(strict=True)
                    if resolved_file in excluded:
                        continue
                    if not path.is_file():
                        raise ValueError(f"non-regular shard is not allowed: {path}")
                    files.append((child.name, _relative_path(root, path), path))
            found.extend(sorted(files, key=lambda item: item[1]))
        else:
            raise ValueError(f"non-regular entry is not allowed: {child}")
    return found


def _scan_groups(root: Path, excluded: set[Path]) -> dict[str, list[tuple[str, Path]]]:
    groups: dict[str, list[tuple[str, Path]]] = {}
    root_files: list[tuple[str, Path]] = []
    for group, relative, path in _scan_files(root, excluded):
        if group is None:
            root_files.append((relative, path))
        else:
            groups.setdefault(group, []).append((relative, path))
    if root_files:
        if "default" in groups:
            raise ValueError(
                "naming conflict: root-level files and a 'default' subdirectory both map to build 'default'"
            )
        groups["default"] = root_files
    return groups


def _relative_path(root: Path, path: Path) -> str:
    relative = path.relative_to(root).as_posix()
    _bounded_string("shard path", relative, MAX_PATH_BYTES, allow_empty=False)
    return relative


def _safe_relative(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("shard path must be a string")
    _bounded_string("shard path", value, MAX_PATH_BYTES, allow_empty=False)
    path = PurePosixPath(value)
    if path.is_absolute() or value != path.as_posix() or any(part in {"", ".", ".."} for part in path.parts):
        raise ValueError(f"unsafe shard path: {value!r}")
    return value


def _contained_file(root: Path, relative: str) -> Path | None:
    candidate = root / PurePosixPath(relative)
    if candidate.is_symlink():
        raise ValueError(f"symlink shard is not allowed: {relative}")
    try:
        resolved = candidate.resolve(strict=True)
    except FileNotFoundError:
        return None
    if root not in resolved.parents or not resolved.is_file():
        raise ValueError(f"shard is not a regular file inside the model directory: {relative}")
    return resolved


def _resolved_optional(root: Path, value: str | os.PathLike[str]) -> Path:
    path = Path(value)
    if not path.is_absolute():
        path = Path.cwd() / path
    return path.resolve(strict=False)


def _hash_file(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        while chunk := stream.read(HASH_CHUNK_SIZE):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def _bounded_string(name: str, value: Any, maximum: int, *, allow_empty: bool) -> None:
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string")
    length = len(value.encode("utf-8"))
    if (not allow_empty and length == 0) or length > maximum:
        lower = "1" if not allow_empty else "0"
        raise ValueError(f"{name} must be {lower}-{maximum} UTF-8 bytes")


def _manifest_collection(manifest: Mapping[str, Any]) -> list[Any]:
    present = [key for key in ("builds", "quantizations") if key in manifest]
    if len(present) != 1 or not isinstance(manifest[present[0]], list):
        raise ValueError("manifest must contain exactly one builds or quantizations array")
    return manifest[present[0]]


def serialize_manifest(value: Mapping[str, Any]) -> bytes:
    """Return the exact UTF-8 bytes written for *value*, enforcing MAX_MANIFEST_BYTES."""

    try:
        text = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
    except (TypeError, ValueError) as exc:
        raise ValueError(f"manifest is not valid JSON: {exc}") from exc
    payload = text.encode("utf-8")
    if len(payload) > MAX_MANIFEST_BYTES:
        raise ValueError(f"serialized manifest exceeds MAX_MANIFEST_BYTES ({MAX_MANIFEST_BYTES})")
    return payload


def _reject_constant(name: str) -> Any:
    raise ValueError(f"non-finite number {name} is not allowed in manifest JSON")


def load_manifest(path: str | os.PathLike[str]) -> dict[str, Any]:
    """Read a manifest file, bounding its size before parsing."""

    source = Path(path)
    try:
        with source.open("rb") as stream:
            raw = stream.read(MAX_MANIFEST_BYTES + 1)
    except OSError as exc:
        raise ValueError(f"cannot read manifest {source}: {exc}") from exc
    if len(raw) > MAX_MANIFEST_BYTES:
        raise ValueError(f"manifest file exceeds MAX_MANIFEST_BYTES ({MAX_MANIFEST_BYTES})")
    try:
        value = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)
    except UnicodeDecodeError as exc:
        raise ValueError(f"manifest {source} is not valid UTF-8") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid manifest JSON in {source}: {exc.msg}") from exc
    if not isinstance(value, dict):
        raise ValueError("manifest JSON must contain an object")
    return value


def _check_finite(value: Any) -> None:
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("manifest contains a non-finite number")
    if isinstance(value, Mapping):
        for item in value.values():
            _check_finite(item)
    elif isinstance(value, list):
        for item in value:
            _check_finite(item)


def _validate_loaded(manifest: Mapping[str, Any]) -> None:
    """Apply build-time bounds to a manifest loaded for verification."""

    _check_finite(manifest)
    repo = manifest.get("repo")
    if not isinstance(repo, Mapping):
        raise ValueError("manifest 'repo' must be an object")
    _validate_repo(repo)
    _validate_object("links", manifest.get("links"), MAX_LINKS)
    _validate_object("hardware", manifest.get("hardware"), MAX_HARDWARE_FIELDS)
    collection = _manifest_collection(manifest)
    if len(collection) > MAX_BUILDS:
        raise ValueError(f"build count exceeds MAX_BUILDS ({MAX_BUILDS})")
    names: set[str] = set()
    total = 0
    for entry in collection:
        if not isinstance(entry, Mapping):
            raise ValueError("each build must be an object")
        name = entry.get("name")
        _bounded_string("build name", name, MAX_BUILD_NAME_BYTES, allow_empty=False)
        if name in names:
            raise ValueError(f"duplicate build name: {name}")
        names.add(name)
        for key, pattern in (("infoHashV1", INFO_HASH_V1_PATTERN), ("infoHashV2", INFO_HASH_V2_PATTERN)):
            if key in entry:
                value = entry[key]
                if not isinstance(value, str) or pattern.fullmatch(value) is None:
                    raise ValueError(f"{name}.{key} is not a valid infoHash")
        shards = entry.get("shards")
        if not isinstance(shards, list):
            raise ValueError("each build must contain a shards array")
        total += len(shards)
        if total > MAX_SHARDS:
            raise ValueError(f"shard count exceeds MAX_SHARDS ({MAX_SHARDS})")
