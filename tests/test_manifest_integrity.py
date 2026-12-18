"""Integrity regressions for offline manifest build/verify (stdlib unittest)."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modelhub_cli import manifest as m  # noqa: E402


def _tree(root: Path, files: dict[str, bytes]) -> None:
    for rel, data in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def _build_args(directory: Path, out: Path) -> argparse.Namespace:
    return argparse.Namespace(directory=str(directory), out=str(out), meta=None, slug="org/model-1",
                              name=None, description=None, license=None, relation=None, base=None)


class IntegrityTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.model = self.tmp / "model"
        self.model.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_default_collision_rejected_and_output_unchanged(self) -> None:
        _tree(self.model, {"a.bin": b"a", "default/b.bin": b"b"})
        out = self.tmp / "manifest.json"
        out.write_bytes(b"previous")
        with self.assertRaisesRegex(ValueError, "conflict"):
            m._handle_build(_build_args(self.model, out))
        self.assertEqual(out.read_bytes(), b"previous")

    def test_verify_detects_omitted_root_file_and_tampering(self) -> None:
        _tree(self.model, {"default/b.bin": b"b", "q4/x.bin": b"xx"})
        manifest = m.build_manifest(self.model, slug="org/model-1")
        self.assertTrue(m.verify_manifest(manifest, self.model)["ok"])
        _tree(self.model, {"a.bin": b"a"})
        report = m.verify_manifest(manifest, self.model)
        self.assertFalse(report["ok"])
        self.assertEqual(report["unlisted"], ["a.bin"])
        (self.model / "a.bin").unlink()
        _tree(self.model, {"q4/x.bin": b"yy"})
        report = m.verify_manifest(manifest, self.model)
        self.assertEqual([x["path"] for x in report["sha256_mismatches"]], ["q4/x.bin"])

    def test_round_trip_via_cli_handlers(self) -> None:
        _tree(self.model, {"a.bin": b"a", "q8/s-0.bin": b"s0", "q8/s-1.bin": b"s1"})
        out = self.tmp / "manifest.json"
        result = m._handle_build(_build_args(self.model, out))
        raw = out.read_bytes()
        self.assertEqual(raw, m.serialize_manifest(result["manifest"]))
        self.assertTrue(raw.endswith(b"\n"))
        report = m._handle_verify(argparse.Namespace(manifest=str(out), directory=str(self.model)))
        self.assertTrue(report["ok"], report)
        quant = m.build_manifest(self.model, meta={"repo": {"slug": "org/q"}, "quantizations": {}})
        self.assertIn("quantizations", quant)
        self.assertTrue(m.verify_manifest(quant, self.model)["ok"])

    def test_exact_byte_cap_including_utf8_and_whitespace(self) -> None:
        _tree(self.model, {"a.bin": b"a"})
        manifest = m.build_manifest(self.model, slug="org/model-1", description="\u00e9\u00e9")
        exact = len(m.serialize_manifest(manifest))
        compact = len(json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())
        self.assertGreater(exact, compact)
        out = self.tmp / "manifest.json"
        with mock.patch.object(m, "MAX_MANIFEST_BYTES", exact):
            m._handle_build(argparse.Namespace(**{**vars(_build_args(self.model, out)), "description": "\u00e9\u00e9"}))
            self.assertEqual(len(out.read_bytes()), exact)
            m.load_manifest(out)
        out.write_bytes(b"old")
        with mock.patch.object(m, "MAX_MANIFEST_BYTES", exact - 1):
            with self.assertRaisesRegex(ValueError, "MAX_MANIFEST_BYTES"):
                m._handle_build(argparse.Namespace(**{**vars(_build_args(self.model, out)), "description": "\u00e9\u00e9"}))
            self.assertEqual(out.read_bytes(), b"old")
            big = self.tmp / "big.json"
            big.write_bytes(b" " * exact)
            with self.assertRaisesRegex(ValueError, "MAX_MANIFEST_BYTES"):
                m.load_manifest(big)

    def test_verify_rejects_invalid_metadata_and_indices(self) -> None:
        _tree(self.model, {"a.bin": b"a"})
        good = m.build_manifest(self.model, slug="org/model-1")
        cases = []
        for mutate in (
            lambda d: d["repo"].__setitem__("slug", "Bad"),
            lambda d: d["builds"][0]["shards"][0].__setitem__("index", False),
            lambda d: d["builds"][0]["shards"][0].__setitem__("index", 0.0),
            lambda d: d["builds"][0].__setitem__("infoHashV1", "zz"),
            lambda d: d.__setitem__("hardware", {"vram": float("inf")}),
        ):
            bad = json.loads(json.dumps(good))
            mutate(bad)
            cases.append(bad)
        for bad in cases:
            with self.assertRaises(ValueError):
                m.verify_manifest(bad, self.model)
        path = self.tmp / "nan.json"
        path.write_text(json.dumps(good).replace('"org/model-1"}', '"org/model-1", "x": NaN}'))
        with self.assertRaisesRegex(ValueError, "non-finite"):
            m.load_manifest(path)


if __name__ == "__main__":
    unittest.main()
