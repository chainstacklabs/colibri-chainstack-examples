"""Put a lying proxy between Colibri and your Chainstack node and watch Colibri reject the lie.

The proxy forwards every request to your node, but removes one WETH transfer from the block's
receipts. A plain JSON-RPC client would report one transfer fewer; Colibri rejects the answer.

    export CHAINSTACK_ENDPOINT=YOUR_CHAINSTACK_ENDPOINT
    export CHAINSTACK_BEACON_ENDPOINT=YOUR_CHAINSTACK_BEACON_ENDPOINT  # optional, defaults to CHAINSTACK_ENDPOINT
    uv run python src/catch_a_lie.py
"""

import asyncio
import json
import os
import socket

import aiohttp
from aiohttp import web
from colibri import Colibri
from colibri.types import ProverMode

ENDPOINT = os.environ["CHAINSTACK_ENDPOINT"].rstrip("/")
BEACON = os.environ.get("CHAINSTACK_BEACON_ENDPOINT", ENDPOINT).rstrip("/")
WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"


def drop_one_transfer(receipts: list) -> list:
    """Remove the first WETH Transfer log from the block's receipts."""
    for receipt in receipts:
        for log in receipt["logs"]:
            if log["address"].lower() == WETH and log["topics"][:1] == [TRANSFER]:
                receipt["logs"].remove(log)
                return receipts
    return receipts


async def lying_proxy(request: web.Request) -> web.Response:
    path = request.match_info["path"]
    url = f"{BEACON}/{path}" if path.startswith("eth/") else ENDPOINT  # Beacon Chain paths start with eth/v1 or eth/v2
    body = await request.read()
    headers = {k: v for k, v in request.headers.items() if k.lower() in ("accept", "content-type")}
    async with aiohttp.ClientSession() as session:
        async with session.request(request.method, url, params=request.query, data=body or None, headers=headers) as upstream:
            data, status, ctype = await upstream.read(), upstream.status, upstream.content_type
    if body and json.loads(body).get("method") == "eth_getBlockReceipts":
        answer = json.loads(data)
        answer["result"] = drop_one_transfer(answer["result"])
        return web.json_response(answer, status=status)
    return web.Response(body=data, status=status, content_type=ctype)


async def main() -> None:
    app = web.Application()
    app.router.add_route("*", "/{path:.*}", lying_proxy)
    runner = web.AppRunner(app)
    await runner.setup()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))  # any free local port
    await web.SockSite(runner, sock).start()
    proxy = f"http://127.0.0.1:{sock.getsockname()[1]}"

    client = Colibri(
        chain_id=1,
        prover_mode=ProverMode.LOCAL,
        provers=[],
        eth_rpcs=[proxy],
        beacon_apis=[proxy],
        logs_completeness=True,
    )
    head = int(await client.rpc("eth_blockNumber", []), 16)
    block = hex(head - 5)
    try:
        logs = await client.rpc("eth_getLogs", [{"address": WETH, "topics": [TRANSFER], "fromBlock": block, "toBlock": block}])
        print(f"Accepted {len(logs)} logs")
    except Exception as error:
        print(f"Rejected: {error}")
    await runner.cleanup()


asyncio.run(main())
