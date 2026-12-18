RESULT: PASS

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
