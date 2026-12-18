# modelhub-cli

Python 3.11+ CLI for the non-KYC AI model hub on Ethereum Sepolia
(chain ID **11155111**), using the published **26d45bc** ABIs.

## Install and run

From the checkout:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
modelhub --version
modelhub --help
```

`modelhub`, `modelhub-cli`, and `python -m modelhub_cli` use the same dispatcher.
Put options after the command leaf, for example `modelhub repo create --help`.
Option abbreviations are rejected. Handlers print an indented JSON object to
stdout; warnings and errors go to stderr. Exit status is 0 for success, 1 for
`"ok": false` or a handled operational error, and 2 for invalid command syntax.
Help and version exit 0. Expected errors have no traceback; diagnostics redact
configured private keys, IPFS tokens, and raw 32-byte hexadecimal values.

## Preview, dry-run, and send

Write commands default to **preview**: nothing is signed, broadcast, or uploaded.
Direct transaction previews encode calldata offline. EIP-712 preview and adapter
validation can require RPC reads; preview does not mean every command is offline.
`manifest build` writes its local output file, and `manifest verify` works offline.

- For direct transactions, `--dry-run` simulates the write and estimates gas
  without broadcasting. Supply an RPC URL and public sender. For EIP-712
  commits, a public `--sender` and RPC access suffice for unsigned checks.
  No private key is needed and no gas estimate is produced.
- `--send` allows signing and broadcasting a transaction, or uploading a pin
  bundle. Chain sends need a funded Sepolia account configured through
  `MODELHUB_PRIVATE_KEY`. There is no private-key command-line option.
- These flags are mutually exclusive. For pinning, preview and `--dry-run`
  both avoid uploads. The `dry-run` provider never uploads, even with `--send`.

Review previews before opting into sends. No example below broadcasts unless it
explicitly includes `--send`. Shell variables in examples refer to your own
addresses, IDs, hashes, URIs, and service endpoints; obtain them from your
configuration, chain reads, or command results. They are not sample deployment
values or generated credentials.

## Build and verify a manifest

```sh
modelhub manifest build ./model --slug lab/model-one --out manifest.json
modelhub manifest verify manifest.json ./model
```

The `modelhub.manifest/1` JSON includes repository metadata, links, hardware,
builds or quantizations, and indexed shards with relative paths, byte counts,
and SHA-256 checksums. Root files form the `default` build; each immediate
subdirectory forms another build, including its nested files. Root files together
with a nonempty `default/` subdirectory are rejected as a naming conflict. Verification
reports missing, unexpected, size-mismatched, and checksum-mismatched shards.
Symlinks and path escapes are rejected.

For richer metadata, place `modelhub.json` inside `./model`, or pass
`--meta ./model-metadata.json`. For example, with actual model files under
`./model/q4/` and `./model/fp16/`:

```json
{
  "repo": {"slug": "lab/model-one", "name": "Model One", "relation": "BASE"},
  "links": {},
  "hardware": {"ramGiB": 32, "vramGiB": 16},
  "quantizations": {"q4": {}, "fp16": {}}
}
```

Set hardware values to the model's real requirements and add your repository,
model-card, or download URLs to `links`. Use either `builds` or `quantizations`,
not both. Each build definition can include `infoHashV1` (40 hexadecimal
characters) and/or `infoHashV2` (64 hexadecimal characters), copied from its
actual torrent. These optional values are validated but are not generated or
verified against torrents. Build definitions must match existing directories.

`--slug`, `--name`, `--description`, `--license`, `--relation`, and `--base`
override repository metadata. The metadata file and selected output manifest
are excluded from shard enumeration. Keep unrelated files outside the model
directory; other regular files are included.

## Pin a manifest and README

A regular, non-symlink `README.md` beside the manifest is included automatically.
Use `--readme PATH` to override it; the override must exist. Symlinks and
non-regular candidates are rejected. No parent directories are searched. Without
a sibling or override, only the manifest is bundled; model weights are never uploaded.

```sh
modelhub pin manifest.json --provider dry-run --readme ./model/README.md
modelhub pin manifest.json --provider ipfs --readme ./model/README.md \
  --ipfs-api "$IPFS_API" --dry-run
modelhub pin manifest.json --provider ipfs --readme ./model/README.md \
  --ipfs-api "$IPFS_API" --send
modelhub pin manifest.json --provider arweave --readme ./model/README.md \
  --arweave-wallet "$ARWEAVE_WALLET_PATH" --arweave-gateway "$ARWEAVE_GATEWAY" --send
```

The dry-run provider returns a local raw CIDv1 of the manifest bytes, which does
not imply availability and is not the IPFS directory CID. IPFS upload returns a
wrapped directory `manifestCID` containing `manifest.json` and the optional
`README.md`. Arweave publishes file transactions and a paths manifest, returning
the latter's transaction ID as `manifestCID`. IPFS/Arweave previews do not promise
an uploaded identifier. Arweave requires a funded RSA JWK wallet file; protect
that file and never commit it. The default Arweave gateway is `https://arweave.net`.

## Create a repository

```sh
modelhub repo create --slug lab/model-one --relation BASE
modelhub repo create --slug lab/model-one-q4 --relation QUANTIZED \
  --base-repo-id "$BASE_REPO_ID"
modelhub repo create --slug lab/model-one --relation BASE \
  --sender "$SENDER" --dry-run
```

Relations are `BASE`, `FINETUNE`, `QUANTIZED`, `ADAPTER`, and `MERGE`. BASE omits
`--base-repo-id`; each other relation requires one existing nonzero base
repository ID. Repository IDs are Keccak-256 of exact slug bytes, globally
unique within the selected registry. A preview's derived ID does not mean the
repository exists. The transaction sender becomes owner on successful creation.
Append `--send` instead of `--dry-run` when ready to submit.

## Push a commit

Use the created repository's ID, its current on-chain head as `PARENT_HASH`, and
the `manifestCID` from pinning. For a repository with no commits, the contract's
head is the zero bytes32 genesis sentinel; do not use that for an existing head.

```sh
modelhub commit push --repo-id "$REPO_ID" --parent-hash "$PARENT_HASH" \
  --manifest-cid "$MANIFEST_CID" --changelog-uri "$CHANGELOG_URI"
modelhub commit push --repo-id "$REPO_ID" --parent-hash "$PARENT_HASH" \
  --manifest-cid "$MANIFEST_CID" --send
modelhub commit push --repo-id "$REPO_ID" --parent-hash "$PARENT_HASH" \
  --manifest-cid "$MANIFEST_CID" --via-eip712 --sender "$SENDER" \
  --deadline-seconds 3600 --dry-run
```

Direct submission uses `pushCommit`. With `--via-eip712`, the CLI checks the
ModelRegistry v1 domain for Sepolia and the selected registry, then reads the
signer's nonce and role epoch at the same block. The deadline is that block's
timestamp plus `--deadline-seconds`. Omit the option for 3600 seconds. Explicit
values must be integers from 1 through 604800 inclusive. Zero is rejected.

Preview returns unsigned `typedData`. Both `--dry-run` and `--send` also check
that `headOf` matches the parent, `isRepoWriter` permits the signer, and
`hashPushCommit` matches the local digest at that block. Dry-run returns unsigned
`typedData` without simulating `pushCommitBySig`. Only `--send` signs and submits
that call. State can change after the checks, so refresh the parent before
submission. `--changelog-uri` defaults to empty.

## Submit attestations and benchmarks

```sh
modelhub attest submit --identity-registry "$IDENTITY_REGISTRY" \
  --agent-id "$AGENT_ID" --commit-hash "$COMMIT_HASH" \
  --schema "$SCHEMA_HASH" --claim-hash "$CLAIM_HASH" --claim-uri "$CLAIM_URI" \
  --sender "$SENDER"
modelhub benchmark submit --identity-registry "$IDENTITY_REGISTRY" \
  --reputation-registry "$REPUTATION_REGISTRY" --agent-id "$AGENT_ID" \
  --subject-agent-id "$SUBJECT_AGENT_ID" --commit-hash "$COMMIT_HASH" \
  --value "$BENCHMARK_VALUE" --value-decimals "$VALUE_DECIMALS" \
  --result-hash "$RESULT_HASH" --benchmark-tag "$BENCHMARK_TAG" \
  --result-uri "$RESULT_URI" --sender "$SENDER"
```

These target the ownerless, append-only AgentReputationAdapter. They require an
existing commit, contract identity registry, and sender authority over the
attesting agent. Benchmarks require a reputation registry linked to the same
identity registry. The subject must be a distinct agent, without a common owner
or sender authority over it. Document hashes and schema are caller-supplied
bytes32; no canonical document hashing convention is imposed. URI flags are
optional. Add `--dry-run` for simulation or `--send` for submission. Results
decode adapter events; its global benchmark ID differs from the reputation
registry's feedback index.

## Staking is frozen

**SecurityStaking v1 is held pending v2 fixes for REL-01, same-commit voting,
SS-02, and SS-06. Treat it as read-only by default.**

```sh
modelhub staking status
```

Status reads current owner, treasury, dispute resolver, linked registry, and
supported stablecoins with decimals and minimum stake at one block. It prints
the freeze warning on stderr and includes it in JSON. No role or token list is
inferred from constructor values.

Staking and challenge commands are blocked in every mode unless explicitly
acknowledged with `--force-v1-staking`. The acknowledgement does not select send
mode and does not fix v1. The following are previews only:

```sh
modelhub staking stake --commit-hash "$COMMIT_HASH" --token "$TOKEN" \
  --amount "$AMOUNT_IN_TOKEN_UNITS" --force-v1-staking
modelhub staking challenge --position-id "$POSITION_ID" \
  --commitment "$CHALLENGE_COMMITMENT" --force-v1-staking
```

Supply the actual supported token, position, and challenge commitment. Amounts
are integers in raw token units. There is no environment variable to bypass the
freeze. Only an additional explicit `--send` allows broadcasting these writes.

## Configuration and ABI overrides

CLI options override environment settings, which override pinned defaults.
There is no default RPC endpoint. Configure your own Sepolia RPC in
`MODELHUB_RPC_URL` or pass `--rpc-url` to a chain command.

| Environment variable | CLI option / purpose |
| --- | --- |
| `MODELHUB_RPC_URL` | `--rpc-url`; HTTP(S) or WS(S) RPC endpoint |
| `MODELHUB_SENDER` | `--sender`; public address for reads/simulation/typed-data preview |
| `MODELHUB_PRIVATE_KEY` | Signing key; environment only, must match a configured sender |
| `MODELHUB_CHAIN_ID` | Assertion only: must be 11155111; no alternate network override |
| `MODELHUB_MODEL_REGISTRY` | `--model-registry` |
| `MODELHUB_AGENT_REPUTATION_ADAPTER` | `--agent-reputation-adapter` |
| `MODELHUB_SECURITY_STAKING` | `--security-staking` |
| `MODELHUB_ABI_DIR` | `--abi-dir`; directory of pinned ABI JSON files |
| `MODELHUB_IPFS_API` | `--ipfs-api`; IPFS HTTP API base or add endpoint |
| `MODELHUB_IPFS_TOKEN` | Optional bearer token; environment only |
| `MODELHUB_ARWEAVE_WALLET` | `--arweave-wallet`; RSA JWK file path |
| `MODELHUB_ARWEAVE_GATEWAY` | `--arweave-gateway` |

The address variables also accept `MODELHUB_MODEL_REGISTRY_ADDRESS`,
`MODELHUB_AGENT_REPUTATION_ADAPTER_ADDRESS`, and
`MODELHUB_SECURITY_STAKING_ADDRESS`. If both spellings are set, they must agree.
Contract overrides must be distinct nonzero addresses with valid mixed-case
checksums when applicable. There is no environment setting that enables send.

| Contract | Pinned Sepolia address |
| --- | --- |
| ModelRegistry (ownerless, immutable) | `0x733e096be00cd6c20ef0ee06258f4bf48ff3324b` |
| AgentReputationAdapter (ownerless, append-only) | `0xfd79f7f9e45f8cdafa5950c000f3a83a83fac026` |
| SecurityStaking (frozen) | `0xbdff2623234cc113f38011cffd5b0eb2c42a5ad5` |

Runtime chain access checks chain ID, code, pinned runtime hashes, registry
links, and the registry signing domain as applicable. Offline previews do not
verify deployed code. Override deployments need independent verification;
pinned runtime hashes cannot authenticate arbitrary replacement deployments.

Bundled ABI files are from revision
`26d45bc689fe20edbc608eb0ce85fbf14816e75d`. An override directory must contain
`ModelRegistry.json`, `AgentReputationAdapter.json`, and `SecurityStaking.json`
for the commands you use. Each can be a raw ABI array or artifact with an `abi`
array. The loader checks the complete pinned interface and any supplied name
and revision metadata, without fetching replacements. See
[contract reference](docs/contracts.md) for source links, published checksums,
call signatures, and protocol rules.

```sh
modelhub repo create --slug lab/model-one --relation BASE --abi-dir "$ABI_DIR"
```

## Limits

Contract string limits count UTF-8 bytes, not displayed characters.

| Field | Limit |
| --- | --- |
| Slug | 3–96 lowercase ASCII bytes, full match `[a-z0-9][a-z0-9._/-]{1,94}[a-z0-9]` |
| `manifestCID` | 1–128 UTF-8 bytes |
| Changelog, claim, result URI | 0–256 UTF-8 bytes each |
| Benchmark tag | 1–64 UTF-8 bytes |
| Benchmark value | Signed int128; decimals 0–18 |
| Agent IDs | Unsigned uint256 |
| Repository/commit/schema/claim/result hashes | Exactly 32 bytes, `0x`-prefixed hexadecimal CLI input |
| Supported stablecoins | At most 32, enumerated at runtime |

Adjacent slug separators are allowed. A slug is not a safe filesystem path.
The contract bounds the manifest identifier, not the manifest file size or its
contents. Local manifest policy limits the exact written UTF-8 JSON (including indentation
and trailing newline), and input files on verification, to 16 MiB,
256 builds, 100,000 shards, and 64 fields each for links and hardware. Names,
licenses, and build names are limited to 256 bytes; descriptions and scalar
string metadata values to 8192; repository base text to 128; shard paths to
1024. SHA-256 verification checks local file contents, not model quality or
availability from a hosting service.

## Offline tests and dispatcher API

```sh
python -m pip install '.[test]'
PYTHONDONTWRITEBYTECODE=1 python -B -m pytest -p no:cacheprovider -q tests/test_cli.py
```

`build_parser(modules=None) -> argparse.ArgumentParser` imports and registers
`COMMAND_MODULES = ('manifest', 'pin', 'repo', 'commit', 'reputation', 'staking')`.
Pass an iterable of stand-in objects with `register(subparsers)` to replace all
module imports, including an empty iterable. Each command leaf installs
`handler(args) -> dict` with `set_defaults`. `main(argv=None) -> int` parses and
calls that handler once. `__main__` propagates its return code as process status.
Dispatcher unit tests use stand-ins, with no network or private-key fixtures.
