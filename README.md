<img width="1200" alt="Labs" src="https://user-images.githubusercontent.com/99700157/213291931-5a822628-5b8a-4768-980d-65f324985d32.png">

<p>
 <h3 align="center">Chainstack is the leading suite of services connecting developers with Web3 infrastructure</h3>
</p>

<p align="center">
  • <a target="_blank" href="https://chainstack.com/?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples">Homepage</a> •
  <a target="_blank" href="https://chainstack.com/protocols/?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples">Supported protocols</a> •
  <a target="_blank" href="https://chainstack.com/blog/?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples">Chainstack blog</a> •
  <a target="_blank" href="https://docs.chainstack.com/reference/blockchain-apis?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples">Blockchain API reference</a> • <br>
  • <a target="_blank" href="https://console.chainstack.com/sign-up?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples">Start for free</a> •
</p>

# Verify Ethereum RPC responses with Colibri

An app that reads from an Ethereum node takes every response on trust: a balance, a receipt or a list of events looks the same whether it's true or not. This repo shows how to check responses from your Chainstack node before your app uses them, with [Colibri](https://github.com/corpus-core/colibri-stateless), a stateless light client by Corpus Core. For every call it can verify, Colibri fetches a Merkle proof from the node and checks it against a block header signed by Ethereum's validators. A tampered response either raises an error or is replaced by the value in the proof. A left-out event log is caught only with `logs_completeness=True`, and a few methods, such as `eth_estimateGas`, aren't verified at all.

| Script | What it does |
|---|---|
| [`src/verify.py`](src/verify.py) | Reads a balance and one block's WETH transfers through Colibri. |
| [`src/tamper.py`](src/tamper.py) | Puts a local proxy between Colibri and your node that tampers with the responses in seven ways, and shows what a plain client and Colibri return for each. |
| [`src/contracts.py`](src/contracts.py) | Verified contract reads: a Chainlink price, a Uniswap pool, an ENS name, a token balance, a reverted call and a simulated transaction. |
| [`src/modes.py`](src/modes.py) | Compares Colibri's `LOCAL`, `HYBRID` and `LIGHT_CLIENT` modes: time per call, requests per server, parallel calls, and a warm start. |
| [`src/proofs.py`](src/proofs.py) | Builds proofs with your node, saves them as files, and verifies them in a process that has no execution-layer endpoint. |

Every script except `modes.py` uses Colibri's `LOCAL` mode: Colibri builds every proof from your node's data, with no prover server in between. Tested on 2026-12-02 with `colibri-stateless` 3.2.1 against an Ethereum Mainnet [Global Node](https://docs.chainstack.com/docs/global-elastic-node?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples).

---

**⚠️ Not for production:** this is example code and isn't audited.

---

## Getting started

### 1. Prerequisites

- An Ethereum Mainnet node on Chainstack that serves the Beacon Chain API. A Global Node does, on the same URL; [sign up for free](https://console.chainstack.com/sign-up?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples) if you don't have one.
- [uv](https://docs.astral.sh/uv/getting-started/installation/). It uses Python 3.12, from `.python-version`, and installs it for you if needed.
- Linux x86_64, macOS 26 or later, or Windows x86_64. `colibri-stateless` ships prebuilt wheels for Python 3.12 and 3.14 on these platforms only. There are none for Linux arm64 (including Docker on Apple Silicon), Alpine or Python 3.13.

### 2. Install

```bash
git clone https://github.com/chainstacklabs/colibri-chainstack-examples.git
cd colibri-chainstack-examples
uv sync
cp .env.example .env
```

### 3. Set your endpoint

In the [Chainstack console](https://console.chainstack.com/?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples), open your node's **Access and credentials** tab and put the endpoint in `.env`:

| Variable | Value |
|---|---|
| `CHAINSTACK_ENDPOINT` | The node's HTTPS endpoint, such as `https://ethereum-mainnet.core.chainstack.com/<token>`. |
| `CHAINSTACK_BEACON_ENDPOINT` | Optional. Uncomment and set it only if the console lists a separate Beacon Chain endpoint. |

The URL contains your auth token. `.env` is git-ignored; keep the token there and nowhere else.

### 4. Run

Run every command from the repo root.

```bash
uv run --env-file .env python src/verify.py
uv run --env-file .env python src/tamper.py
uv run --env-file .env python src/contracts.py
uv run --env-file .env python src/modes.py
uv run --env-file .env python src/proofs.py
```

The first run takes 10 to 15 seconds while Colibri runs its first sync (see [How it works](#how-it-works)). It saves the sync state in `colibri_states` under your system's temp folder, and later runs continue from there until the next sync committee period starts (periods last about 27 hours). Set `C4_STATES_DIR` to use another folder. `modes.py` and `proofs.py` always start from an empty sync state. If a run fails with `Failed to handle light client updates`, see [Troubleshooting](#troubleshooting).

## How it works

Every Ethereum block header holds a **state root**, one hash that covers every account and all contract storage, and a **receipts root**, one hash that covers the outcome and events of every transaction in the block. A **sync committee** of 512 validators signs the block headers.

For each call, Colibri:

1. Fetches the data and its Merkle proof from your node: `eth_getProof` for a balance, the block's receipts for logs.
2. Fetches the beacon block from your node's Beacon Chain API and checks the sync committee's signature over the header.
3. Checks that the block's execution payload, which holds the state root and the receipts root, belongs to that signed header.
4. Hashes the proof up to the state root or the receipts root. If the hashes match, it returns the value from the proof. If not, it raises an error.

To check signatures, Colibri needs to know the current sync committee. It starts from a recent **checkpoint** (a beacon block root) and downloads light client updates from there up to the current committee. That is the first sync; its state is saved and reused on later runs within the same period.

The checkpoint is the one thing Colibri trusts. By default, it fetches one from public checkpointz servers, and if they all fail, from your node. To choose it yourself, pass `trusted_checkpoint` (a `0x`-prefixed beacon block root) from a source you trust, together with `checkpointz=[]`, and start from an empty sync state (a new `C4_STATES_DIR`). Use a recent root, such as the latest finalized checkpoint. Don't set `checkpointz=[]` without a pin: Colibri then asks your node for the checkpoint, and the node you're checking picks the starting point.


## Verified reads: verify.py

[`src/verify.py`](src/verify.py) asks for the balance of vitalik.eth and for the WETH transfers in one block, and prints them only after Colibri has checked the proofs:

```text
Block 26523597
Verified balance of vitalik.eth: 5.8016 ETH
Verified WETH transfers: 58
```

Your numbers will differ. The script reads a fixed block five blocks behind the head, so both calls read the same block; `"latest"` works too. Each verified call takes about one to five seconds; a plain call takes a fraction of a second.

## Tampered responses: tamper.py

[`src/tamper.py`](src/tamper.py) starts a proxy on your machine that forwards every request to your node and tampers with the response. Each case asks the same question three ways: straight from your node (the true value), as a plain JSON-RPC client through the proxy, and with Colibri, also through the proxy. All seven cases take about 20 seconds. To run one case, pass its name:

```bash
uv run --env-file .env python src/tamper.py forged-proof
```

One case from a run:

```text
== forged-proof: eth_getBalance
   Tampering:        Changes the balance in the JSON response and inside the account proof, so the two agree.
   True value:       5.8016 ETH
   Plain client:     17.3308 ETH  ->  fooled
   Colibri:          rejected: invalid account proof on execution layer!  ->  caught
   Requests:         eth_getBlockByNumber x1, Beacon Chain: headers x1, Beacon Chain: blocks x2, eth_getProof x1
   Why:              A change inside the proof changes its hashes, and they no longer lead to the state root in the signed block header.
```

`Requests` shows the cost of verification: one verified balance takes a proof, a block, a header and two beacon blocks. All seven cases:

| Case | Call | What the proxy changes | Plain client | Colibri |
|---|---|---|---|---|
| `fake-balance` | `eth_getBalance` | +1,000 ETH in the JSON balance field only | fooled | true value |
| `forged-proof` | `eth_getBalance` | the balance inside the proof too | fooled | caught |
| `flipped-receipt` | `eth_getTransactionReceipt` | the transaction's status, success ↔ failed | fooled | caught |
| `inflated-transfer` | `eth_getLogs` | one transfer amount ×10 | fooled | caught |
| `hidden-log` | `eth_getLogs` | one transfer removed | fooled | FOOLED |
| `hidden-log-completeness` | `eth_getLogs` | the same, with `logs_completeness` on | fooled | true value |
| `hidden-log-everywhere` | `eth_getLogs` | the transfer removed from the block's receipts too, `logs_completeness` on | fooled | caught |

The run ends with a `Summary` table of these verdicts. `node error` in place of a verdict means the node didn't respond (an outage or a timeout), so there was nothing to check; run the case again.

`hidden-log` is the case Colibri misses by default. It proves that each returned log is real, not that the list is complete, so a node can leave an event out. With `logs_completeness=True`, Colibri builds the list from the block's receipts, which the signed receipts root covers. Turn it on whenever a missing event matters, for example in a deposit watcher.

## Contract reads: contracts.py

[`src/contracts.py`](src/contracts.py) reads several contracts at one block. Every `eth_call` runs the contract code on your machine, on account and storage values that Colibri proves with `eth_getProof`, so the return value is as trustworthy as a verified balance. The script takes about 30 seconds:

```text
Block 26541103

ENS vitalik.eth:          0xd8da6bf26964af9d7eed9e03e53415d37aa96045
Chainlink ETH/USD:        $1,673.15
Uniswap V2 USDC/WETH:     8,356,509 USDC / 4,952.55 WETH = $1,687.31 per ETH
USDC of vitalik.eth:      42.19 USDC
Oversized USDC transfer:  reverted: ERC20: transfer amount exceeds balance
Simulated WETH deposit:   success, 27,938 gas
   log Transfer(from=0xd8da6bf26964af9d7eed9e03e53415d37aa96045, to=0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2, value=10000000000000000) from 0xfffffffffffffffffffffffffffffffffffffffe
   log Deposit(dst=0xd8da6bf26964af9d7eed9e03e53415d37aa96045, wad=10000000000000000) from 0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2
   changes 0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2: 1 storage slot(s)
```

- **ENS:** two verified calls, the registry for the resolver, then the resolver for the address. The script computes the name hash with `web3_sha3`, which Colibri answers locally, without a request.
- **Reverts:** a call that reverts raises `colibri.RevertError`. The revert is verified too, and `error.data` holds the ABI-encoded reason, which the script decodes.
- **Simulation:** `colibri_simulateTransaction` runs a transaction on proven state and returns its status, gas used, decoded logs, a call trace and the state it would change. Nothing is sent. The first log, from `0xff…fe`, is an ETH-transfer log as defined in [EIP-7708](https://eips.ethereum.org/EIPS/eip-7708). Colibri 3.2.1 already emits it, but Ethereum Mainnet doesn't yet, so the real transaction's receipt won't have it. The gas figure matches the node's own trace.

## Prover modes: modes.py

[`src/modes.py`](src/modes.py) runs a set of verified calls in each mode, each mode in a new process from an empty sync state, and prints the time and the requests sent to each server. It takes about 90 seconds. One run:

```text
== local: every proof built from your node; no prover server
   first sync (eth_blockNumber)     5.0s   Chainstack 3, sync-mainnet.beaconcha.in 1
   eth_getBalance                   3.3s   Chainstack 3
   eth_call (USDC balanceOf)        5.0s   Chainstack 7
   6 balances, one by one          26.0s   Chainstack 30
   6 balances, asyncio.gather       4.5s   Chainstack 30

== local again, from the sync state that the local run saved
   first call (eth_getBalance)      3.3s   Chainstack 3

== hybrid: block headers from Corpus Core's prover, state from your node
   first sync (eth_blockNumber)     3.3s   mainnet.colibri-proof.tech 2, sync-mainnet.beaconcha.in 1
   eth_blockNumber, 13s later       0.9s   mainnet.colibri-proof.tech 1
   eth_getBalance                   0.9s   Chainstack 1
   eth_call (USDC balanceOf)        2.3s   Chainstack 5
   6 balances, one by one           5.6s   Chainstack 6, mainnet.colibri-proof.tech 1
   6 balances, asyncio.gather       0.7s   Chainstack 6

== light-client: hybrid with start_light_client(), a task that keeps the latest header warm
   first sync (eth_blockNumber)     3.3s   mainnet.colibri-proof.tech 2, sync-mainnet.beaconcha.in 1
   eth_blockNumber, 13s later       0.0s   no requests
   eth_getBalance                   1.0s   Chainstack 1
```

- **`LOCAL`** uses your node for everything, plus a public checkpointz server once, for the starting checkpoint (`sync-mainnet.beaconcha.in`; see [How it works](#how-it-works) to pin your own). A verified balance takes three to five requests in a row (beacon blocks, the block's header, then the proof), so its time is a few round trips to your node. Independent calls can overlap: compare the two `6 balances` rows.
- **`HYBRID`** gets proven block headers from Corpus Core's prover and the state from your node, so a balance takes one request to your node. Colibri still checks the sync committee's signatures on every header, so the prover can stall your app but can't feed it a false header. The starting checkpoint comes from the same place as in `LOCAL`.
- **`LIGHT_CLIENT`** behaves like `HYBRID`. The only difference in the run is that the script also calls `client.start_light_client()`, a background task that fetches the latest header every 12 seconds (it works in any mode), so a call on a new block doesn't wait for the header.
- **Saved state:** the script gives each mode its own empty folder with `storage=DefaultStorage(folder)`. The warm run reuses the `LOCAL` folder and skips the first sync.

## Proofs as files: proofs.py

[`src/proofs.py`](src/proofs.py) splits proving from verifying. The prover, which a backend would run, has your node and writes each proof to `proofs/`. The verifier, which a client would run, starts in a new process with `eth_rpcs=[]`: no execution-layer endpoint, so every value must come from the proof. It still needs a Beacon Chain API and a checkpoint source (a public checkpointz server unless you pin one) to sync the validators' signing keys:

```text
Proved eth_getBalance  at block 26541085: proofs/balance.bin, 5,071 bytes
Proved eth_call        at block 26541085: proofs/usdc.bin, 44,400 bytes

Verifier with no execution-layer endpoint:
ETH balance of vitalik.eth (wei)   verified: 5,801,590,281,237,777,884
USDC of vitalik.eth (6 decimals)   verified: 42,191,050

Tampered proofs:
balance proof, one bit flipped     rejected: invalid account proof on execution layer!
balance proof, for another address rejected: proof does not match the address in request
```

- `client.create_proof(method, params)` returns the proof as bytes, and `client.verify_proof(proof, method, params)` returns the verified result or raises `ColibriError`.
- Set `include_code=True` on the prover for `eth_call` proofs. It adds the contract code to the proof; without it, the verifier has to fetch the code from a node.
- A proof is bound to its request: the balance proof doesn't verify for another address.
- Verify the proof before the next sync committee period starts. A proof from an earlier period is signed by a committee that a standard beacon node can't sync back to, and since periods last about 27 hours, the window can be much shorter than a day.
- Run the steps separately with `uv run --env-file .env python src/proofs.py prove` and `... verify`.

## Use Colibri in your app

The client from [`src/verify.py`](src/verify.py), inside an async function:

```python
import os

from colibri import Colibri
from colibri.types import ProverMode

ENDPOINT = os.environ["CHAINSTACK_ENDPOINT"]
BEACON = os.environ.get("CHAINSTACK_BEACON_ENDPOINT") or ENDPOINT


async def get_balance(address: str, block: str) -> int:
    client = Colibri(
        chain_id=1,
        prover_mode=ProverMode.LOCAL,
        provers=[],
        eth_rpcs=[ENDPOINT],
        beacon_apis=[BEACON],
        logs_completeness=True,
    )
    return int(await client.rpc("eth_getBalance", [address, block]), 16)
```

| Setting | What it does |
|---|---|
| `prover_mode=ProverMode.LOCAL` | Colibri builds every proof itself from your node. |
| `provers=[]` | No Corpus Core prover server. Leave it out and Colibri sends requests to Corpus Core's provers. |
| `eth_rpcs=[ENDPOINT]` | Where proofs, blocks and receipts come from. Leave it out and Colibri uses Corpus Core's and public endpoints, not your node. |
| `beacon_apis=[BEACON]` | Where the signed block headers come from. Leave it out and Colibri uses Corpus Core's and public Beacon Chain APIs. |
| `logs_completeness=True` | Catches events the node leaves out. See the `hidden-log` case above. |

- `rpc()` is async. From synchronous code, wrap the call in `asyncio.run(...)`. Run independent calls together with `asyncio.gather`.
- **Make a first call before `eth_call` on `"latest"`.** In 3.2.1, `eth_call` on `"latest"` fails with `cannot verify freshness of latest block without block context` until the client has synced through another call. The scripts call `eth_blockNumber` first.
- Not every method is verified. Blocks, transactions, receipts, logs, account state, `eth_call`, `eth_maxPriorityFeePerGas` and `eth_blobBaseFee` are. `eth_gasPrice`, `eth_feeHistory`, `eth_estimateGas` and `eth_sendRawTransaction` pass through Colibri unchecked. `client.get_method_support(method)` returns `MethodType.PROOFABLE` for methods Colibri verifies, `MethodType.LOCAL` for ones it answers itself (such as `eth_chainId`), and `UNPROOFABLE`, `NOT_SUPPORTED` or `UNDEFINED` for the rest. Import it with `from colibri import MethodType`.
- Failures raise `colibri.ColibriError`. A rejected proof and an unreachable node both raise it; a node that didn't respond shows up as `All servers failed for request: ...`.

### Keep your auth token out of logs

The Colibri Python client prints the full endpoint URL when a request fails or times out ([issue #433](https://github.com/corpus-core/colibri-stateless/issues/433)), and a Chainstack endpoint URL contains your auth token. Every script replaces Colibri's `print` with a version that removes the token. Put this block in your own code before you create the `Colibri` client:

```python
from urllib.parse import urlsplit

import colibri.client

SECRETS = [s for url in (ENDPOINT, BEACON) for s in (urlsplit(url).path.strip("/"), urlsplit(url).password) if s]


def redacting_print(*args, **kwargs):
    text = " ".join(str(arg) for arg in args)
    for secret in SECRETS:
        text = text.replace(secret, "***")
    print(text, **kwargs)


colibri.client.print = redacting_print
```

A failed request then prints `https://ethereum-mainnet.core.chainstack.com/***` instead of your token. If a token reaches a log anyway, [rotate your node credentials](https://docs.chainstack.com/docs/manage-your-node?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples#rotate-node-credentials).

## Limits

- **Older state is slow.** To prove a balance at an older block, the node rebuilds that block's state, which can take longer than Colibri's fixed 30-second request timeout. On Global Nodes, `eth_getProof` also covers only recent blocks; see [`eth_getProof` history limits](https://docs.chainstack.com/docs/limits?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples#evm-eth_getproof-history-limits).
- **Blocks from before the current sync committee period** (about 27 hours) need Beacon Chain data that standard beacon nodes don't serve. For those, switch to `prover_mode=ProverMode.HYBRID` and drop `provers=[]`: Colibri then gets block headers from Corpus Core's prover and the rest from your node.
- **Don't use `PROXY` mode with a Chainstack node.** In that mode, Colibri puts your endpoint URLs, auth token included, in every request it sends to Corpus Core's prover server.
- **`LOCAL` mode can't move to a new sync committee period with a Global Node.** At each new period, about every 27 hours, Colibri needs a light client update from `/eth/v1/beacon/light_client/updates` in SSZ, and the Global Node answers that endpoint in JSON. Colibri then fails with `invalid length causes overflow or exceeds bounds!` and `Failed to handle light client updates`. This breaks saved state from an earlier period and any process that keeps running past a period boundary. A fresh start works, because it begins at a recent checkpoint. Start from an empty sync state, or use `HYBRID`, which gets light client updates from Corpus Core's prover.
- **Not supported:** the `safe` block tag (`safe block requires a Lodestar state proof`) and filters. `eth_newFilter` returns `Unsupported method`, although `get_method_support` reports it as `PROOFABLE`. Use a block number, `latest` or `finalized`, and poll `eth_getLogs`.
- **L2s need a sequencer pre-confirmation feed.** For Base, Optimism and Arbitrum, Colibri asks the RPC for sequencer pre-confirmations (`/preconf`, `arb_preconf`), which standard RPC endpoints don't serve. Public L2 RPCs returned 404, 405 or 400; Chainstack's L2 nodes weren't tested.

## Troubleshooting

| Symptom | Cause |
|---|---|
| `uv sync`: `doesn't have a source distribution or wheel for the current platform` | Unsupported platform or Python version; see [Prerequisites](#1-prerequisites). |
| `Set CHAINSTACK_ENDPOINT in .env ...` or `KeyError: 'CHAINSTACK_ENDPOINT'` | `.env` still has the placeholder, or the script ran without `--env-file .env`. |
| `HTTP 401 from https://.../***` | Wrong or rotated auth token in `.env`. |
| `All servers failed for request: ...` | The node didn't respond in 30 seconds or returned an error. Run again; for older blocks, see [Limits](#limits). |
| `invalid length causes overflow or exceeds bounds!` and `Failed to handle light client updates` | The saved sync state is from an earlier sync committee period; see [Limits](#limits). Delete `colibri_states` in your temp folder (`python -c "import tempfile; print(tempfile.gettempdir())"` shows where it is), or your `C4_STATES_DIR`, and run again. |

## Learn more

- [Colibri on GitHub](https://github.com/corpus-core/colibri-stateless) and [its documentation](https://corpus-core.gitbook.io/specification-colibri-stateless)
- [Merkle proofs and `eth_getProof`](https://docs.chainstack.com/docs/deep-dive-into-merkle-proofs-and-eth-getproof-ethereum-rpc-method?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples)
- [Beacon Chain API reference](https://docs.chainstack.com/reference/beacon-chain?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples)

## License

[MIT](LICENSE). Colibri is a separate project by Corpus Core, with its own licenses.
