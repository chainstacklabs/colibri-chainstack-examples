# Colibri with a Chainstack node: notes for coding agents

Use this file when you add Colibri verification to an app, or change this repo. Facts here were tested with `colibri-stateless` 3.2.5 (Python) against an Ethereum Mainnet Chainstack Global Node on Dec 24 and 30, 2026 (earlier with 3.2.1 and 3.2.4, from Nov 30), or read from the package source. Times are from a client where one plain request to the node, on a new connection, took about 130 ms. Colibri opens a new `aiohttp` session for each request, and each sequential request adds about that much. Items marked *(untested)* weren't run. The scripts in `src/` are working references; read the one closest to the task before writing code.

| Task | Reference |
|---|---|
| Client setup, verified balance and logs | `src/verify.py` |
| `eth_call`, reverts, `colibri_simulateTransaction`, `web3_sha3`, ENS through the Universal Resolver, price feed age | `src/contracts.py` |
| Prover modes, `start_light_client`, saved sync state, parallel calls | `src/modes.py` |
| `create_proof` / `verify_proof` | `src/proofs.py` |
| Deposit watcher: `finalized`, complete logs, retries, telling a rejected proof from a server that didn't answer | `src/watch.py` |
| What each tampered response does to Colibri | `src/tamper.py` |

## Rules for any integration

1. **Pin `colibri-stateless>=3.2.5` and keep the auth token out of logs.** A Chainstack endpoint URL carries the token in its path, and earlier versions print full URLs when a request fails ([issue #433](https://github.com/corpus-core/colibri-stateless/issues/433)). From 3.2.5, the client logs only the scheme and host, through the `colibri.client` logger, and scrubs the token from the server's response text (tested with refused, timed-out, HTTP 500 and basic-auth endpoints). One gap: a JSON-RPC error message is passed on as the server wrote it, so a server that quotes the URL in its own error would expose the token. Never log endpoint URLs yourself; `aiohttp` puts the full URL in its connection timeout errors. If a token reaches a log, tell the user to rotate the node credentials.
2. **Never use `ProverMode.PROXY` with a Chainstack URL.** It puts `eth_rpcs` and `beacon_apis`, token included, in every request to Corpus Core's prover.
3. **Point Colibri at the user's node.** Always set `eth_rpcs`; left out, Colibri uses Corpus Core's and public endpoints. For `LOCAL`, also set `beacon_apis` and `provers=[]`: while any prover is configured, every Beacon Chain request goes to the prover, not to `beacon_apis`. Use the node's Beacon Chain endpoint for `beacon_apis`: some nodes serve it on the HTTPS endpoint, others list a separate `beacon_endpoint` (shown in the console and in the Platform API node details). The scripts read an optional `CHAINSTACK_BEACON_ENDPOINT` for that case. `LOCAL` needs that endpoint to return `light_client/updates` as SSZ when asked (`Accept: application/octet-stream`), as the Beacon API spec allows; an endpoint that answers in JSON breaks the sync at the next period with `invalid length causes overflow or exceeds bounds!`.
4. **Set `logs_completeness=True`** when the app needs every event, not only real ones (deposits, transfers, audits). Without it, a node can drop a log from `eth_getLogs` and Colibri won't notice. With it, Colibri skips `eth_getLogs` and rebuilds the list from each block's receipts, for about the same number of requests: ~4 per block in `LOCAL` (41 for a 10-block range, 42 without completeness), however many logs match. A 10-block range took 1.3 s, and 0.9 s without completeness. Tested with single-address filters: one topic, and three topics with a wildcard (`[Transfer, null, to]`), which returned the same 11 logs over 10 blocks as a plain `eth_getLogs`.
5. **Treat any `ColibriError` as "not verified".** Never fall back to the unverified answer.
6. **Don't credit on `latest`.** A verified block can still be reorged out. For deposits, read at `finalized` or a fixed depth behind the head, within the node's [`eth_getProof` window](https://docs.chainstack.com/docs/limits?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples#evm-eth_getproof-history-limits).

## Client settings

```python
Colibri(
    chain_id=1,
    prover_mode=ProverMode.HYBRID,  # or LOCAL with provers=[]; see "Modes"
    eth_rpcs=[ENDPOINT],
    beacon_apis=[BEACON],
    logs_completeness=True,         # only if the app reads event lists
    storage=DefaultStorage(dir),    # optional: where sync state is saved
)
```

- Create one client per process and reuse it. Storage is global to the process: each new `Colibri()` registers its own, so the last one created wins, and one created without `storage=` switches back to the default folder. Several processes sharing one state folder is *(untested)*.
- `rpc(method, params)` is async and returns the JSON-RPC `result` in the standard shape (hex strings, dicts, lists).
- Run independent calls with `asyncio.gather`: in `LOCAL` mode, 6 balances take 0.5 s together and 3 s one by one (30 requests either way).
- Sync state defaults to `colibri_states` in the system temp folder, or `C4_STATES_DIR`. `MemoryStorage()` keeps nothing between runs.
- The first call on an empty sync state took 0.5–0.7 s in both modes, and up to 3 s in `HYBRID` and 15 s in `LOCAL` in earlier runs.
- In `LOCAL`, that first call can fail with `All servers failed for request: eth/v1/beacon/light_client/bootstrap/0x…`. Some beacon nodes, Lighthouse for example, return 404 for a checkpoint whose epoch started with an empty slot (15 of the 600 epochs up to Dec 30, 2026). Retrying at once doesn't help: wait for the next checkpoint, about 10 minutes, or keep a saved sync state, which skips this request. `MemoryStorage()` makes the request on every start.
- The scripts read a few blocks behind the head so that several calls see the same block; `latest` works too.
- From 3.2.5, Colibri fetches the fork schedule (`/eth/v1/config/fork_schedule`) on the first call and again when its saved copy is 24 hours old: one more Beacon Chain request. In `HYBRID` that request goes to the provers, which answer HTTP 405. Colibri then uses its built-in schedule and retries on the next call after 60 seconds, so a long-running client logs one warning per prover, plus a `fork_schedule_cache` warning, up to once a minute. Verified calls still work. The built-in schedule in 3.2.5 has no Ethereum Mainnet date for the next fork: Gloas, the consensus part of Glamsterdam, at epoch 505,600 (Jan 26, 2027, 14:40:23 UTC). A `HYBRID` client can't learn it, so move to a Colibri release that has it before that date. With a schedule that doesn't match the chain, Colibri rejects honest blocks, for example with `invalid gindex for cl proof!` (tested with an edited schedule). A `LOCAL` client reads the date from the node's Beacon Chain endpoint, so check that the endpoint lists epoch 505600. After the fork, `LOCAL` also fetches blocks with `debug_getRawBlock` from the execution endpoint (seen on Sepolia, which already runs Gloas).
- Colibri resolves the `finalized` tag from the Beacon Chain endpoint (`/eth/v1/beacon/light_client/finality_update`) and then asks the execution endpoint for that block by number.

## Modes

| Mode | Use when | Cost and dependencies |
|---|---|---|
| `HYBRID` | Lowest latency; blocks, receipts and logs from before the current sync committee period (~27 h). | Balance 0.1 s (1 request to the node), `eth_call` 0.3–0.4 s (5 requests). Every Beacon Chain request goes to Corpus Core's prover, so its outage stops verified reads; `beacon_apis` is not a fallback. Colibri still checks the sync committee's signatures on every header. In our runs, balance and `eth_call` requests went only to the node. |
| `LOCAL` | The node must be the only data source, including long-running processes: it fetches each new sync committee from the node's `light_client/updates` (tested: a run pinned 5 periods back, ~5.7 days, caught up and returned a verified balance in 1.3 s). | Balance 0.4–0.5 s (3–5 sequential requests), `eth_call` 0.6–0.9 s (7 requests). |
| `LIGHT_CLIENT` | Same as `HYBRID` for `rpc()`. | |

`await client.start_light_client()` (any mode; it's async) calls `eth_getBlockHeader("latest")` every 12 s, so calls on a new block don't wait for the header. It swallows its own errors, so a failing poller is silent; your calls still report failures. Stop it with `client.stop_light_client()`.

Account state (`eth_getBalance`, `eth_call`, storage) is limited by the node's `eth_getProof` window in every mode.

## Method support

`client.get_method_support(method)` returns a `MethodType` (`from colibri import MethodType`): `PROOFABLE`, `LOCAL`, `UNPROOFABLE`, `NOT_SUPPORTED` or `UNDEFINED`. Treat anything but `PROOFABLE` and `LOCAL` as unverified.

- **Verified (`PROOFABLE`):** `eth_blockNumber`, blocks and block headers, transactions, receipts, `eth_getBlockReceipts`, `eth_getLogs`, `eth_getBalance`, `eth_getCode`, `eth_getStorageAt`, `eth_getTransactionCount`, `eth_getProof`, `eth_call`, `eth_maxPriorityFeePerGas`, `eth_blobBaseFee`, `colibri_simulateTransaction`.
- **Answered locally (`LOCAL`):** `eth_chainId`, `web3_sha3`, `colibri_decodeTransaction`.
- **Not verified (`UNPROOFABLE`):** `eth_gasPrice`, `eth_feeHistory`, `eth_estimateGas`, `eth_sendRawTransaction`, `eth_createAccessList`, transaction counts by block. They pass through to the node unchecked.
- **`UNDEFINED`:** for example `eth_sign`, `eth_syncing`.
- **Reported `PROOFABLE` but broken:** filters (`eth_newFilter`, `eth_getFilterChanges`) fail with `Unsupported method`; poll `eth_getLogs`. `eth_subscribe` *(untested)*. The `safe` tag fails with `safe block requires a Lodestar state proof`; use a number, `latest` or `finalized`.

## Errors

- `rpc()` raises a plain `ColibriError` for every failure; tell them apart by message.
  - `All servers failed for request: ...`: a server didn't answer within the fixed 30 s timeout or returned an HTTP error. In `HYBRID` that server can be Corpus Core's prover. Retry. Check for this message before the next one: it ends with the request's path, and paths such as `eth/v1/beacon/blocks/<slot>/root` contain the same words as a rejected proof.
  - `Error when calling eth-rpc for <method> (params: ...) : <node's error>`: the node returned a JSON-RPC error, such as `distance to target block exceeds maximum proof window` for a block outside the `eth_getProof` window. Unverified; retry or report it, but don't treat it as tampering, even though it can contain `proof`. Check for it before the next one, too.
  - A message about a proof, a root, a mismatch or a signature, such as `invalid account proof on execution layer!`, `invalid full-receipts proof, receiptsRoot mismatch!`, `log does not match the filter of the request` or `invalid checkpoint signatures!`: the node's data failed verification. Alert on these.
  - Anything else: unverified. Matching words is a heuristic, and a few verification failures use none of them (`invalid light client finality update`), so make sure a message it misses still stops the app without a result, as `verified()` does.
  - `verified()` in `src/watch.py` shows this split: stop and alert on a rejected proof, retry the rest, never return an unverified result.
- `RevertError` (a `ColibriError`, importable from `colibri`): the call reverted, and the revert is verified. `error.data` holds the ABI-encoded reason (`Error(string)` selector `0x08c379a0`); see `revert_reason()` in `src/contracts.py`.
- `verify_proof` raises `VerificationError` (import it from `colibri.types`) or `RevertError`.

## Known bugs and workarounds (3.2.5)

- `eth_call` on `"latest"` fails with `cannot verify freshness of latest block without block context` until the client has synced through another call. Call `eth_blockNumber` first.
- In `HYBRID`, a first call for a block from an earlier sync committee period fails on an empty sync state, with `the last sync state is higher than the required period, but we cannot sync backwards` or `Invalid selector for union`. Call `eth_blockNumber` first here too; after that, blocks, receipts and logs up to 3,000,000 blocks back verified.
- `colibri_simulateTransaction` adds an EIP-7708 ETH-transfer log from `0xff…fe` that Ethereum Mainnet emits only from Glamsterdam (Jan 26, 2027); until then, ignore it when comparing with real receipts. Its gas used matches the node's trace. Its logs are decoded only for contracts Colibri knows; for others, use `log["raw"]`.

## Proofs

- `create_proof(method, params)` returns bytes; `verify_proof(proof, method, params)` returns the result or raises. A proof is bound to its method and params. A balance proof is ~5 KB.
- The verifier needs no execution-layer endpoint (`eth_rpcs=[]`), but it still needs a Beacon Chain API and a checkpoint source to sync the signing committee.
- For `eth_call` proofs, set `include_code=True` on the prover (44 KB instead of 19 KB). Without it, a verifier with `eth_rpcs=[]` fails with `All servers failed`.
- `max_latest_age_seconds` (constructor, default 60) rejects `"latest"` results for `eth_call`, `eth_estimateGas` and `colibri_simulateTransaction` whose block is older than that, in `rpc()` and in `verify_proof`. Prove a block number for anything stored.
- Verify within the sync committee period the proof was made in *(untested)*: a standard beacon node can't sync back to an older committee.

## Limits

- Networks (3.2.5 defaults): Ethereum Mainnet `1`, Sepolia `11155111`, Gnosis `100` and Chiado `10200` are verified like Mainnet, from an execution endpoint plus a Beacon Chain endpoint, in `LOCAL` or `HYBRID`. L2s (Arbitrum `42161`, Base `8453`, Optimism `10`, Unichain `130`, Zora `7777777`, Ink `57073`) are verified from the sequencer's signature on each block. Colibri's prover collects the signed blocks from the sequencer's feed (Arbitrum) or peer-to-peer network (OP Stack); standard JSON-RPC methods don't return the signature, so L2s run in `REMOTE` mode through Corpus Core's prover. The scripts set `chain_id=1`.
- Trust root: the starting checkpoint comes from public checkpointz servers, then the node. To pin it, pass `trusted_checkpoint` (a recent `0x` beacon block root from a source you trust) with `checkpointz=[]`, on an empty sync state. Don't set `checkpointz=[]` without a pin: the node being checked would pick the checkpoint.
- Colibri wheels: Python 3.12 and 3.14 on Linux x86_64, macOS 26+ and Windows x86_64. None for Linux arm64, Alpine or Python 3.13.
- Billing: each request to the node is 1 Chainstack request unit for a recent block, 2 for an archive block.

## Working on this repo

- Python only, managed with uv. `colibri-stateless` is pinned; after a bump, run every script from an empty sync state (a new `C4_STATES_DIR`).
- Run scripts with `uv run --env-file .env python src/<script>.py`; `proofs.py prove` and `proofs.py verify` run the two halves separately; `watch.py` takes an address and `follow`. Never read or print `.env`, and never paste raw script output anywhere without checking it for the token.
- Never print an endpoint URL, or an `aiohttp` error that can hold one: see `plain_call()` in `src/tamper.py`.
- `proofs/` is generated and git-ignored.
