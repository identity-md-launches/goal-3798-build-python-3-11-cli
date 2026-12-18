RESULT: PASS

## Episode 3 verification

Verified the merged release-repairs candidate on Python **3.12.3** (Python 3.11
was not installed). All three prerequisite repairs were landed on the batch
board. The earlier **537** tests below are historical; the current total is
**576 passed, 0 failed**.

Checks executed from the checkout unless stated otherwise:

- Initial system `python3 -B -m pytest -p no:cacheprovider -q` could not run:
  pytest was absent. Standard venv creation also lacked ensurepip. Bootstrapped
  pip into a disposable venv and installed the declared test extra from a
  disposable source copy with `test/scratch/env/bin/pip install './test/scratch[test]'`.
- `test/scratch/env/bin/python -B -m pytest -p no:cacheprovider -q`:
  **576 passed**.
- `test/scratch/env/bin/python -B -m pytest -p no:cacheprovider -q tests/test_integration.py tests/test_manifest_integrity.py tests/test_manifest.py tests/test_commit.py tests/test_pin.py`:
  **94 passed**.
- `test/scratch/env/bin/python -B -m build --wheel --no-isolation test/scratch --outdir test/scratch/dist`:
  built **modelhub_cli-0.1.0-py3-none-any.whl** from the disposable source copy.
- Created a separate clean venv using `python3 -m venv --without-pip test/scratch/clean`;
  installed the wheel and declared test extra using
  `test/scratch/env/bin/python -m pip --python test/scratch/clean/bin/python install 'test/scratch/dist/modelhub_cli-0.1.0-py3-none-any.whl[test]'`.
- From test/scratch/external, outside both source directories:
  `../clean/bin/python -B smoke.py`: **14 console checks passed** across
  both `modelhub` and `modelhub-cli`: version, help, manifest build, verify,
  sibling-README pin dry-run, repo preview, and direct commit preview.
  All **3 packaged 26d45bc ABIs** loaded and passed loader validation.
- Copied the integration test into that external directory and ran
  `../clean/bin/python -B -m pytest -p no:cacheprovider -c /dev/null -o pythonpath= -q test_integration.py`:
  **7 passed**, using the installed wheel without checkout imports.
- The specified acceptance target assertion was run after writing this report
  and passed (exit 0).

Coverage and outcomes: build/verify/pin now checks automatic sibling README
inclusion and excludes weights from the pin bundle, while same-size weight
tampering makes verification fail. Existing focused tests cover explicit README
override, unsafe symlinks, manifest limits and default-build collision,
deadline bounds, snapshot ordering and unsigned EIP-712 dry-run.
Integration checks exercised mocked typed-data, adapter previews and staking
status; all four freeze issues (REL-01, same-commit voting, SS-02, SS-06) appear.
Wrong chain, unforced staking and unforced challenge submissions are refused;
mock broadcasts are never called by the guard tests. Only send may sign or
upload; no live submission was performed.

README now documents automatic sibling selection, override and rejection rules,
default-build naming conflict and the exact serialized manifest size limit.
Unsigned EIP-712 guidance from the merged repair remains intact. No production
code regression required a further change.

Remaining limitations: RPC and HTTP behavior was mocked, not tested against live
Sepolia, IPFS or Arweave. Live deployment identity, funded signing, transaction
mining and hosting availability remain unverified. Python 3.11 itself was not
tested. The suites each emitted one third-party websockets legacy deprecation
warning. No failing product checks or known new defects remain.

## Historical acceptance (before Episode 3)


# modelhub-cli acceptance (target "harden")

Environment: Python 3.12, fresh virtualenv under test/scratch (`pip install -e '.[test]'`), offline tests.

## Commands and counts

- `python -m pytest -q` (full suite, offline, mocked RPC/ABI/HTTP): **537 passed, 0 failed** (1 third-party DeprecationWarning from websockets).
- `python -m pytest -q tests/test_integration.py`: **7 passed, 0 failed**.
- `python -m pytest -q tests/test_commit.py`: **11 passed, 0 failed**.
- `python -m build --wheel --no-isolation`: built `modelhub_cli-0.1.0-py3-none-any.whl`; installed into a second clean venv.
- Installed `modelhub` console script, end to end (exit codes):
  - `manifest build m --out man.json --slug acme/e2e-model` -> 0
  - `manifest verify man.json m` -> 0 (ok, no mismatches)
  - `pin man.json --provider dry-run --readme m/README.md` -> 0, returns `manifestCID`
  - `repo create --relation BASE` and `--relation FINETUNE --base-repo-id 0x..` preview -> 0
  - `commit push` direct preview -> 0
  - `attest submit` preview -> 0; `benchmark submit` preview -> 0
  - `commit push --via-eip712` preview and `staking status`, with a fake client injected into the installed wheel -> 0, 0; `signed: false`; staking warning printed (REL-01, same-commit voting, SS-02, SS-06)
- Guard attempts (all refused):
  - `staking stake ... --send` without `--force-v1-staking` -> exit 1, freeze warning
  - `MODELHUB_CHAIN_ID=1 modelhub repo create ...` -> exit 1, "only supports Sepolia chain ID 11155111"
  - a node reporting chain ID 1 under `--send` -> ChainError before any signing/broadcast (test)
  - preview/dry-run writes on ChainClient never call `send_raw_transaction` (test)

## Repair made

- `commit push --via-eip712 --dry-run` signed the PushCommit and printed the signature (and passed it to the RPC
  through `eth_call`), so a relayable authorization came out without `--send`. Now only `--send` signs; dry-run
  checks `hashPushCommit` on chain and returns unsigned typed data. Regression tests are in
  tests/test_commit.py and tests/test_integration.py.

## Unverified

- Nothing was run against live Sepolia: runtime-code hashes, the domain check and real broadcasts are tested only through mocks.
- IPFS/Arweave uploads were not exercised live (dry-run provider only).
- `--via-eip712 --dry-run` no longer simulates `pushCommitBySig` (no signature exists to simulate with).
