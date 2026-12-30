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

Check what your Chainstack node tells your app before the app acts on it. [Colibri](https://github.com/corpus-core/colibri-stateless), a light client by Corpus Core, gets a Merkle proof for each balance, contract call, transaction, receipt and event, and checks it against a block header signed by Ethereum's validators. A forged response fails the check.

It's for code that reads Ethereum: a bot that checks a price before it trades, a service that credits deposits, an app that shows a balance. The scripts here run Colibri against an Ethereum Mainnet [Global Node](https://docs.chainstack.com/docs/global-elastic-node?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples) and show what it catches, what it misses and what it costs.

**Other networks.** Colibri also supports Sepolia, Gnosis and Chiado, and verifies them the same way: from your node and its Beacon Chain endpoint. For L2s (Arbitrum, Base, Optimism, Unichain, Zora, Ink), it checks the sequencer's signature on each block. Its prover collects those signatures from the sequencer's feed or peer-to-peer network, and standard JSON-RPC methods don't return them, so L2s run in `REMOTE` mode through Corpus Core's prover.

> **Also by Chainstack** — if you run your own Ethereum node:
> - [**self-hosted-erpc-hybrid**](https://github.com/chainstacklabs/self-hosted-erpc-hybrid) — serve recent traffic from your node and route archive, `trace_*` and `debug_*` calls to a Chainstack archive node, behind one eRPC endpoint.

## Run it

You need an Ethereum Mainnet node on Chainstack ([sign up for free](https://console.chainstack.com/sign-up?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples)), [uv](https://docs.astral.sh/uv/getting-started/installation/), and Linux x86_64, macOS 26+ or Windows x86_64. Colibri has no wheels for Linux arm64, Alpine or Python 3.13.

```bash
git clone https://github.com/chainstacklabs/colibri-chainstack-examples.git
cd colibri-chainstack-examples
uv sync
cp .env.example .env   # paste your node's endpoints
uv run --env-file .env python src/verify.py
```

The first run syncs from a checkpoint (0.5–15 seconds in our runs); later runs reuse the saved sync state. If a run fails:

- `All servers failed for request`: a server didn't answer. Run it again. If the message names `light_client/bootstrap`, wait about 10 minutes first: some beacon nodes can't serve the current checkpoint when its epoch started with an empty slot (about 1 epoch in 40), and the next checkpoint fixes it.
- A sync error: delete the `colibri_states` folder in your system temp directory, or set `C4_STATES_DIR` to an empty folder, and run again.

| Script | What it shows | Requests to your node |
|---|---|---|
| [`verify.py`](src/verify.py) | A verified balance and a complete, verified list of one block's WETH transfers. Pass an address to check your own. | 14 |
| [`tamper.py`](src/tamper.py) | What Colibri catches, live against your node (below). | 56 |
| [`contracts.py`](src/contracts.py) | Verified `eth_call`: a Chainlink price and its age, Uniswap reserves, an ENS name, a revert reason and a simulated transaction. | 66 |
| [`watch.py`](src/watch.py) | A deposit watcher: USDC transfers from finalized blocks, credited once, stopped with an alert when a check fails. | about 55 |
| [`modes.py`](src/modes.py) | Time and requests per verified call in each mode. | 98 |
| [`proofs.py`](src/proofs.py) | Proofs as files: prove on a backend that has the node, verify in a client that doesn't. | 19 |

## What it catches

`tamper.py` puts a local proxy between Colibri and your node and edits the node's responses. The proxy stands in for a compromised provider, a hijacked connection or a bug. A plain JSON-RPC client is fooled in every case.

| Case | The proxy… | Colibri |
|---|---|---|
| `fake-balance` | adds 1,000 ETH to a balance | returns the true balance from the proof |
| `forged-proof` | forges the balance inside the proof too | rejects it |
| `flipped-receipt` | flips a transaction's status | rejects it |
| `inflated-transfer` | inflates a WETH transfer in `eth_getLogs` | rejects it |
| `hidden-log` | leaves a transfer out of `eth_getLogs` | **fooled** |
| `hidden-log-completeness` | does the same, with `logs_completeness=True` | returns the full list |
| `hidden-log-everywhere` | also leaves it out of the block's receipts | rejects it |

By default, Colibri proves that each returned log is real, not that the list is complete. Set `logs_completeness=True` wherever a missing event matters: it takes about the same number of requests. Gas estimates, gas prices and sent transactions pass through unchecked, and the `safe` block tag and filters aren't supported.

## Pick a mode

| | `HYBRID` | `LOCAL` |
|---|---|---|
| Data sources | your node for state, Corpus Core's prover for block headers | your node, plus a public checkpoint server on the first sync |
| Verified balance | 0.1 s, 1 request | 0.4–0.5 s, 3–5 requests |
| Verified `eth_call` | 0.3–0.4 s, 5 requests | 0.6–0.9 s, 7 requests |
| Blocks, receipts and logs from earlier periods | yes | no |
| If Corpus Core's prover is down | verified reads stop | not affected |

Use `HYBRID` for the fastest reads and for older blocks (check the prover's availability terms with Corpus Core). Use `LOCAL` when your node must be the only data source: it keeps up with each new sync committee from your node, so it also suits a long-running service. Each request is billed like any other: 1 [request unit](https://docs.chainstack.com/docs/request-units?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples) for a recent block. Times are from a client where one plain request to the node took about 130 ms. Colibri opens a new connection for each request, and each request in a row adds that time, so a verified read takes several times as long as a plain one. Use it before a trade or settlement, not where milliseconds matter.

## What you trust instead

Block headers are signed by a sync committee of 512 validators that rotates about every 27 hours. Colibri checks those signatures itself, so you trust the committee rather than your node. It starts from a checkpoint fetched from public checkpointz servers; [AGENTS.md](AGENTS.md#limits) shows how to pin your own. In `HYBRID` mode, Corpus Core's prover can stop your verified reads, but it can't make Colibri accept a false one.

## Before production

- **Use Colibri 3.2.5 or later.** When a request fails, earlier versions of its Python client print the full endpoint URL, auth token included ([issue #433](https://github.com/corpus-core/colibri-stateless/issues/433)). Version 3.2.5 leaves the token out. Keep endpoint URLs out of your own logs too, and if a token reaches one, [rotate your node credentials](https://docs.chainstack.com/docs/manage-your-node?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples#rotate-node-credentials).
- **Check for a new Colibri release before Jan 26, 2027.** Ethereum's [Glamsterdam upgrade](https://blog.ethereum.org/2026/12/29/cl-upgrade-jan727) reaches Ethereum Mainnet that day, and Colibri 3.2.5 has no date for it built in. `LOCAL` reads the date from your node. In `HYBRID`, Corpus Core's prover doesn't serve it, so expect verified reads to fail from the upgrade on. They fail with an error, not with a wrong answer.
- **A failed check means "not verified".** Colibri raises the same error for a rejected proof and for a server that didn't answer. Never fall back to the unverified answer.
- **Verified isn't final.** A verified block can still be reorged out. Credit deposits at `finalized` or a fixed depth behind the head.
- **Never use `PROXY` mode with a Chainstack node.** It sends your endpoint, token included, to Corpus Core's prover.
- **Old state is out of reach.** Ethereum Mainnet Global Nodes serve `eth_getProof` for the [latest 10,000 blocks](https://docs.chainstack.com/docs/limits?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples#evm-eth_getproof-history-limits), and on the Developer plan for blocks less than 127 behind the tip, so older balances and contract calls can't be verified.

## License

[MIT](LICENSE). Colibri is a separate project by Corpus Core. Its client library is MIT-licensed. Its prover server is under [PolyForm Noncommercial](https://github.com/corpus-core/colibri-stateless/blob/main/src/server/LICENSE.POLYFORM) and needs a commercial licence from Corpus Core for commercial use. The scripts here use only the library.
