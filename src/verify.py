"""Verify recent Ethereum Mainnet answers from a Chainstack node with Colibri, without trusting the node.

    export CHAINSTACK_ENDPOINT=YOUR_CHAINSTACK_ENDPOINT
    export CHAINSTACK_BEACON_ENDPOINT=YOUR_CHAINSTACK_BEACON_ENDPOINT  # optional, defaults to CHAINSTACK_ENDPOINT
    uv run python src/verify.py
"""

import asyncio
import os
from urllib.parse import urlsplit

import colibri.client
from colibri import Colibri
from colibri.types import ProverMode

ENDPOINT = os.environ["CHAINSTACK_ENDPOINT"]
BEACON = os.environ.get("CHAINSTACK_BEACON_ENDPOINT", ENDPOINT)

# Colibri prints the full endpoint URL when a request fails. Redact the auth token
# (the last path segment) and any basic-auth password from everything Colibri prints.
SECRETS = [s for url in (ENDPOINT, BEACON) for s in (urlsplit(url).path.strip("/"), urlsplit(url).password) if s]


def redacting_print(*args, **kwargs):
    text = " ".join(str(arg) for arg in args)
    for secret in SECRETS:
        text = text.replace(secret, "***")
    print(text, **kwargs)


colibri.client.print = redacting_print

WALLET = "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045"  # vitalik.eth
WETH = "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2"
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"


async def main() -> None:
    client = Colibri(
        chain_id=1,
        prover_mode=ProverMode.LOCAL,  # build every proof from your Chainstack node
        provers=[],  # no Corpus Core prover
        eth_rpcs=[ENDPOINT],  # execution layer: eth_getProof, blocks, receipts
        beacon_apis=[BEACON],  # Beacon Chain endpoint: headers and light client updates
        logs_completeness=True,  # prove that eth_getLogs left nothing out
    )

    balance = await client.rpc("eth_getBalance", [WALLET, "latest"])
    print(f"Verified balance: {int(balance, 16) / 10**18:.4f} ETH")

    # A block a few slots behind the head, so its receipts and header are available everywhere.
    head = int(await client.rpc("eth_blockNumber", []), 16)
    block = hex(head - 5)
    logs = await client.rpc("eth_getLogs", [{"address": WETH, "topics": [TRANSFER], "fromBlock": block, "toBlock": block}])
    print(f"Verified WETH transfers in block {int(block, 16)}: {len(logs)}")


asyncio.run(main())
