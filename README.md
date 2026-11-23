# Verify Ethereum RPC responses with Colibri

When your app asks an Ethereum node for a balance, a receipt or a list of events, the node just answers, and your app takes its word for it. This repo shows how to stop taking its word: with the [Colibri](https://github.com/corpus-core/colibri-stateless) light client, every answer from your Chainstack node comes with a cryptographic proof, and Colibri checks the proof before your app sees the value.

You'll run three short scripts:

| Script | What it shows |
|---|---|
| [`src/verify.py`](src/verify.py) | Verify a balance and a log search against your own node |
| [`src/catch_a_lie.py`](src/catch_a_lie.py) | Put a lying proxy between Colibri and your node, and watch Colibri reject the lie |
| [`src/lie_lab.py`](src/lie_lab.py) | Seven different lies, side by side: what a plain client believes and what Colibri does |

Tested on 2026-11-23 with `colibri-stateless` 3.1.1 against an Ethereum Mainnet Global Node on Chainstack.

```text
colibri-chainstack-tutorial/
├── src/
│   ├── verify.py        lesson 1
│   ├── catch_a_lie.py   lesson 2
│   └── lie_lab.py       lesson 3
├── .env.example         your endpoints go in .env, a copy of this file
├── pyproject.toml       dependencies, pinned
└── README.md            this guide
```

Run every command from the repo root.

## What you'll learn

- Why a plain JSON-RPC answer can't be checked, and what a proof adds.
- How Colibri ties a single value, like a balance, to a block header signed by Ethereum's validators.
- Which lies Colibri catches, which one it misses by default, and the option that closes the gap.
- How to keep your auth token out of logs when you use Colibri.

## Why a plain RPC answer isn't enough

A JSON-RPC answer is just data. `{"result": "0x5076..."}` looks the same whether it's true or not, and your app has no way to tell. That means you trust:

- **the node**, which can be buggy, out of sync, misconfigured, or compromised;
- **everything on the path**: load balancers, proxies, browser extensions, corporate networks;
- **one provider for many apps**: if a big provider serves bad data, every app on it believes it at once.

The classic fix is to run your own full node, which takes terabytes of disk and constant syncing. A light client like Colibri gets you most of that safety from a node you don't run yourself: you keep using a provider, but you stop trusting it.

## How Colibri checks an answer

Ethereum already commits to all of its data with hashes. Every block header holds a **state root** (one hash that covers every account balance, nonce and contract storage) and a **receipts root** (one hash that covers every transaction outcome and event in the block). A group of 512 validators, the **sync committee**, signs the block headers.

For each call your app makes, Colibri:

1. Fetches the data and its **Merkle proof** from your node: for a balance, `eth_getProof`; for logs, the block's receipts.
2. Fetches the beacon block from your node's Beacon Chain endpoint and checks the sync committee's signature over the header.
3. Checks that the block's execution payload, which holds the state root and the receipts root, belongs to that signed header.
4. Hashes the proof up to the state root or the receipts root. If the hashes match, Colibri returns the value. If not, it raises an error.

```mermaid
sequenceDiagram
    participant App
    participant Colibri
    participant Node as Chainstack node
    App->>Colibri: eth_getBalance(address)
    Colibri->>Node: eth_getProof(address)
    Colibri->>Node: beacon block and sync committee data
    Colibri->>Colibri: check signature, then hash the proof up to the state root
    Colibri-->>App: verified balance, or an error
```

A node that lies has two options, and both fail. It can change the plain JSON field and leave the proof alone, and Colibri ignores the field and reads the value from the proof. Or it can change the proof too, and the hashes stop matching. To get past Colibri, it would have to forge the sync committee's signatures, or trick Colibri about its starting point.

That starting point is the one thing Colibri has to trust: a recent **checkpoint** (a beacon block root). On first start, it fetches one from public checkpointz servers and saves its sync state in a local folder, so later runs continue from there. You can pin the starting point yourself with the `trusted_checkpoint` option.

## What you need

- A [Chainstack account](https://console.chainstack.com) with an Ethereum Mainnet node. A [Global Node](https://docs.chainstack.com/docs/global-elastic-node) works.
- [uv](https://docs.astral.sh/uv/), which installs Python 3.12 for you if needed.
- Linux x86_64, macOS 26 or later, or Windows x86_64. `colibri-stateless` ships prebuilt wheels for Python 3.12 and 3.14 on these platforms only.

## Set up

```bash
git clone <this repo>
cd colibri-chainstack-tutorial
uv sync
cp .env.example .env
```

Open `.env` and paste your node's endpoints. On Chainstack, open your node's **Access and credentials** tab and copy the HTTPS endpoint and the Beacon Chain endpoint. If your node shows one URL for both, set only `CHAINSTACK_ENDPOINT`.

`.env` is git-ignored: your endpoint URL contains your auth token, so it should never land in git.

## Lesson 1: verify a balance and a log search

```bash
uv run --env-file .env python src/verify.py
```

```text
Verified balance: 5.7996 ETH
Verified WETH transfers in block 26476760: 50
```

Your numbers will differ. Read [`src/verify.py`](src/verify.py): it's under 60 lines. The settings that matter are in the `Colibri(...)` call:

| Setting | What it does |
|---|---|
| `prover_mode=ProverMode.LOCAL` | Colibri builds every proof itself from your node. No third-party server sits between your app and your node. |
| `provers=[]` | No Corpus Core prover server at all. |
| `eth_rpcs=[ENDPOINT]` | Where proofs, blocks and receipts come from. |
| `beacon_apis=[BEACON]` | Where signed headers and sync committee data come from. |
| `logs_completeness=True` | Colibri also proves that the log search left nothing out. Lesson 3 shows why this matters. |

From your app's side, `client.rpc("eth_getBalance", ...)` looks like any RPC call. The difference: if it returns, the value was checked.

## Lesson 2: catch a lie

```bash
uv run --env-file .env python src/catch_a_lie.py
```

```text
Rejected: invalid full-receipts proof, receiptsRoot mismatch!
```

[`src/catch_a_lie.py`](src/catch_a_lie.py) starts a small web server on your machine that pretends to be your node. It forwards every request to your real node, but it removes one WETH transfer from the block's receipts before it hands them to Colibri. A plain client would report one transfer fewer and never know. Colibri rebuilds the receipts root from the edited receipts, gets a different hash than the one in the signed block header, and refuses to answer.

## Lesson 3: the lie lab

```bash
uv run --env-file .env python src/lie_lab.py                # every lie, about 30 seconds
uv run --env-file .env python src/lie_lab.py forged-proof   # one lie
```

[`src/lie_lab.py`](src/lie_lab.py) runs the same lying proxy with seven different lies. For each lie, it asks the same question three ways: straight from your node (the truth), as a plain client through the proxy, and through Colibri through the proxy. One lie from a run:

```text
== forged-proof: eth_getBalance
   The lie:          Raises the balance in the JSON answer and inside the account proof, so the two agree.
   True answer:      5.7996 ETH
   Plain client:     17.3288 ETH  ->  fooled
   Colibri:          rejected: invalid account proof on execution layer!  ->  caught
   Colibri asked for eth_getBlockByNumber x1, Beacon Chain: headers x1, Beacon Chain: blocks x2, eth_getProof x1
   Lesson:           A change inside the proof changes its hashes, and they no longer lead to the state root in the signed block header.
```

The summary from the same run:

| Lie | Plain client | Colibri |
|---|---|---|
| `fake-balance`: +1,000 ETH in the JSON field only | fooled | returns the true value |
| `forged-proof`: balance changed inside the proof too | fooled | rejects |
| `flipped-receipt`: a successful transaction shown as failed | fooled | rejects |
| `inflated-transfer`: a transfer amount ×10 in `eth_getLogs` | fooled | rejects |
| `hidden-log`: one transfer removed from `eth_getLogs` | fooled | **fooled** |
| `hidden-log-completeness`: the same lie, `logs_completeness` on | fooled | returns the true list |
| `hidden-log-everywhere`: removed from the receipts too, `logs_completeness` on | fooled | rejects |

Look at `hidden-log`. By default, Colibri proves that every log it returns is real, but not that the list is complete, so a node can quietly leave an event out. For a deposit watcher that's exactly the lie that hurts. With `logs_completeness=True`, Colibri stops using `eth_getLogs` and builds the list from the block's receipts, which are covered by the signed receipts root. Turn it on whenever a missing event matters.

The line `Colibri asked for` shows the real cost of verification: one verified balance takes a proof, a block, a header and two beacon blocks. That's why a verified call takes from under a second to a few seconds, while a plain call takes a fraction of a second.

## Try it yourself

1. Run `uv run --env-file .env python src/lie_lab.py hidden-log hidden-log-completeness`. It's the same lie twice, with different results. Before you read the lesson lines, explain why to yourself.
2. In `src/verify.py`, replace `WALLET` with your own address, or `WETH` with a token you hold.
3. Write your own lie: make the proxy add 1 to the `nonce` field of `eth_getProof`, and ask for `eth_getTransactionCount`. You need three small changes in `src/lie_lab.py`: a function like `add_1000_eth` that edits the nonce, a new `Lie(...)` entry in `LIES`, and a `"nonce"` question in `questions` inside `main()`. Guess first: does Colibri reject the answer or return the true nonce?

   <details><summary>Answer</summary>

   It returns the true nonce, for the same reason as `fake-balance`: Colibri reads the nonce from the account proof, not from the JSON field next to it.

   </details>

## What local mode can and can't do

- **Recent data works with your node alone.** Every script here reads a block about a minute old.
- **Older state is harder.** To prove a balance at an older block, the node has to rebuild that block's state, which can be slow. Colibri's Python client gives every request a fixed 30-second timeout. On Global Nodes, `eth_getProof` also only covers recent blocks; see [the `eth_getProof` limits](https://docs.chainstack.com/docs/limits).
- **Blocks from before the current sync committee period** (the committee changes about every 27 hours) need extra Beacon Chain data that standard beacon nodes don't serve. For those, Colibri's `HYBRID` mode gets block headers from Corpus Core's prover and the rest from your node.
- **Don't use `PROXY` mode with a Chainstack node.** In that mode, Colibri sends your endpoint URLs, including your auth token, to Corpus Core's prover server.

## Keep your auth token out of logs

The Colibri Python client prints the full endpoint URL when a request fails or times out ([issue #433](https://github.com/corpus-core/colibri-stateless/issues/433)), and a Chainstack endpoint URL contains your auth token. Every script in this repo replaces Colibri's `print` with a version that removes the token first:

```python
colibri.client.print = redacting_print
```

Copy that block from the top of [`src/verify.py`](src/verify.py) into your own code, before you create the `Colibri` client. A failed request then prints `https://ethereum-mainnet.core.chainstack.com/***/...` instead of your token. If a token reaches a log anyway, [rotate your node credentials](https://docs.chainstack.com/docs/manage-your-node#rotate-node-credentials).

## Words used here

| Term | Meaning |
|---|---|
| Merkle proof | The few hashes needed to show that one piece of data is part of a big structure summarized by a single root hash. |
| State root | One hash in each block header that covers every account and all contract storage at that block. |
| Receipts root | One hash in each block header that covers the outcome and events of every transaction in that block. |
| Sync committee | 512 validators that sign every block header. A light client checks their signature instead of re-running the chain. |
| Checkpoint | A recent beacon block root the client trusts as its starting point. |
| Light client | A client that checks proofs of chain data without storing or executing the whole chain. |

## Learn more

- [Colibri on GitHub](https://github.com/corpus-core/colibri-stateless) and [its documentation](https://corpus-core.gitbook.io/specification-colibri-stateless)
- [Merkle proofs and `eth_getProof`](https://docs.chainstack.com/docs/deep-dive-into-merkle-proofs-and-eth-getproof-ethereum-rpc-method)
- [Beacon Chain API reference](https://docs.chainstack.com/reference/beacon-chain)

## License

MIT. Colibri itself is a separate project by Corpus Core, with its own licenses.
