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

Check what your Chainstack node tells your app before the app acts on it. [Colibri](https://github.com/corpus-core/colibri-stateless), a light client by Corpus Core, verifies balances, contract calls, transactions, receipts and events: it gets a Merkle proof for each answer and checks it against a block header signed by Ethereum's validators. A forged answer fails the check.

This repo runs Colibri against an Ethereum Mainnet [Global Node](https://docs.chainstack.com/docs/global-elastic-node?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples) and shows what it catches, what it misses, and what it costs. Python, tested on Dec 2, 2026 with `colibri-stateless` 3.2.1. Example code, not audited.

## What it catches

`tamper.py` puts a proxy between the client and the node and changes the node's answers:

| The node… | Plain JSON-RPC client | Colibri |
|---|---|---|
| adds 1,000 ETH to a balance | fooled | ignores the edited field and returns the balance from the proof, without an error |
| forges the balance inside the proof too | fooled | rejects it |
| flips a transaction's status in its receipt | fooled | rejects it |
| inflates a transfer amount in `eth_getLogs` | fooled | rejects it |
| leaves a transfer out of `eth_getLogs` | fooled | **fooled**, unless `logs_completeness=True` |
| leaves it out of the block's receipts too | fooled | rejects it, with `logs_completeness=True` |

By default, Colibri proves that each returned log is real, not that the list is complete. With `logs_completeness=True`, it builds the list from the block's receipts instead, for the same number of requests. Turn it on wherever a missing event matters, such as a deposit watcher.

Gas estimates, gas prices and sent transactions aren't verified: `eth_estimateGas`, `eth_gasPrice`, `eth_feeHistory` and `eth_sendRawTransaction` pass through unchecked.

## Run it

You need:

- An Ethereum Mainnet node on Chainstack. A Global Node serves the Beacon Chain API that Colibri needs on the same URL; [sign up for free](https://console.chainstack.com/sign-up?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples).
- [uv](https://docs.astral.sh/uv/getting-started/installation/). It installs Python 3.12 for you.
- Linux x86_64, macOS 26+ or Windows x86_64. Colibri has no wheels for Linux arm64 (including Docker on Apple Silicon and AWS Graviton), Alpine or Python 3.13.

```bash
git clone https://github.com/chainstacklabs/colibri-chainstack-examples.git
cd colibri-chainstack-examples
uv sync
cp .env.example .env   # paste your node's HTTPS endpoint as CHAINSTACK_ENDPOINT
uv run --env-file .env python src/verify.py
```

The first run takes 10–15 seconds to sync.

| Script | What you learn |
|---|---|
| [`verify.py`](src/verify.py) | A verified balance and a verified, complete list of one block's WETH transfers. |
| [`tamper.py`](src/tamper.py) | The table above, live against your node. Pass a case name, such as `hidden-log`, to run one. |
| [`contracts.py`](src/contracts.py) | `eth_call` is verified too: a Chainlink price, Uniswap reserves, an ENS lookup, a decoded revert reason, and a simulated transaction with gas, logs and state changes. |
| [`modes.py`](src/modes.py) | What verification costs in each prover mode. Summary in [Pick a mode](#pick-a-mode). |
| [`proofs.py`](src/proofs.py) | Proofs as files: prove on a backend that has the node, verify in a client that has no execution-layer endpoint. |

## Add it to your app

Point your coding agent at this repo. [`AGENTS.md`](AGENTS.md) has what it needs to wire Colibri to a Chainstack node: the client settings, which methods are verified, error handling, and the bugs to work around. For example:

> Add Colibri verification to our balance and deposit reads, using our Chainstack node. Follow AGENTS.md in chainstacklabs/colibri-chainstack-examples.

## Pick a mode

Block headers are signed by a committee of validators that changes about every 27 hours (a sync committee period). Colibri has to follow each change, and the mode decides where it gets them. Measured with `modes.py`:

| | `HYBRID` | `LOCAL` |
|---|---|---|
| Data sources | your node for state, Corpus Core's prover for block headers | your node only |
| Verified balance | 0.9 s, 1 request to your node | 3–5 s, 3–5 requests to your node in a row |
| Blocks, receipts and logs from earlier periods | yes | no |
| If Corpus Core's prover is down | verified reads stop | not affected |
| Long-running process | yes | needs a restart from an empty sync state after a period change on a Global Node (see below) |

A plain, unverified call takes a fraction of a second and 1 request. Chainstack bills each request to your node like any other: 1 [request unit](https://docs.chainstack.com/docs/request-units?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples) for a recent block.

For a long-running service, use `HYBRID`. Colibri checks the committee's signatures on every header itself, so the prover can stop your reads but can't make Colibri accept a false header. The prover is Corpus Core's public service; check its availability terms with them. Use `LOCAL` when your node must be the only data source. Both modes fetch the first checkpoint from public checkpointz servers; AGENTS.md shows how to pin your own.

## Before production

- **Your auth token leaks into logs.** Colibri's Python client prints the full endpoint URL when a request fails ([issue #433](https://github.com/corpus-core/colibri-stateless/issues/433)). Every script here redacts it, and your code must too. If a token reaches a log, [rotate your node credentials](https://docs.chainstack.com/docs/manage-your-node?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples#rotate-node-credentials).
- **A failed check means "not verified".** Colibri raises `ColibriError` both for a rejected proof and for a server that didn't answer. Don't fall back to the unverified answer.
- **Verified isn't final.** A verified block can still be dropped in a reorg. Credit deposits at `finalized` or a fixed depth behind the head, not at `latest`.
- **Never use `PROXY` mode with a Chainstack node.** It sends your endpoint, token included, to Corpus Core's prover.
- **`LOCAL` mode can't cross a sync committee period on a Global Node.** For that step the node returns light client updates as JSON where Colibri needs SSZ, and Colibri fails with `Failed to handle light client updates`. We saw this with a saved sync state from the previous period; a process that keeps running across the boundary should hit the same step.
- **Old state is out of reach.** Colibri times out after 30 seconds, and Global Nodes serve `eth_getProof` only for [recent blocks](https://docs.chainstack.com/docs/limits?utm_source=github&utm_medium=referral&utm_campaign=colibri-chainstack-examples#evm-eth_getproof-history-limits), in any mode.
- **Not supported:** the `safe` block tag, filters (`eth_newFilter`; poll `eth_getLogs` instead), and L2s on standard RPC endpoints.

## Troubleshooting

| Error | Fix |
|---|---|
| `doesn't have a source distribution or wheel for the current platform` | Use a supported platform; see [Run it](#run-it). |
| `Set CHAINSTACK_ENDPOINT in .env` or `KeyError: 'CHAINSTACK_ENDPOINT'` | Put your endpoint in `.env` and run with `--env-file .env`. |
| `All servers failed for request` | Your node, or Corpus Core's prover in `HYBRID`, didn't answer within 30 seconds or returned an error. Run again. |
| `Failed to handle light client updates` | Delete the saved sync state, `colibri_states` in your system temp folder or the folder in `C4_STATES_DIR`, and run again. |
| `node error` in a `tamper.py` verdict | The node didn't answer, so there was nothing to check. Run the case again. |

## License

[MIT](LICENSE). Colibri is a separate MIT-licensed project by Corpus Core.
