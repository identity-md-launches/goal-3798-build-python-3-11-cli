# ModelHub on Ethereum Sepolia

## Provenance and deployment checks

The published revision is [26d45bc689fe20edbc608eb0ce85fbf14816e75d](https://github.com/identity-md-launches/launch-3792-deploy-goal-s-three-contracts/commit/26d45bc689fe20edbc608eb0ce85fbf14816e75d) in identity-md-launches/launch-3792-deploy-goal-s-three-contracts. GitHub reports an unsigned commit. The evidence here establishes content and deployment correspondence, without authenticating a publisher signature.

The packaged arrays are byte-for-byte copies of the three Git blobs below. The corresponding contracts and shared specification carry SPDX MIT. No separate ABI license was found. Git blob IDs were checked against the pinned tree. All ABI and compiler metadata compact SHA-256 values match [`docs/release/manifest.json`](https://github.com/identity-md-launches/launch-3792-deploy-goal-s-three-contracts/blob/26d45bc689fe20edbc608eb0ce85fbf14816e75d/docs/release/manifest.json) (raw SHA-256 `4896339b9841135fb36e54cc1cb0fb1302fa9e1fcaa8860bbf5648d783b5eca8`). Its compact rule deletes spaces, tabs, CR and LF even inside strings. The shared [`src/interfaces/ModelHubSpec.sol`](https://github.com/identity-md-launches/launch-3792-deploy-goal-s-three-contracts/blob/26d45bc689fe20edbc608eb0ce85fbf14816e75d/src/interfaces/ModelHubSpec.sol) has raw SHA-256 `a682b5f2b13554ed35a7e6a4ac2fd973638af1f19d088b155aba9b33b865bc66`.

Blockscout reports the same [successful creation transaction](https://eth-sepolia.blockscout.com/tx/0x473672516380b8604433312a77e1cdf95fefef8fab65e6ee9e7f0ec69335bf5d) at block 12364805 for all three addresses. Blockscout marked each unverified, Sourcify v2 returned null matches and Etherscan source pages were inaccessible. The checks below are independent source matches using public explorer bytecode, subject to that data source. No explorer certification or live storage values are assumed.

The release manifest uses solc 0.8.38. The deployed runtime trailers identify **0.8.30**. To reproduce, collect the 39 distinct sources listed across the linked metadata files at this revision. Use solc 0.8.30+commit.73712a01 standard JSON with metadata settings excluding compilationTarget (optimizer 200, Cancun, bytecodeHash none, default non-IR pipeline and recorded remappings). Compare evm.bytecode.object with creation_bytecode excluding the trailing ABI constructor words. Compare evm.deployedBytecode.object with deployed_bytecode after zeroing only compiler immutableReferences. All three comparisons passed for both creation and runtime. The raw runtime hashes below include immutables and hash decoded bytes. Release runtime hashes describe compiler templates. Registry and adapter creation lengths differ from the release manifest by 12 and 15 bytes respectively. Both the rebuild and release metadata ABIs match the published entries after ignoring entry order and treating absent function outputs as empty.


### ModelRegistry

[`0x733e096be00cd6c20ef0ee06258f4bf48ff3324b`](https://eth-sepolia.blockscout.com/address/0x733e096be00cd6c20ef0ee06258f4bf48ff3324b) · [creation and runtime](https://eth-sepolia.blockscout.com/api/v2/smart-contracts/0x733e096be00cd6c20ef0ee06258f4bf48ff3324b) · [Sourcify](https://sourcify.dev/server/v2/contract/11155111/0x733e096be00cd6c20ef0ee06258f4bf48ff3324b?fields=all)

- [`src/ModelRegistry.sol`](https://github.com/identity-md-launches/launch-3792-deploy-goal-s-three-contracts/blob/26d45bc689fe20edbc608eb0ce85fbf14816e75d/src/ModelRegistry.sol) SHA-256 `2507273f5815280d69356c616a3e65824aadbb3d305a15df1cf781e18ca4a2c8`
- [`abi/ModelRegistry.json`](https://github.com/identity-md-launches/launch-3792-deploy-goal-s-three-contracts/blob/26d45bc689fe20edbc608eb0ce85fbf14816e75d/abi/ModelRegistry.json) SHA-256 `abd4a4bc3fec791c6230877c01e99605e0ae51de211f05724279f2ec05e97481`
- [`docs/release/metadata/ModelRegistry.json`](https://github.com/identity-md-launches/launch-3792-deploy-goal-s-three-contracts/blob/26d45bc689fe20edbc608eb0ce85fbf14816e75d/docs/release/metadata/ModelRegistry.json) SHA-256 `66043d85effdee97971e4409d88612964e6a36dee7f0198d32e116aadb8a1527`
- Creation 10681 bytes excluding arguments, runtime 10176 bytes, runtime SHA-256 `de7c6aafa0e1a4d4c76bfe3baee2977f72cbd354326d6a1e4f8959a207373f02`

No constructor arguments. The runtime contains the registry address and chain ID as immutables. No global owner or upgrade entry point appears in this implementation.

### SecurityStaking

[`0xbdff2623234cc113f38011cffd5b0eb2c42a5ad5`](https://eth-sepolia.blockscout.com/address/0xbdff2623234cc113f38011cffd5b0eb2c42a5ad5) · [creation and runtime](https://eth-sepolia.blockscout.com/api/v2/smart-contracts/0xbdff2623234cc113f38011cffd5b0eb2c42a5ad5) · [Sourcify](https://sourcify.dev/server/v2/contract/11155111/0xbdff2623234cc113f38011cffd5b0eb2c42a5ad5?fields=all)

- [`src/SecurityStaking.sol`](https://github.com/identity-md-launches/launch-3792-deploy-goal-s-three-contracts/blob/26d45bc689fe20edbc608eb0ce85fbf14816e75d/src/SecurityStaking.sol) SHA-256 `9fff34b04fcd5286a69cb49d1652b35d865dac718c2a9127f7e97aad97f33fba`
- [`abi/SecurityStaking.json`](https://github.com/identity-md-launches/launch-3792-deploy-goal-s-three-contracts/blob/26d45bc689fe20edbc608eb0ce85fbf14816e75d/abi/SecurityStaking.json) SHA-256 `d2f0c7273f4802dfd99d1c5e55d3007b2a1be886f2c1035aa06a1e705e669be8`
- [`docs/release/metadata/SecurityStaking.json`](https://github.com/identity-md-launches/launch-3792-deploy-goal-s-three-contracts/blob/26d45bc689fe20edbc608eb0ce85fbf14816e75d/docs/release/metadata/SecurityStaking.json) SHA-256 `571d0b4c29250a781e8672bc383232eceac6b4fad6efc8afde329ff2f549e519`
- Creation 21951 bytes excluding arguments, runtime 20933 bytes, runtime SHA-256 `f19798c08bff373de124cbb0bc35b2f9a4f79e1c2b979742c718873e9e64faaa`

Constructor initialOwner and initialTreasury both decode to `0xf8ad3f88b0e0d177aa8c5e6be1e13410fd41cdc7`. The third word modelRegistry_ and runtime immutable match ModelRegistry. Read current roles from chain.

### AgentReputationAdapter

[`0xfd79f7f9e45f8cdafa5950c000f3a83a83fac026`](https://eth-sepolia.blockscout.com/address/0xfd79f7f9e45f8cdafa5950c000f3a83a83fac026) · [creation and runtime](https://eth-sepolia.blockscout.com/api/v2/smart-contracts/0xfd79f7f9e45f8cdafa5950c000f3a83a83fac026) · [Sourcify](https://sourcify.dev/server/v2/contract/11155111/0xfd79f7f9e45f8cdafa5950c000f3a83a83fac026?fields=all)

- [`src/AgentReputationAdapter.sol`](https://github.com/identity-md-launches/launch-3792-deploy-goal-s-three-contracts/blob/26d45bc689fe20edbc608eb0ce85fbf14816e75d/src/AgentReputationAdapter.sol) SHA-256 `9b76ad1f13d65f6ecfa30dfbe44eae7b05b8bc79fe653c6dbad0cf9b2c4d47c6`
- [`abi/AgentReputationAdapter.json`](https://github.com/identity-md-launches/launch-3792-deploy-goal-s-three-contracts/blob/26d45bc689fe20edbc608eb0ce85fbf14816e75d/abi/AgentReputationAdapter.json) SHA-256 `a330c2e492b3289a882d3574c3e6111aad142b3e1bf75fefeccbe9fc8a81b162`
- [`docs/release/metadata/AgentReputationAdapter.json`](https://github.com/identity-md-launches/launch-3792-deploy-goal-s-three-contracts/blob/26d45bc689fe20edbc608eb0ce85fbf14816e75d/docs/release/metadata/AgentReputationAdapter.json) SHA-256 `c7444f27bebceec85e666c5a29136c5a44b05d685bd6e7a0bb9a13ba49f069d6`
- Creation 8274 bytes excluding arguments, runtime 8093 bytes, runtime SHA-256 `271eaf82e2626458df5ad444ec37805f6037dfbf5f1cf8ec0bcc0c056b482097`

The only constructor argument modelRegistry_ and the runtime immutable match ModelRegistry. The adapter has no owner and its records are append-only.

## Python integration

Use `from modelhub_cli.abi import load_abi`. Call `load_abi("ModelRegistry")` for a fresh list of dictionaries. Include `abis/26d45bc/*.json` as package data under modelhub_cli in the wheel. An explicit `abi_dir` string or Path selects only that directory. Copy the linked raw ABI files into it as `ModelRegistry.json`, `AgentReputationAdapter.json` and `SecurityStaking.json`. Check the raw SHA-256 values above before use. Only the requested file is opened.

An artifact may wrap the complete array in `abi`. Optional contractName/name and revision/commit fields at top level or in metadata must agree with the requested name and at least seven hex digits of the pinned commit. Interfaces are checked in full, including names, events, errors, tuples and output order. JSON formatting, top-level entry order and compiler internalType annotations are ignored. Missing files raise FileNotFoundError, other read failures OSError and invalid content or unknown names ValueError. No network access or address validation occurs in the loader.

At runtime require chain ID 11155111, check code at the effective addresses and compare decoded runtime SHA-256 for pinned deployments. Verify both modelRegistry() links and the effective signing domain. Overrides need independent verification since immutables can change.

## Repository and commit rules

- A slug is 3–96 ASCII bytes. Require full match of `[a-z0-9][a-z0-9._/-]{1,94}[a-z0-9]`. Adjacent separators are allowed. Never treat a slug as a safe path. repoId is Ethereum Keccak-256 of the exact slug bytes, globally unique within the registry. Check repoExists separately from repoIdOf.
- createRepo takes slug, baseRepoId, relation in that order. BASE = 0 requires the all-zero bytes32 sentinel. FINETUNE = 1, QUANTIZED = 2, ADAPTER = 3 and MERGE = 4 each require one existing nonzero base. The sender becomes repository owner.
- Owner or maintainer can push. Use headOf for parentHash (zero bytes32 at genesis) and commitCount for the next zero-based uint64 index. manifestCID must be 1–128 UTF-8 bytes and changelogURI 0–256 bytes, default empty. The contract checks lengths, without validating content or limiting actual manifest file size.
- For both hashes below let K mean Ethereum Keccak-256, with strings encoded as UTF-8. Compute K(abi.encode(K(exact type string), fields in declared order)), replacing each dynamic string field with its bytes32 K digest, including the empty string. Use standard ABI words, without packed encoding. ModelCommit gives the commit ID directly, with actual chain ID and registry address. Check computeCommitHash before push and CommitPushed in the receipt. PushCommit gives the signing struct hash.

```text
ModelCommit(uint256 chainId,address registry,bytes32 repoId,bytes32 parentHash,uint64 index,string manifestCID,string changelogURI)
PushCommit(bytes32 repoId,bytes32 parentHash,string manifestCID,string changelogURI,address signer,uint256 nonce,uint256 deadline,uint64 roleEpoch)
EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)
```

Use eip712Domain() to verify name `ModelRegistry`, version `1`, chainId 11155111 and verifyingContract equal to the selected registry. Omit salt and extensions from signing. Check DOMAIN_SEPARATOR() against the domain hash computed by the same struct rule. Sign K(0x1901 concatenated with domain separator and PushCommit struct hash), without a personal-message prefix. Typed-data encoders receive original strings. hashPushCommit returns the final digest.

Read nonces(repoId, signer) and roleEpoch(repoId) at a consistent block with headOf and isRepoWriter. The signer is the author, the relayer can differ. The nonce starts at zero and advances on successful signed pushes or signer invalidateNonce, while direct pushes only change history and head. Epoch starts at one and advances on ownership acceptance or any setMaintainer call. Choose deadline in Unix seconds using latest block timestamp and a bounded validity period. Expiry occurs when block.timestamp exceeds deadline. No stored deadline getter exists. Refresh before submission. Only signer, deadline and signature follow the four direct arguments on wire. SignatureChecker supports EOAs and ERC-1271.

## Adapter

Require an existing commit and a contract identityRegistry. Check isAgentAuthority for the sender (ERC-721 owner, approved address, operator or agent wallet). agentId and subjectAgentId belong to that identity namespace. schema, claimHash and resultHash are caller-supplied bytes32 values. These functions prescribe no canonical document hashing convention. claimURI and resultURI each allow 0–256 UTF-8 bytes.

For submitBenchmark pass one ordered tuple. Use signed int128 value, valueDecimals 0–18 and benchmarkTag 1–64 bytes. The reputation contract must report the same identity registry. Reject identical agents, common owners or caller authority over the subject. Feedback uses tag1 `model-benchmark`, tag2 benchmarkTag and a 32-byte hex commit endpoint. The adapter checks the subject's reputation index for the adapter increased by one. This uint64 feedbackIndex differs from the adapter's own zero-based global benchmarkId. attestationId is also zero-based. Decode AttestationRecorded and BenchmarkRecorded for transaction results.

## Staking status

**Frozen by default pending v2 fixes for REL-01, same-commit voting, SS-02 and SS-06.** Show this warning in status. Block staking and challenge writes unless the caller explicitly supplies `--force-v1-staking`. This is CLI policy, independent of on-chain permissions.

Read owner(), treasury(), disputeResolver() and modelRegistry() at the same block. Enumerate supportedStablecoinAt(index) from zero up to but excluding supportedStablecoinCount() (maximum 32). Check isSupportedStablecoin(token), stablecoinDecimals(token) and optionally minStakeFor(token) in token units. Do not infer the current list from constructor values.

## Canonical call reference

Each row gives the selector signature followed by named inputs and returns in ABI order. Parentheses inside a parameter denote one tuple. The staking table covers status reads only.

### ModelRegistry calls

| Canonical signature | Inputs | Returns |
|---|---|---|
| `DOMAIN_SEPARATOR()` | `()` | `(bytes32)` |
| `MAX_PAGE_SIZE()` | `()` | `(uint256)` |
| `acceptRepoOwnership(bytes32)` | `(bytes32 repoId)` | `()` |
| `commitCount(bytes32)` | `(bytes32 repoId)` | `(uint256)` |
| `commitExists(bytes32)` | `(bytes32 commitHash)` | `(bool)` |
| `commitHashAt(bytes32,uint256)` | `(bytes32 repoId,uint256 index)` | `(bytes32)` |
| `commitHashesPage(bytes32,uint256,uint256)` | `(bytes32 repoId,uint256 offset,uint256 limit)` | `(bytes32[])` |
| `computeCommitHash(bytes32,bytes32,string,string)` | `(bytes32 repoId,bytes32 parentHash,string manifestCID,string changelogURI)` | `(bytes32)` |
| `createRepo(string,bytes32,uint8)` | `(string slug,bytes32 baseRepoId,uint8 relation)` | `(bytes32 repoId)` |
| `derivativeAt(bytes32,uint256)` | `(bytes32 repoId,uint256 index)` | `(bytes32)` |
| `derivativeCount(bytes32)` | `(bytes32 repoId)` | `(uint256)` |
| `derivativesPage(bytes32,uint256,uint256)` | `(bytes32 repoId,uint256 offset,uint256 limit)` | `(bytes32[])` |
| `eip712Domain()` | `()` | `(bytes1 fields,string name,string version,uint256 chainId,address verifyingContract,bytes32 salt,uint256[] extensions)` |
| `getCommit(bytes32)` | `(bytes32 commitHash)` | `((bytes32 commitHash,bytes32 parentHash,bytes32 repoId,uint64 index,uint64 timestamp,address author,string manifestCID,string changelogURI))` |
| `getRepo(bytes32)` | `(bytes32 repoId)` | `((address owner,address pendingOwner,address maintainer,uint64 roleEpoch,uint64 createdAt,uint64 commitCount,uint8 relation,bytes32 baseRepoId,bytes32 headCommitHash))` |
| `hashPushCommit(bytes32,bytes32,string,string,address,uint256)` | `(bytes32 repoId,bytes32 parentHash,string manifestCID,string changelogURI,address signer,uint256 deadline)` | `(bytes32)` |
| `headOf(bytes32)` | `(bytes32 repoId)` | `(bytes32)` |
| `invalidateNonce(bytes32)` | `(bytes32 repoId)` | `(uint256 newNonce)` |
| `isRepoWriter(bytes32,address)` | `(bytes32 repoId,address account)` | `(bool)` |
| `nonces(bytes32,address)` | `(bytes32 repoId,address signer)` | `(uint256)` |
| `pushCommit(bytes32,bytes32,string,string)` | `(bytes32 repoId,bytes32 parentHash,string manifestCID,string changelogURI)` | `(bytes32 commitHash)` |
| `pushCommitBySig(bytes32,bytes32,string,string,address,uint256,bytes)` | `(bytes32 repoId,bytes32 parentHash,string manifestCID,string changelogURI,address signer,uint256 deadline,bytes signature)` | `(bytes32 commitHash)` |
| `repoCount()` | `()` | `(uint256)` |
| `repoExists(bytes32)` | `(bytes32 repoId)` | `(bool)` |
| `repoIdAt(uint256)` | `(uint256 index)` | `(bytes32)` |
| `repoIdOf(string)` | `(string slug)` | `(bytes32)` |
| `repoIdsPage(uint256,uint256)` | `(uint256 offset,uint256 limit)` | `(bytes32[])` |
| `repoOfCommit(bytes32)` | `(bytes32 commitHash)` | `(bytes32)` |
| `roleEpoch(bytes32)` | `(bytes32 repoId)` | `(uint64)` |
| `setMaintainer(bytes32,address)` | `(bytes32 repoId,address maintainer)` | `()` |
| `slugOf(bytes32)` | `(bytes32 repoId)` | `(string)` |
| `transferRepoOwnership(bytes32,address)` | `(bytes32 repoId,address newOwner)` | `()` |

### AgentReputationAdapter calls

| Canonical signature | Inputs | Returns |
|---|---|---|
| `attest(address,uint256,bytes32,bytes32,bytes32,string)` | `(address identityRegistry,uint256 agentId,bytes32 commitHash,bytes32 schema,bytes32 claimHash,string claimURI)` | `(uint256 attestationId)` |
| `attestationCount()` | `()` | `(uint256)` |
| `attestationCountOf(bytes32)` | `(bytes32 commitHash)` | `(uint256)` |
| `attestationIdAt(bytes32,uint256)` | `(bytes32 commitHash,uint256 index)` | `(uint256)` |
| `benchmarkCount()` | `()` | `(uint256)` |
| `benchmarkCountOf(bytes32)` | `(bytes32 commitHash)` | `(uint256)` |
| `benchmarkIdAt(bytes32,uint256)` | `(bytes32 commitHash,uint256 index)` | `(uint256)` |
| `getAttestation(uint256)` | `(uint256 attestationId)` | `((address identityRegistry,uint256 agentId,address attester,bytes32 commitHash,bytes32 schema,bytes32 claimHash,uint64 timestamp,string claimURI))` |
| `getBenchmark(uint256)` | `(uint256 benchmarkId)` | `((address identityRegistry,address reputationRegistry,uint256 agentId,uint256 subjectAgentId,address attester,bytes32 commitHash,int128 value,uint8 valueDecimals,uint64 feedbackIndex,uint64 timestamp,bytes32 resultHash,string benchmarkTag,string resultURI))` |
| `isAgentAuthority(address,uint256,address)` | `(address identityRegistry,uint256 agentId,address account)` | `(bool)` |
| `modelRegistry()` | `()` | `(address)` |
| `submitBenchmark((address,address,uint256,uint256,bytes32,int128,uint8,bytes32,string,string))` | `((address identityRegistry,address reputationRegistry,uint256 agentId,uint256 subjectAgentId,bytes32 commitHash,int128 value,uint8 valueDecimals,bytes32 resultHash,string benchmarkTag,string resultURI) input)` | `(uint256 benchmarkId,uint64 feedbackIndex)` |

### SecurityStaking calls

| Canonical signature | Inputs | Returns |
|---|---|---|
| `disputeResolver()` | `()` | `(address)` |
| `isSupportedStablecoin(address)` | `(address token)` | `(bool)` |
| `minStakeFor(address)` | `(address token)` | `(uint256)` |
| `modelRegistry()` | `()` | `(address)` |
| `owner()` | `()` | `(address)` |
| `stablecoinDecimals(address)` | `(address token)` | `(uint8)` |
| `supportedStablecoinAt(uint256)` | `(uint256 index)` | `(address)` |
| `supportedStablecoinCount()` | `()` | `(uint256)` |
| `treasury()` | `()` | `(address)` |
