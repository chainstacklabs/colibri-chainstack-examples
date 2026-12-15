"""Compare Colibri's prover modes with a Chainstack node: time per verified call, and the requests
sent to each server. Also shows parallel calls and a warm start from a saved sync state.

    uv run --env-file .env python src/modes.py

Takes about 40 seconds. Each mode runs in its own process: Colibri keeps its sync state per process.
Reads CHAINSTACK_ENDPOINT and, if your node has a separate one, CHAINSTACK_BEACON_ENDPOINT from .env.
"""

import asyncio
import os
import subprocess
import sys
import tempfile
import time
import types
from collections import Counter
from urllib.parse import urlsplit

import aiohttp
import colibri.client
from colibri import Colibri, ColibriError, DefaultStorage
from colibri.types import ProverMode

ENDPOINT = os.environ.get("CHAINSTACK_ENDPOINT", "")
BEACON = os.environ.get("CHAINSTACK_BEACON_ENDPOINT") or ENDPOINT
if not ENDPOINT.startswith("https://"):
    sys.exit("CHAINSTACK_ENDPOINT is missing or isn't an HTTPS URL. Paste your node's HTTPS endpoint into .env and run with: uv run --env-file .env python src/modes.py")

# Colibri prints the full endpoint URL when a request fails. Redact the auth token
# (the URL path) and any basic-auth password from everything Colibri prints.
SECRETS = [s for url in (ENDPOINT, BEACON) for s in (urlsplit(url).path.strip("/"), urlsplit(url).password) if s]


def redacting_print(*args, **kwargs):
    text = " ".join(str(arg) for arg in args)
    for secret in SECRETS:
        text = text.replace(secret, "***")
    print(text, **kwargs)


colibri.client.print = redacting_print

# Count the HTTP requests Colibri makes, by server. Colibri opens its own aiohttp sessions, so give
# it a ClientSession that reports every request, answered or failed. Only Colibri's copy of aiohttp changes.
REQUESTS: Counter = Counter()
CHAINSTACK_HOSTS = {urlsplit(ENDPOINT).hostname, urlsplit(BEACON).hostname}


async def count_request(session, context, params) -> None:
    host = params.url.host
    REQUESTS["Chainstack" if host in CHAINSTACK_HOSTS else host] += 1


TRACE = aiohttp.TraceConfig()
TRACE.on_request_end.append(count_request)
TRACE.on_request_exception.append(count_request)
colibri.client.aiohttp = types.SimpleNamespace(
    **{**vars(aiohttp), "ClientSession": lambda *args, **kwargs: aiohttp.ClientSession(*args, trace_configs=[TRACE], **kwargs)}
)

WALLET = "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045"  # vitalik.eth
USDC = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"
BALANCE_OF_WALLET = "0x70a08231" + WALLET[2:].lower().rjust(64, "0")  # USDC.balanceOf(vitalik.eth)
ACCOUNTS = [
    WALLET,
    USDC,
    "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2",  # WETH
    "0x00000000219ab540356cBB839Cbe05303d7705Fa",  # beacon deposit contract
    "0xae7ab96520DE3A18E5e111B5EaAb095312D7fE84",  # Lido stETH
    "0xBE0eB53F46cd790Cd13851d5EFf43D12404d33E8",  # Binance: Cold Wallet 7
]

MODES = {
    "local": "every proof built from your node; no prover server",
    "hybrid": "block headers from Corpus Core's prover, state from your node",
    "light-client": "hybrid with start_light_client(), a task that keeps the latest header warm",
}


async def timed(label: str, coro) -> None:
    REQUESTS.clear()
    start = time.perf_counter()
    try:
        await coro
        servers = ", ".join(f"{host} {count}" for host, count in REQUESTS.most_common()) or "no requests"
    except ColibriError as error:  # a server that doesn't answer fails one row, not the whole comparison
        servers = f"failed: {str(error).splitlines()[0]}"
    print(f"   {label:30s} {time.perf_counter() - start:5.1f}s   {servers}")


def make_client(mode: str, state_dir: str) -> Colibri:
    if mode == "local":
        settings = {"prover_mode": ProverMode.LOCAL, "provers": []}
    elif mode == "hybrid":
        settings = {"prover_mode": ProverMode.HYBRID}  # default provers: Corpus Core
    else:
        settings = {"prover_mode": ProverMode.LIGHT_CLIENT}  # same as HYBRID for rpc()
    # A folder per run, so every mode starts from an empty sync state.
    return Colibri(chain_id=1, eth_rpcs=[ENDPOINT], beacon_apis=[BEACON], storage=DefaultStorage(state_dir), **settings)


async def run_mode(mode: str, state_dir: str) -> None:
    print(f"\n== {mode}: {MODES[mode]}")
    client = make_client(mode, state_dir)
    await timed("first sync (eth_blockNumber)", client.rpc("eth_blockNumber", []))
    if mode == "light-client":
        await client.start_light_client()  # fetches the latest header now and every 12 seconds
        try:
            await asyncio.sleep(13)  # a new block, already fetched by the task
            await timed("eth_blockNumber, 13s later", client.rpc("eth_blockNumber", []))
            await timed("eth_getBalance", client.rpc("eth_getBalance", [WALLET, "latest"]))
        finally:
            client.stop_light_client()
        return
    if mode == "hybrid":
        await asyncio.sleep(13)  # a new block, so the header has to be fetched
        await timed("eth_blockNumber, 13s later", client.rpc("eth_blockNumber", []))
    await timed("eth_getBalance", client.rpc("eth_getBalance", [WALLET, "latest"]))
    await timed("eth_call (USDC balanceOf)", client.rpc("eth_call", [{"to": USDC, "data": BALANCE_OF_WALLET}, "latest"]))

    # The same block for all six, so the sequential and the parallel runs do the same work.
    block = hex(int(await client.rpc("eth_blockNumber", []), 16) - 3)

    async def one_by_one() -> None:
        for account in ACCOUNTS:
            await client.rpc("eth_getBalance", [account, block])

    await timed("6 balances, one by one", one_by_one())
    await timed("6 balances, asyncio.gather", asyncio.gather(*(client.rpc("eth_getBalance", [a, block]) for a in ACCOUNTS)))


async def warm_start(state_dir: str) -> None:
    print("\n== local again, from the sync state that the local run saved")
    client = make_client("local", state_dir)
    await timed("first call (eth_getBalance)", client.rpc("eth_getBalance", [WALLET, "latest"]))


def main() -> None:
    if len(sys.argv) == 3:  # child process: one mode
        mode, state_dir = sys.argv[1:]
        asyncio.run(warm_start(state_dir) if mode == "warm" else run_mode(mode, state_dir))
        return
    for mode in MODES:
        with tempfile.TemporaryDirectory() as state_dir:  # empty sync state: a cold start
            for step in (mode, "warm") if mode == "local" else (mode,):
                if subprocess.run([sys.executable, __file__, step, state_dir]).returncode:
                    sys.exit(1)


if __name__ == "__main__":
    main()
