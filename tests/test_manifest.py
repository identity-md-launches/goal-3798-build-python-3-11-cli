"""Offline tests for deterministic manifest construction and verification."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pytest

from modelhub_cli.manifest import (
    MAX_DESCRIPTION_BYTES,
    MAX_LINKS,
    SCHEMA,
    build_manifest,
    register,
    verify_manifest,
)


def _metadata(**overrides: object) -> dict[str, object]:
    result: dict[str, object] = {
        "slug": "acme/tiny-model",
        "name": "Tiny Model",
        "description": "A deterministic fixture",
        "license": "MIT",
        "relation": "BASE",
        "links": {"source": "https://example.invalid/model"},
        "hardware": {"ramGiB": 8, "accelerator": "cpu"},
    }
    result.update(overrides)
    return result


def _write_model(root: Path, metadata: dict[str, object] | None = None) -> None:
    root.mkdir()
    (root / "modelhub.json").write_text(json.dumps(metadata or _metadata()), encoding="utf-8")
    (root / "weights.bin").write_bytes(b"root weights")
    (root / "q4").mkdir()
    (root / "q4" / "part-02.bin").write_bytes(b"second")
    (root / "q4" / "part-01.bin").write_bytes(b"first")


def test_build_has_complete_metadata_indexed_shards_and_deterministic_hashes(tmp_path: Path) -> None:
    model = tmp_path / "model"
    _write_model(model)

    first = build_manifest(model)
    second = build_manifest(model)

    assert first == second
    assert first["schema"] == SCHEMA
    assert first["repo"] == {
        "slug": "acme/tiny-model",
        "name": "Tiny Model",
        "description": "A deterministic fixture",
        "license": "MIT",
        "relation": "BASE",
    }
    assert first["links"]["source"].startswith("https://")
    assert first["hardware"]["ramGiB"] == 8
    assert [entry["name"] for entry in first["builds"]] == ["default", "q4"]
    q4 = first["builds"][1]["shards"]
    assert [shard["index"] for shard in q4] == [0, 1]
    assert [shard["path"] for shard in q4] == ["q4/part-01.bin", "q4/part-02.bin"]
    assert q4[0]["bytes"] == 5
    assert q4[0]["sha256"] == hashlib.sha256(b"first").hexdigest()
    assert all(shard["path"] != "modelhub.json" for build in first["builds"] for shard in build["shards"])


def test_meta_file_and_explicit_flags_override_metadata(tmp_path: Path) -> None:
    model = tmp_path / "model"
    model.mkdir()
    (model / "weights.bin").write_bytes(b"x")
    meta = tmp_path / "custom.json"
    meta.write_text(json.dumps(_metadata(slug="old/slug", name="Old")), encoding="utf-8")

    manifest = build_manifest(model, meta=meta, slug="new/slug", name="New")

    assert manifest["repo"]["slug"] == "new/slug"
    assert manifest["repo"]["name"] == "New"
    assert [item["path"] for item in manifest["builds"][0]["shards"]] == ["weights.bin"]


def test_quantizations_and_optional_info_hashes(tmp_path: Path) -> None:
    model = tmp_path / "model"
    info_v1 = "A1" * 20
    info_v2 = "B2" * 32
    _write_model(
        model,
        _metadata(quantizations={"q4": {"infoHashV1": info_v1, "infoHashV2": info_v2}}),
    )

    manifest = build_manifest(model)

    assert "builds" not in manifest
    assert manifest["quantizations"][1]["infoHashV1"] == info_v1.lower()
    assert manifest["quantizations"][1]["infoHashV2"] == info_v2.lower()


@pytest.mark.parametrize(
    "slug",
    [
        "ab",
        "a" * 97,
        "Upper/case",
        "-starts-bad",
        "ends-bad-",
        "contains space",
        "mødel/name",
    ],
)
def test_every_invalid_slug_rule_is_rejected(tmp_path: Path, slug: str) -> None:
    model = tmp_path / "model"
    model.mkdir()
    (model / "x").write_bytes(b"x")
    with pytest.raises(ValueError, match="slug"):
        build_manifest(model, meta=_metadata(slug=slug))


@pytest.mark.parametrize("slug", ["abc", "a..b", "a__//--b", "a/model.v1-q4"])
def test_valid_slugs_include_adjacent_separators(tmp_path: Path, slug: str) -> None:
    model = tmp_path / slug.replace("/", "_")
    model.mkdir()
    (model / "x").write_bytes(b"x")
    assert build_manifest(model, meta=_metadata(slug=slug))["repo"]["slug"] == slug


def test_named_string_count_and_info_hash_bounds(tmp_path: Path) -> None:
    model = tmp_path / "model"
    model.mkdir()
    (model / "x").write_bytes(b"x")
    with pytest.raises(ValueError, match="description"):
        build_manifest(model, meta=_metadata(description="é" * (MAX_DESCRIPTION_BYTES // 2 + 1)))
    with pytest.raises(ValueError, match="links count"):
        build_manifest(model, meta=_metadata(links={str(i): i for i in range(MAX_LINKS + 1)}))
    with pytest.raises(ValueError, match="40 hexadecimal"):
        build_manifest(model, meta=_metadata(builds={"default": {"infoHashV1": "x" * 40}}))


def test_build_definitions_cannot_name_missing_directories(tmp_path: Path) -> None:
    model = tmp_path / "model"
    model.mkdir()
    (model / "x").write_bytes(b"x")
    with pytest.raises(ValueError, match="no directory"):
        build_manifest(model, meta=_metadata(builds={"ghost": {}}))


def test_symlinks_are_rejected_to_keep_shards_inside_directory(tmp_path: Path) -> None:
    model = tmp_path / "model"
    model.mkdir()
    outside = tmp_path / "outside"
    outside.write_bytes(b"secret")
    (model / "linked").symlink_to(outside)
    with pytest.raises(ValueError, match="symlinks"):
        build_manifest(model, meta=_metadata())


def test_verify_reports_tampered_missing_and_extra_shards(tmp_path: Path) -> None:
    model = tmp_path / "model"
    _write_model(model)
    manifest = build_manifest(model)
    (model / "weights.bin").write_bytes(b"tampered and longer")
    (model / "q4" / "part-01.bin").unlink()
    (model / "q4" / "extra.bin").write_bytes(b"extra")

    result = verify_manifest(manifest, model)

    assert result["ok"] is False
    assert result["missing"] == ["q4/part-01.bin"]
    assert result["unlisted"] == ["q4/extra.bin"]
    assert [item["path"] for item in result["size_mismatches"]] == ["weights.bin"]
    assert [item["path"] for item in result["sha256_mismatches"]] == ["weights.bin"]


def test_verify_success_and_unsafe_manifest_path_rejection(tmp_path: Path) -> None:
    model = tmp_path / "model"
    _write_model(model)
    manifest = build_manifest(model)
    assert verify_manifest(manifest, model) == {
        "ok": True,
        "missing": [],
        "unlisted": [],
        "size_mismatches": [],
        "sha256_mismatches": [],
    }
    manifest["builds"][0]["shards"][0]["path"] = "../escape"
    with pytest.raises(ValueError, match="unsafe"):
        verify_manifest(manifest, model)


def test_register_handlers_write_and_verify_without_including_output(tmp_path: Path) -> None:
    model = tmp_path / "model"
    _write_model(model)
    output = model / "manifest.json"
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    register(commands)

    build_args = parser.parse_args(["manifest", "build", str(model), "--out", str(output)])
    built = build_args.handler(build_args)
    assert built["ok"] is True
    assert output.is_file()
    assert all(
        shard["path"] != "manifest.json"
        for item in built["manifest"]["builds"]
        for shard in item["shards"]
    )

    verify_args = parser.parse_args(["manifest", "verify", str(output), str(model)])
    assert verify_args.handler(verify_args)["ok"] is True
