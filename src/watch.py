"""A deposit watcher: credit USDC transfers to one address, only from finalized blocks and only when
Colibri verified the full list of transfers. A failed check stops the watcher; it never credits
from an unverified response.

    uv run --env-file .env python src/watch.py                         # a busy Uniswap pool, last 10 finalized blocks
    uv run --env-file .env python src/watch.py 0xYourAddress           # deposits to your address
    uv run --env-file .env python src/watch.py 0xYourAddress follow    # keep watching until Ctrl+C

Reads CHAINSTACK_ENDPOINT and, if your node has a separate one, CHAINSTACK_BEACON_ENDPOINT from .env.
"""

import asyncio
import os
import re
import sys
from typing import Any
from urllib.parse import urlsplit

import colibri.client
from colibri import Colibri, ColibriError
from colibri.types import ProverMode

ENDPOINT = os.environ.get("CHAINSTACK_ENDPOINT", "")
BEACON = os.environ.get("CHAINSTACK_BEACON_ENDPOINT") or ENDPOINT
if not ENDPOINT.startswith("https://"):
    sys.exit("CHAINSTACK_ENDPOINT is missing or isn't an HTTPS URL. Paste your node's HTTPS endpoint into .env and run with: uv run --env-file .env python src/watch.py")

# Colibri prints the full endpoint URL when a request fails. Redact the auth token
# (the URL path) and any basic-auth password from everything Colibri prints.
SECRETS = [s for url in (ENDPOINT, BEACON) for s in (urlsplit(url).path.strip("/"), urlsplit(url).password) if s]


def redact(text: str) -> str:
    for secret in SECRETS:
        text = text.replace(secret, "***")
    return text


def redacting_print(*args, **kwargs):
    print(redact(" ".join(str(arg) for arg in args)), **kwargs)


colibri.client.print = redacting_print

USDC = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
UNISWAP_V3_USDC_ETH = "0x88e6A0c2dDD26FEEb64F039a2c41296FcB3f5640"  # a pool that receives USDC in most blocks, so the default run has deposits to show

ARGS = [arg for arg in sys.argv[1:] if arg != "follow"]
FOLLOW = "follow" in sys.argv[1:]
DEPOSIT_ADDRESS = ARGS[0] if ARGS else UNISWAP_V3_USDC_ETH
if len(ARGS) > 1 or not re.fullmatch(r"0x[0-9a-fA-F]{40}", DEPOSIT_ADDRESS):
    sys.exit("Usage: watch.py [0xDepositAddress] [follow]")

CATCH_UP = 10  # finalized blocks to read on start; a real service starts from its saved cursor
TRIES = 3
# Colibri raises the same ColibriError for every failure, so tell them apart by message. Two kinds are
# never tampering, and they can contain the words below: a server that didn't answer (the message ends
# with a path such as eth/v1/beacon/blocks/<slot>/root) and an error the node returned (it quotes the
# node, such as "distance to target block exceeds maximum proof window"). The words then mark a response
# that failed verification. The list is a heuristic: a rejection it misses is retried and then stops the
# watcher without credit, never accepted.
NOT_TAMPERING = ("All servers failed for request:", "Error when calling eth-rpc for")
REJECTED = ("proof", "root", "mismatch", "missing the log", "does not match", "invalid signature", "checkpoint signatures")


def is_rejected(message: str) -> bool:
    return not any(kind in message for kind in NOT_TAMPERING) and any(word in message for word in REJECTED)


async def verified(client: Colibri, method: str, params: list) -> Any:
    """Return a verified result, or stop the watcher. Never return an unverified one."""
    for attempt in range(1, TRIES + 1):
        try:
            return await client.rpc(method, params)
        except ColibriError as error:
            message = redact((str(error).splitlines() or ["(no message)"])[0])
            if is_rejected(message):
                # The node's data doesn't match the signed block header. Don't retry: page someone.
                sys.exit(f"ALERT: {method} failed verification: {message}\nNothing was credited from it.")
            if attempt == TRIES:
                sys.exit(f"{method} wasn't verified after {TRIES} tries: {message}\nStopped at the last verified block.")
            await asyncio.sleep(2 * attempt)  # a server didn't answer, or the node returned an error


async def finalized_block(client: Colibri) -> int:
    # "finalized" can't be reorged out. "latest" can: a deposit you credited there may disappear.
    return int((await verified(client, "eth_getBlockByNumber", ["finalized", False]))["number"], 16)


async def main() -> None:
    client = Colibri(
        chain_id=1,
        prover_mode=ProverMode.LOCAL,  # build every proof from your node. A service that runs longer than
        provers=[],  # a day should use HYBRID (drop provers=[]): see "Pick a mode" in the README
        eth_rpcs=[ENDPOINT],
        beacon_apis=[BEACON],
        logs_completeness=True,  # prove that no transfer was left out, not only that each one is real
    )
    to_deposit_address = "0x" + DEPOSIT_ADDRESS[2:].lower().rjust(64, "0")
    credited: set[tuple[str, str]] = set()  # (transaction hash, log index); a real service keeps this in its database
    total = 0

    finalized = await finalized_block(client)
    cursor = finalized - CATCH_UP  # the last block already processed; a real service saves it after every block
    print(f"Watching USDC deposits to {DEPOSIT_ADDRESS}. Finalized block: {finalized}")

    while True:
        while cursor < finalized:
            block = hex(cursor + 1)
            # Transfer(from, to, amount): topic 1 is the sender (any), topic 2 is the receiver.
            logs = await verified(
                client,
                "eth_getLogs",
                [{"address": USDC, "topics": [TRANSFER, None, to_deposit_address], "fromBlock": block, "toBlock": block}],
            )
            print(f"Block {cursor + 1}: {len(logs)} deposit(s)")
            for log in logs:
                key = (log["transactionHash"], log["logIndex"])
                if key in credited:  # the same block read twice, after a restart, must not credit twice
                    continue
                credited.add(key)
                amount = int(log["data"], 16)
                total += amount
                print(f"   credit {amount / 10**6:,.2f} USDC from 0x{log['topics'][1][-40:]} (tx {log['transactionHash']})")
            cursor += 1  # only after the whole block is credited
        if not FOLLOW:
            break
        await asyncio.sleep(60)  # a new block is finalized every 6.4 minutes, 32 blocks at a time
        finalized = await finalized_block(client)

    print(f"Credited {len(credited)} deposit(s), {total / 10**6:,.2f} USDC, through finalized block {cursor}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
