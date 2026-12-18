"""Offline loader for the pinned ModelHub contract interfaces."""

import hashlib
import json
from importlib import resources
from pathlib import Path
from typing import Any, Never

REVISION = "26d45bc689fe20edbc608eb0ce85fbf14816e75d"
_SHORT = REVISION[:7]
# Full interface fingerprints, independent of JSON formatting and ABI entry order.
_INTERFACES = {
    "ModelRegistry": "f922a18487d8138b5c84f6b2c0d602108fb841bcae4c376df1cf56c7becb6228",
    "AgentReputationAdapter": "96f9a95a8e185f3502ef3b1962718f8fae62dab4c635c6ecb925f4ac6e85bbcc",
    "SecurityStaking": "609be6419721cf50e30e9b27c67c5c2caf3e86c0500ffed92b6a72d8beb4fb39",
}


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key {key!r}")
        obj[key] = value
    return obj


def _invalid_constant(value: str) -> Never:
    raise ValueError(f"invalid JSON constant {value}")


def _parse(text: str) -> Any:
    return json.loads(text, object_pairs_hook=_unique, parse_constant=_invalid_constant)


def _metadata(obj: dict[str, Any], name: str) -> None:
    for key in ("contractName", "contract_name", "name"):
        if key in obj and obj[key] != name:
            raise ValueError(f"expected {key} {name}")
    for key in ("revision", "commit", "gitCommit", "gitRevision", "commitHash", "abiRevision"):
        if key in obj:
            rev = obj[key]
            if not isinstance(rev, str) or len(rev) < 7 or not REVISION.startswith(rev.lower()):
                raise ValueError(f"inconsistent {key}, expected {_SHORT}")


def _fingerprint(entries: list[dict[str, Any]]) -> str:
    # solc can omit empty outputs. internalType is compiler-specific and
    # does not affect encoding. Keep parameter and tuple component order.
    def normalize(value: Any) -> Any:
        if isinstance(value, list):
            return [normalize(item) for item in value]
        if isinstance(value, dict):
            if "internalType" in value and not isinstance(value["internalType"], str):
                raise ValueError("invalid internalType annotation")
            return {k: normalize(v) for k, v in value.items() if k != "internalType"}
        return value

    records = []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("type"), str):
            raise ValueError("expected ABI entry objects with a type")
        record = normalize(entry)
        if record["type"] == "function":
            record.setdefault("outputs", [])
        records.append(json.dumps(record, sort_keys=True, separators=(",", ":")))
    return hashlib.sha256("\n".join(sorted(records)).encode()).hexdigest()


def load_abi(name: str, abi_dir: str | Path | None = None) -> list[dict[str, Any]]:
    """Read a fresh full ABI. An explicit directory disables resource fallback."""
    if not isinstance(name, str) or name not in _INTERFACES:
        expected = ", ".join(f"{key}.json" for key in _INTERFACES)
        raise ValueError(f"Unknown contract {name!r}. Expected {_SHORT} files {expected}")
    filename = f"{name}.json"
    if abi_dir is None:
        root = resources.files("modelhub_cli").joinpath("abis").joinpath(_SHORT)
    else:
        root = Path(abi_dir)
    path = root.joinpath(filename)
    label = f"{_SHORT} ABI {filename} at {path}"
    try:
        data = path.read_bytes()
    except (FileNotFoundError, NotADirectoryError) as exc:
        raise FileNotFoundError(f"Missing {label}") from exc
    except OSError as exc:
        raise OSError(f"Cannot read {label}") from exc
    try:
        obj = _parse(data.decode("utf-8"))
        if isinstance(obj, dict):
            _metadata(obj, name)
            meta = obj.get("metadata", {})
            if isinstance(meta, str):
                meta = _parse(meta)
            if not isinstance(meta, dict):
                raise ValueError("expected metadata object")
            _metadata(meta, name)
            settings = meta.get("settings", {})
            if not isinstance(settings, dict):
                raise ValueError("expected metadata settings object")
            if "compilationTarget" in settings:
                target = settings["compilationTarget"]
                if not isinstance(target, dict) or list(target.values()) != [name]:
                    raise ValueError("wrong compilationTarget")
            obj = obj.get("abi")
        if not isinstance(obj, list) or not obj:
            raise ValueError("expected a nonempty ABI array or artifact with abi array")
        if _fingerprint(obj) != _INTERFACES[name]:
            raise ValueError(f"ABI shape or signatures differ from {name} release")
        return obj
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"Invalid {label}. {exc}") from exc
