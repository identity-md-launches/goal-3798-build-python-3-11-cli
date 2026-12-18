"""Package contracts that do not require the future CLI or Ethereum clients."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import subprocess
import sys
import tomllib

import pytest

import modelhub_cli


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def config() -> dict:
    with (ROOT / "pyproject.toml").open("rb") as source:
        return tomllib.load(source)


def test_project_metadata(config: dict) -> None:
    project = config["project"]
    assert project["name"] == "modelhub-cli"
    assert project["requires-python"] == ">=3.11"
    assert project["description"]
    assert project["version"] == modelhub_cli.__version__
    # A checkout without a README, dispatcher, or ABI resources must still build.
    assert "readme" not in project
    assert "dynamic" not in project


def test_public_version() -> None:
    assert isinstance(modelhub_cli.__version__, str)
    assert modelhub_cli.__version__ == "0.1.0"
    assert modelhub_cli.__all__ == ["__version__"]


def test_pep517_backend(config: dict) -> None:
    assert config["build-system"] == {
        "requires": ["setuptools>=68", "wheel>=0.41"],
        "build-backend": "setuptools.build_meta",
    }


@pytest.mark.parametrize("name", ["modelhub-cli", "modelhub"])
def test_console_entry_points(config: dict, name: str) -> None:
    # Inspect the declaration without loading the dispatcher before it arrives.
    assert config["project"]["scripts"][name] == "modelhub_cli.cli:main"


def test_runtime_dependency_ranges(config: dict) -> None:
    assert set(config["project"]["dependencies"]) == {
        "web3>=7.0,<8",
        "eth-account>=0.13.1,<0.14",
        "eth-abi>=5.0.1,<6",
        "eth-utils>=5.0,<6",
        "requests>=2.31,<3",
        "cryptography>=42",
    }


def test_test_extra(config: dict) -> None:
    assert set(config["project"]["optional-dependencies"]["test"]) == {
        "pytest>=8,<10",
        "build>=1.2,<2",
        "setuptools>=68",
        "wheel>=0.41",
    }


def test_src_discovery(config: dict) -> None:
    setuptools = config["tool"]["setuptools"]
    assert setuptools["package-dir"] == {"": "src"}
    assert setuptools["packages"]["find"] == {
        "where": ["src"],
        "include": ["modelhub_cli", "modelhub_cli.*"],
        "namespaces": True,
    }
    spec = importlib.util.find_spec("modelhub_cli")
    assert spec is not None
    assert spec.origin is not None
    assert Path(spec.origin).resolve() == ROOT / "src/modelhub_cli/__init__.py"


def test_package_data(config: dict) -> None:
    setuptools = config["tool"]["setuptools"]
    assert setuptools["include-package-data"] is True
    assert set(setuptools["package-data"]["modelhub_cli"]) == {
        "py.typed",
        "abis/26d45bc/*.json",
    }
    assert (ROOT / "src/modelhub_cli/py.typed").is_file()


def test_pytest_discovery(config: dict) -> None:
    options = config["tool"]["pytest"]["ini_options"]
    assert options["testpaths"] == ["tests"]
    assert options["pythonpath"] == ["src"]


def test_import_without_clients_or_side_effects() -> None:
    # -I -S removes installed dependencies and environment-based import paths.
    # Normal import machinery must still be allowed to read Python source files.
    code = """
import builtins
import sys

sys.path.insert(0, sys.argv[1])

def forbid_io(*args, **kwargs):
    raise AssertionError("package import performed I/O")

def audit(event, args):
    if event.startswith(("socket.", "subprocess.")) or event == "os.system":
        forbid_io()

builtins.open = forbid_io
sys.addaudithook(audit)
import modelhub_cli
assert modelhub_cli.__version__
for name in ("modelhub_cli.cli", "web3", "eth_account", "requests", "cryptography"):
    assert name not in sys.modules, name
"""
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-B", "-c", code, str(ROOT / "src")],
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
