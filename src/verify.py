"""Verify recent Ethereum Mainnet responses from a Chainstack node with Colibri, without trusting the node.

    uv run --env-file .env python src/verify.py                  # vitalik.eth
    uv run --env-file .env python src/verify.py 0xYourAddress    # any address

Reads CHAINSTACK_ENDPOINT and, if your node has a separate one, CHAINSTACK_BEACON_ENDPOINT from .env.
"""

import asyncio
import os
import re
import sys
from urllib.parse import urlsplit

import colibri.client
from colibri import Colibri
from colibri.types import ProverMode

ENDPOINT = os.environ.get("CHAINSTACK_ENDPOINT", "")
BEACON = os.environ.get("CHAINSTACK_BEACON_ENDPOINT") or ENDPOINT
if not ENDPOINT.startswith("https://"):
    sys.exit("CHAINSTACK_ENDPOINT is missing or isn't an HTTPS URL. Paste your node's HTTPS endpoint into .env and run with: uv run --env-file .env python src/verify.py")

# Colibri prints the full endpoint URL when a request fails. Redact the auth token
# (the URL path) and any basic-auth password from everything Colibri prints.
SECRETS = [s for url in (ENDPOINT, BEACON) for s in (urlsplit(url).path.strip("/"), urlsplit(url).password) if s]


def redacting_print(*args, **kwargs):
    text = " ".join(str(arg) for arg in args)
    for secret in SECRETS:
        text = text.replace(secret, "***")
    print(text, **kwargs)


colibri.client.print = redacting_print

VITALIK = "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045"  # vitalik.eth
WALLET = sys.argv[1] if len(sys.argv) > 1 else VITALIK
if not re.fullmatch(r"0x[0-9a-fA-F]{40}", WALLET):
    sys.exit("Pass an address as 0x followed by 40 hex characters, or no argument for vitalik.eth.")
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

    # A fixed block a few blocks behind the head, so both calls read the same block. "latest" works too.
    head = int(await client.rpc("eth_blockNumber", []), 16)
    block = hex(head - 5)
    print(f"Block {head - 5}")

    balance = await client.rpc("eth_getBalance", [WALLET, block])
    print(f"Verified balance of {WALLET}: {int(balance, 16) / 10**18:.4f} ETH")

    logs = await client.rpc("eth_getLogs", [{"address": WETH, "topics": [TRANSFER], "fromBlock": block, "toBlock": block}])
    print(f"Verified WETH transfers: {len(logs)}")


if __name__ == "__main__":
    asyncio.run(main())
