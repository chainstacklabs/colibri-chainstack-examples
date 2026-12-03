"""Tamper with your Chainstack node's responses through a local proxy and compare a plain client with Colibri.

Each case is one small edit that the proxy makes to the node's responses. For every case, the script
asks the same question three ways:

  1. straight from your node, which is the true value,
  2. as a plain JSON-RPC client, through the tampering proxy,
  3. through Colibri in local mode, through the same proxy.

    uv run --env-file .env python src/tamper.py                # every case
    uv run --env-file .env python src/tamper.py forged-proof   # one case
"""

import asyncio
import json
import os
import socket
import sys
from collections import Counter
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlsplit

import aiohttp
import colibri.client
from aiohttp import web
from colibri import Colibri, ColibriError
from colibri.types import ProverMode

ENDPOINT = os.environ.get("CHAINSTACK_ENDPOINT", "").rstrip("/")
BEACON = (os.environ.get("CHAINSTACK_BEACON_ENDPOINT") or ENDPOINT).rstrip("/")
if not ENDPOINT.startswith("https://"):
    sys.exit("CHAINSTACK_ENDPOINT is missing or isn't an HTTPS URL. Paste your node's HTTPS endpoint into .env and run with: uv run --env-file .env python src/tamper.py")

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

WALLET = "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045"  # vitalik.eth
WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
ETH = 10**18


# ----------------------------------------------------------------------------------------------
# The cases. Each edit takes a JSON-RPC method and its honest result, and returns the result the
# proxy hands back instead. Methods a case doesn't touch pass through unchanged.
# ----------------------------------------------------------------------------------------------


def add_1000_eth(method: str, result: Any) -> Any:
    if method == "eth_getBalance":
        return hex(int(result, 16) + 1000 * ETH)
    if method == "eth_getProof":
        # Only the plain "balance" field changes. The Merkle proof next to it stays honest.
        return {**result, "balance": hex(int(result["balance"], 16) + 1000 * ETH)}
    return result


def forged_digits(value: str) -> tuple[str, str]:
    """Return the balance as even-length hex digits, and a different number with the same length.

    The proof stores the balance as RLP bytes, so the forged number must keep the same length,
    or the proof would fail to decode before Colibri even checks its hashes."""
    old = value[2:].rjust(len(value[2:]) + len(value[2:]) % 2, "0")
    return old, ("f" if old[0] != "f" else "e") + old[1:]


def forge_proof(method: str, result: Any) -> Any:
    if method == "eth_getBalance":
        return "0x" + forged_digits(result)[1].lstrip("0")
    if method == "eth_getProof":
        # Rewrite the balance in the JSON field and inside the account leaf of the proof, so they agree.
        old, new = forged_digits(result["balance"])
        leaf = result["accountProof"][-1]
        proof = [*result["accountProof"][:-1], leaf.replace(old, new, 1)]
        return {**result, "balance": "0x" + new.lstrip("0"), "accountProof": proof}
    return result


def flip(receipt: dict) -> dict:
    return {**receipt, "status": "0x0" if receipt["status"] == "0x1" else "0x1"}


def flip_status(method: str, result: Any) -> Any:
    if method == "eth_getTransactionReceipt":
        return flip(result)
    if method == "eth_getBlockReceipts":
        return [flip(receipt) for receipt in result]
    return result


def inflate_transfer(method: str, result: Any) -> Any:
    if method == "eth_getLogs" and result:
        first = {**result[0], "data": hex(int(result[0]["data"], 16) * 10)}
        return [first, *result[1:]]
    return result


def is_weth_transfer(log: dict) -> bool:
    return log["address"].lower() == WETH and log["topics"][:1] == [TRANSFER]


def hide_log(method: str, result: Any) -> Any:
    if method == "eth_getLogs" and result:
        return result[1:]  # the first WETH transfer in the block disappears
    return result


def hide_log_everywhere(method: str, result: Any) -> Any:
    if method == "eth_getBlockReceipts":
        # Remove the same transfer from its receipt, so eth_getLogs and the receipts agree.
        for receipt in result:
            for log in receipt["logs"]:
                if is_weth_transfer(log):
                    receipt["logs"].remove(log)
                    return result
    return hide_log(method, result)


@dataclass
class Case:
    name: str
    question: str  # "balance", "receipt" or "logs"
    edit: Callable[[str, Any], Any]
    what_it_does: str
    why: str
    logs_completeness: bool = False


CASES = [
    Case(
        "fake-balance", "balance", add_1000_eth,
        "Adds 1,000 ETH to the balance in the JSON response and leaves the Merkle proof alone.",
        "Colibri reads the balance out of the proof, so the edited JSON field never reaches your app.",
    ),
    Case(
        "forged-proof", "balance", forge_proof,
        "Changes the balance in the JSON response and inside the account proof, so the two agree.",
        "A change inside the proof changes its hashes, and they no longer lead to the state root "
        "in the signed block header.",
    ),
    Case(
        "flipped-receipt", "receipt", flip_status,
        "Flips the status of a transaction (success to failed, or back), in its receipt and in the block's receipts.",
        "Receipts hash up to the receipts root in the signed block header, so a flipped status breaks the proof.",
    ),
    Case(
        "inflated-transfer", "logs", inflate_transfer,
        "Multiplies the amount of the first WETH transfer by 10 in eth_getLogs. Receipts stay honest.",
        "Colibri checks every log against the receipt it came from, and the edited log isn't in any receipt.",
    ),
    Case(
        "hidden-log", "logs", hide_log,
        "Removes one WETH transfer from eth_getLogs. logs_completeness is off.",
        "Without logs_completeness, Colibri proves that each returned log is real, not that none is missing. "
        "A hidden deposit goes unnoticed.",
    ),
    Case(
        "hidden-log-completeness", "logs", hide_log,
        "The same edit as hidden-log, with logs_completeness on.",
        "With logs_completeness on, Colibri ignores eth_getLogs and builds the list from the block's receipts, "
        "so the hidden transfer comes back.",
        logs_completeness=True,
    ),
    Case(
        "hidden-log-everywhere", "logs", hide_log_everywhere,
        "Removes one WETH transfer from eth_getLogs and from the block's receipts. logs_completeness is on.",
        "The edited receipts no longer hash to the receipts root in the signed block header, "
        "so Colibri rejects the response.",
        logs_completeness=True,
    ),
]


# ----------------------------------------------------------------------------------------------
# The tampering proxy: forwards every request to your node, applies the active case's edit to the
# response, and counts what it was asked for.
# ----------------------------------------------------------------------------------------------


class TamperingProxy:
    def __init__(self, session: aiohttp.ClientSession):
        self.session = session
        self.case: Case | None = None
        self.asked: Counter = Counter()

    async def handle(self, request: web.Request) -> web.Response:
        path = request.match_info["path"]
        is_beacon = path.startswith("eth/")  # Beacon Chain paths start with eth/v1 or eth/v2
        url = f"{BEACON}/{path}" if is_beacon else ENDPOINT
        body = await request.read()
        headers = {k: v for k, v in request.headers.items() if k.lower() in ("accept", "content-type")}
        try:
            async with self.session.request(request.method, url, params=request.query, data=body or None, headers=headers) as upstream:
                data, status, ctype = await upstream.read(), upstream.status, upstream.content_type
        except aiohttp.ClientError:
            return web.Response(status=502, text="request to the node failed")  # no URL: it holds the token

        if is_beacon:
            # eth/v2/beacon/blocks/head -> "Beacon Chain: blocks"
            parts = path.split("/")
            self.asked[f"Beacon Chain: {parts[3] if len(parts) > 3 else path}"] += 1
            return web.Response(body=data, status=status, content_type=ctype)

        try:
            calls, answer = json.loads(body), json.loads(data)
        except ValueError:
            return web.Response(body=data, status=status, content_type=ctype)
        if isinstance(calls, list):  # a batch: match each reply to its call by id, not by position
            replies = {reply.get("id"): reply for reply in answer if isinstance(reply, dict)} if isinstance(answer, list) else {}
            pairs = [(call, replies.get(call.get("id"))) for call in calls]
        else:
            pairs = [(calls, answer)]
        for call, reply in pairs:
            self.asked[call["method"]] += 1
            if self.case and isinstance(reply, dict) and reply.get("result") is not None:
                reply["result"] = self.case.edit(call["method"], reply["result"])
        return web.json_response(answer, status=status)


async def plain_call(session: aiohttp.ClientSession, url: str, method: str, params: list) -> Any:
    """What an app without verification does: send the request and believe the response."""
    async with session.post(url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}) as response:
        if response.status != 200:
            # No URL in the message: it holds the token.
            raise SystemExit(f"{method}: the node responded with HTTP {response.status}")
        reply = await response.json(content_type=None)
        if not isinstance(reply, dict) or "result" not in reply:
            error = reply.get("error") if isinstance(reply, dict) else reply
            raise SystemExit(f"{method}: the node returned an error: {redact(str(error))}")
        return reply["result"]


def describe(result: Any) -> str:
    """A short, comparable summary of a response."""
    if isinstance(result, str):
        value = int(result, 16)
        return f"{value / ETH:,.4f} ETH" if value > 10**12 else str(value)  # small numbers, like a nonce, as-is
    if isinstance(result, dict):
        return "status 1 (success)" if result["status"] == "0x1" else "status 0 (failed)"
    total = sum(int(log["data"], 16) for log in result) / ETH
    return f"{len(result)} transfers, {total:,.4f} WETH"


async def main() -> None:
    names = sys.argv[1:] or [case.name for case in CASES]
    unknown = set(names) - {case.name for case in CASES}
    if unknown:
        sys.exit(f"Unknown case: {', '.join(sorted(unknown))}. Pick from: {', '.join(case.name for case in CASES)}")

    async with aiohttp.ClientSession() as session:
        proxy = TamperingProxy(session)
        app = web.Application()
        app.router.add_route("*", "/{path:.*}", proxy.handle)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))  # any free local port
        await web.SockSite(runner, sock).start()
        proxy_url = f"http://127.0.0.1:{sock.getsockname()[1]}"

        def weth_transfers(block: str) -> dict:
            return {"address": WETH, "topics": [TRANSFER], "fromBlock": block, "toBlock": block}

        # A fixed block a few blocks behind the head, so the node, the plain client and Colibri all read
        # the same block. The log cases edit or hide the first WETH transfer, so the block needs at least
        # two of them and a first amount above zero; otherwise the edit would change nothing and the case
        # would look like a pass.
        head = int(await plain_call(session, ENDPOINT, "eth_blockNumber", []), 16)
        for number in range(head - 5, head - 25, -1):
            transfers = await plain_call(session, ENDPOINT, "eth_getLogs", [weth_transfers(hex(number))])
            if len(transfers) >= 2 and int(transfers[0]["data"], 16):
                break
        else:
            sys.exit("No block with two WETH transfers among 20 recent blocks. Run again.")
        block, first_tx = hex(number), transfers[0]["transactionHash"]
        questions = {
            "balance": ("eth_getBalance", [WALLET, block]),
            "receipt": ("eth_getTransactionReceipt", [first_tx]),
            "logs": ("eth_getLogs", [weth_transfers(block)]),
        }
        print(f"Block {number}. Colibri runs in local mode: every proof comes from your node, through the proxy.")

        summary = []
        for case in (case for case in CASES if case.name in names):
            method, params = questions[case.question]
            truth = describe(await plain_call(session, ENDPOINT, method, params))

            proxy.case = case
            plain = describe(await plain_call(session, proxy_url, method, params))

            proxy.asked.clear()
            client = Colibri(
                chain_id=1,
                prover_mode=ProverMode.LOCAL,
                provers=[],
                eth_rpcs=[proxy_url],
                beacon_apis=[proxy_url],
                logs_completeness=case.logs_completeness,
            )
            try:
                result = await asyncio.wait_for(client.rpc(method, params), timeout=120)
            except asyncio.TimeoutError:
                verified, verdict = "no response from the node in 120 seconds", "node error"
            except ColibriError as error:
                message = (redact(str(error)).splitlines() or ["(no message)"])[0]
                if "All servers failed" in message:
                    # The node itself didn't respond (an outage or a timeout), so there's no proof to judge.
                    verified, verdict = f"no response from the node: {message}", "node error"
                else:
                    verified, verdict = f"rejected: {message}", "caught"
            else:
                verified = describe(result)
                verdict = "true value" if verified == truth else "FOOLED"
            proxy.case = None
            plain_verdict = "fooled" if plain != truth else "not affected"

            print(f"\n== {case.name}: {method}")
            print(f"   Tampering:        {case.what_it_does}")
            print(f"   True value:       {truth}")
            print(f"   Plain client:     {plain}  ->  {plain_verdict}")
            print(f"   Colibri:          {verified}  ->  {verdict}")
            print(f"   Requests:         {', '.join(f'{name} x{count}' for name, count in proxy.asked.items())}")
            print(f"   Why:              {case.why}")
            summary.append((case.name, plain_verdict, verdict))

        await runner.cleanup()

    print("\nSummary")
    print(f"   {'case':<26}{'plain client':<16}Colibri")
    for name, plain_verdict, colibri_verdict in summary:
        print(f"   {name:<26}{plain_verdict:<16}{colibri_verdict}")


if __name__ == "__main__":
    asyncio.run(main())
