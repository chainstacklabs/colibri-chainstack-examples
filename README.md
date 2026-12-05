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

Check what your Chainstack node tells your app before the app acts on it. [Colibri](https://github.com/corpus-core/colibri-stateless), a light client by Corpus Core, verifies balances, contract calls, transactions, receipts and events: it gets a Merkle proof for each response and checks it against a block header signed by Ethereum's validators. A forged response fails the check.

It's for people who write code that reads Ethereum: trading bots, backends, deposit watchers. It isn't a wallet or an app. Typical uses:

- **A bot reads a price or pool reserves before it trades.** `contracts.py` reads a Chainlink price and Uniswap reserves, verified.
- **A service credits deposits from events.** `watch.py` credits transfers to an address from finalized blocks, and stops when a check fails.
- **An app shows a balance.** `verify.py` reads a verified balance.

This repo runs Colibri against an Ethereum Mainnet [Global Node](https://docs.chainstack.com/docs/global-elastic-node?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples) and shows what it catches, what it misses, and what it costs.

**Other networks.** Colibri also supports Sepolia, Gnosis and Chiado, and verifies them the same way as Ethereum Mainnet: from your node and its Beacon Chain endpoint. For L2s (Arbitrum, Base, Optimism, Unichain, Zora, Ink), Colibri checks the sequencer's signature on each block instead. Its prover collects those signed blocks from the sequencer's feed or peer-to-peer network; standard JSON-RPC methods don't return the signature, so L2s run in `REMOTE` mode through Corpus Core's prover. The scripts in this repo use Ethereum Mainnet.

> **Also by Chainstack** — if you run your own Ethereum node:
> - [**self-hosted-erpc-hybrid**](https://github.com/chainstacklabs/self-hosted-erpc-hybrid) — serve recent traffic from your node and route archive, `trace_*` and `debug_*` calls to a Chainstack archive node, behind one eRPC endpoint.

## What it catches

`tamper.py` puts a proxy between Colibri and your node and edits the node's responses. The proxy runs on your machine and your node stays honest: it stands in for anything that could change a response on its way to your app, such as a compromised provider, a hijacked connection or a bug. It runs all seven cases, or one if you pass its name:

| Case | The proxy… | Plain JSON-RPC client | Colibri |
|---|---|---|---|
| `fake-balance` | adds 1,000 ETH to a balance | fooled | returns the true balance from the proof; no error, so nothing to alert on |
| `forged-proof` | forges the balance inside the proof too | fooled | rejects it |
| `flipped-receipt` | flips a transaction's status in its receipt | fooled | rejects it |
| `inflated-transfer` | inflates a WETH transfer amount in `eth_getLogs` | fooled | rejects it |
| `hidden-log` | leaves a transfer out of `eth_getLogs` | fooled | **fooled** |
| `hidden-log-completeness` | does the same, with `logs_completeness=True` on the client | fooled | returns the full list |
| `hidden-log-everywhere` | also leaves it out of the block's receipts, with `logs_completeness=True` | fooled | rejects it |

By default, Colibri proves that each returned log is real, not that the list is complete. With `logs_completeness=True`, it builds the list from the block's receipts instead, for about the same number of requests. Turn it on wherever a missing event matters, such as a deposit watcher.

Some things stay out of reach. Gas estimates, gas prices and sent transactions (`eth_estimateGas`, `eth_gasPrice`, `eth_feeHistory`, `eth_sendRawTransaction`) pass through unchecked. The `safe` block tag and filters (`eth_newFilter`; poll `eth_getLogs` instead) aren't supported.

## What you trust instead

Block headers are signed by a sync committee of 512 validators that rotates about every 27 hours (a sync committee period). Colibri checks those signatures itself, so you trust the committee rather than your node. The chain of committees starts from a checkpoint that Colibri fetches from public checkpointz servers on its first sync; [AGENTS.md](AGENTS.md#limits) shows how to pin your own. In `HYBRID` mode, you also depend on Corpus Core's prover to deliver headers: it can stop your verified reads, but it can't make Colibri accept a false one.

## Terms

- **Merkle proof**: a short chain of hashes that ties one value, such as a balance, to a root hash in a block header. Change the value and the hashes no longer match.
- **Beacon Chain endpoint**: the consensus-layer API of your node. Colibri reads signed block headers from it; balances, calls and receipts come from the usual HTTPS (execution-layer) endpoint.
- **Sync committee**: 512 validators that sign every block header for about 27 hours, then rotate.
- **Checkpoint**: a recent block that Colibri starts from and trusts without proof. Checkpointz servers are public services that publish one.
- **Prover**: a server that builds proofs for Colibri. Corpus Core runs a public one; in `LOCAL` mode Colibri builds proofs itself from your node.
- **Reorg, `finalized`**: the newest blocks can still be replaced (a reorg). A `finalized` block, about 13 minutes old, can't.

## Run it

You need:

- An Ethereum Mainnet node on Chainstack. Colibri also needs the node's Beacon Chain endpoint: if your node shows a separate Beacon endpoint, set it as `CHAINSTACK_BEACON_ENDPOINT` in `.env`. [Sign up for free](https://console.chainstack.com/sign-up?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples).
- [uv](https://docs.astral.sh/uv/getting-started/installation/). It installs Python 3.12 for you.
- Linux x86_64, macOS 26+ or Windows x86_64. Colibri has no wheels for Linux arm64 (including Docker on Apple Silicon and AWS Graviton), Alpine or Python 3.13.

```bash
git clone https://github.com/chainstacklabs/colibri-chainstack-examples.git
cd colibri-chainstack-examples
uv sync
cp .env.example .env   # paste your node's HTTPS endpoint as CHAINSTACK_ENDPOINT
uv run --env-file .env python src/verify.py
```

It prints the block it read and two verified results:

```text
Block 26551216
Verified balance of 0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045: 5.8016 ETH
Verified WETH transfers: 43
```

To check your own address, add it at the end: `uv run --env-file .env python src/verify.py 0xYourAddress`.

The first run takes 5–15 seconds to sync; later runs reuse the saved sync state. If a run fails with a sync error, such as `Failed to handle light client updates`, delete the `colibri_states` folder in your system temp directory, or set `C4_STATES_DIR` to an empty folder, and run again.

| Script | What you learn | Time | Requests to your node |
|---|---|---|---|
| [`verify.py`](src/verify.py) | A verified balance and a verified, complete list of one block's WETH transfers. | 15 s | 13 |
| [`tamper.py`](src/tamper.py) | The table above, live against your node. | 20 s | 55 |
| [`contracts.py`](src/contracts.py) | `eth_call` is verified too: a Chainlink price, Uniswap reserves, an ENS lookup, a USDC balance, a decoded revert reason, and a simulated transaction with gas, logs and state changes. | 35 s | 56 |
| [`watch.py`](src/watch.py) | A deposit watcher: USDC transfers to one address, read from finalized blocks with a complete, verified list, credited once, and stopped with an alert when a check fails. Pass your own address, and `follow` to keep it running. | 45 s | 54 |
| [`modes.py`](src/modes.py) | Time and requests per verified call in each mode, in parallel, and from a saved sync state. Also calls Corpus Core's prover. | 90 s | 97 |
| [`proofs.py`](src/proofs.py) | Proofs as files: prove on a backend that has the node, verify in a client that has no execution-layer endpoint, and watch a tampered proof fail. Verify within the same sync committee period. | 15 s | 18 |

Time and requests are from one run of each script on an empty sync state; yours will differ by a few. `tamper.py` ends with this summary:

```text
Summary
   case                      plain client    Colibri
   fake-balance              fooled          true value
   forged-proof              fooled          caught
   flipped-receipt           fooled          caught
   inflated-transfer         fooled          caught
   hidden-log                fooled          FOOLED
   hidden-log-completeness   fooled          true value
   hidden-log-everywhere     fooled          caught
```

`verify.py`, `contracts.py`, `watch.py` and `tamper.py` run in `LOCAL` mode, so after the first checkpoint every request goes to your node.

## Pick a mode

Colibri has to follow each sync committee rotation, and the mode decides where it gets them. Timings from `modes.py`:

| | `HYBRID` | `LOCAL` |
|---|---|---|
| Data sources | your node for state, Corpus Core's prover for block headers | your node, plus a public checkpoint server on the first sync |
| Verified balance | 0.9 s, 1 request to your node | 3–5 s, 3–5 requests to your node in a row |
| Verified `eth_call` | about 2 s | about 5 s |
| Blocks, receipts and logs from earlier periods | yes | no |
| If Corpus Core's prover is down | verified reads stop | not affected |

A plain, unverified call takes a fraction of a second and 1 request. Chainstack bills each request to your node like any other: 1 [request unit](https://docs.chainstack.com/docs/request-units?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples) for a recent block. A verified event list costs about 4 requests per block in `LOCAL`.

If you trade: a verified read is 0.9–5 seconds, so use it for checks before a trade, settlement and monitoring, not on a path where milliseconds matter. Gas prices, gas estimates and sending a transaction aren't verified, so Colibri doesn't protect how your order reaches the chain.

For a long-running service, use `HYBRID`. The prover is Corpus Core's public service; check its availability terms with them. Use `LOCAL` when your node must be the only data source. `LIGHT_CLIENT` behaves like `HYBRID` for reads.

## Before production

- **Your auth token leaks into logs.** Colibri's Python client prints the full endpoint URL when a request fails ([issue #433](https://github.com/corpus-core/colibri-stateless/issues/433)). Every script here redacts it, and your code must too. If a token reaches a log, [rotate your node credentials](https://docs.chainstack.com/docs/manage-your-node?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples#rotate-node-credentials).
- **A failed check means "not verified".** Colibri raises the same error for a rejected proof and for a server that didn't answer. Don't fall back to the unverified answer.
- **Verified isn't final.** A verified block can still be dropped in a reorg. Credit deposits at `finalized` or a fixed depth behind the head, not at `latest`.
- **Never use `PROXY` mode with a Chainstack node.** It sends your endpoint, token included, to Corpus Core's prover.
- **Old state is out of reach.** Global Nodes serve `eth_getProof` only for [recent blocks](https://docs.chainstack.com/docs/limits?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples#evm-eth_getproof-history-limits), depending on your plan. Balances and contract calls further back can't be verified in any mode.

## License

[MIT](LICENSE). Colibri is a separate MIT-licensed project by Corpus Core.
