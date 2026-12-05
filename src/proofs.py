"""Build Colibri proofs with a Chainstack node, save them as files, and verify them in another
process that has no execution-layer endpoint. Then tamper with a proof and watch verification fail.

    uv run --env-file .env python src/proofs.py           # prove, then verify in a new process
    uv run --env-file .env python src/proofs.py prove     # only write the proofs to proofs/
    uv run --env-file .env python src/proofs.py verify    # only verify the proofs in proofs/

The prover is what a backend would run: it has the node. The verifier is what a client would run:
it gets a proof and the request, and needs only a Beacon Chain API and a checkpoint source to sync.
Verify before the next sync committee period (periods last about 27 hours): a proof from an earlier
period is signed by a committee that a standard beacon node can't sync back to.
Reads CHAINSTACK_ENDPOINT and, if your node has a separate one, CHAINSTACK_BEACON_ENDPOINT from .env.
"""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

import colibri.client
from colibri import Colibri, ColibriError, MemoryStorage
from colibri.types import ProverMode

ENDPOINT = os.environ.get("CHAINSTACK_ENDPOINT", "")
BEACON = os.environ.get("CHAINSTACK_BEACON_ENDPOINT") or ENDPOINT
if not ENDPOINT.startswith("https://"):
    sys.exit("CHAINSTACK_ENDPOINT is missing or isn't an HTTPS URL. Paste your node's HTTPS endpoint into .env and run with: uv run --env-file .env python src/proofs.py")

# Colibri prints the full endpoint URL when a request fails. Redact the auth token
# (the URL path) and any basic-auth password from everything Colibri prints.
SECRETS = [s for url in (ENDPOINT, BEACON) for s in (urlsplit(url).path.strip("/"), urlsplit(url).password) if s]


def redacting_print(*args, **kwargs):
    text = " ".join(str(arg) for arg in args)
    for secret in SECRETS:
        text = text.replace(secret, "***")
    print(text, **kwargs)


colibri.client.print = redacting_print

PROOFS = Path(__file__).resolve().parent.parent / "proofs"
WALLET = "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045"  # vitalik.eth
WETH = "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2"  # any other address
USDC = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"
BALANCE_OF_WALLET = "0x70a08231" + WALLET[2:].lower().rjust(64, "0")  # USDC.balanceOf(vitalik.eth)


async def prove() -> None:
    prover = Colibri(
        chain_id=1,
        prover_mode=ProverMode.LOCAL,
        provers=[],
        eth_rpcs=[ENDPOINT],  # execution layer: eth_getProof, eth_getCode, blocks
        beacon_apis=[BEACON],  # Beacon Chain endpoint: headers and light client updates
        include_code=True,  # put contract code in eth_call proofs, so the verifier never has to fetch it
        storage=MemoryStorage(),
    )
    block = hex(int(await prover.rpc("eth_blockNumber", []), 16) - 5)
    requests = {
        "balance": ["eth_getBalance", [WALLET, block]],
        "usdc": ["eth_call", [{"to": USDC, "data": BALANCE_OF_WALLET}, block]],
    }
    proofs = {name: await prover.create_proof(method, params) for name, (method, params) in requests.items()}
    PROOFS.mkdir(exist_ok=True)
    for name, proof in proofs.items():
        (PROOFS / f"{name}.bin").write_bytes(proof)
        print(f"Proved {requests[name][0]:15s} at block {int(block, 16)}: proofs/{name}.bin, {len(proof):,} bytes")
    (PROOFS / "requests.json").write_text(json.dumps(requests, indent=2))


async def verify() -> None:
    if not (PROOFS / "requests.json").exists():
        sys.exit("No proofs yet. Run: uv run --env-file .env python src/proofs.py prove")
    requests = json.loads((PROOFS / "requests.json").read_text())
    verifier = Colibri(
        chain_id=1,
        prover_mode=ProverMode.LOCAL,
        provers=[],
        eth_rpcs=[],  # no execution-layer endpoint: everything must come from the proof
        beacon_apis=[BEACON],  # only to sync the validators' signing keys
        storage=MemoryStorage(),
    )

    async def check(label: str, proof: bytes, method: str, params: list) -> None:
        try:
            result = await verifier.verify_proof(proof, method, params)
            print(f"{label:34s} verified: {int(result, 16):,}")
        except ColibriError as error:
            print(f"{label:34s} rejected: {str(error).splitlines()[0]}")

    balance, usdc = (PROOFS / "balance.bin").read_bytes(), (PROOFS / "usdc.bin").read_bytes()
    print("Verifier with no execution-layer endpoint:")
    await check("ETH balance of vitalik.eth (wei)", balance, *requests["balance"])
    await check("USDC of vitalik.eth (6 decimals)", usdc, *requests["usdc"])

    print("\nTampered proofs:")
    flipped = bytearray(balance)
    flipped[len(flipped) // 2] ^= 1  # flip one bit in the middle of the proof
    await check("balance proof, one bit flipped", bytes(flipped), *requests["balance"])
    method, (_, block) = requests["balance"]
    await check("balance proof, for another address", balance, method, [WETH, block])


def main() -> None:
    step = sys.argv[1] if len(sys.argv) > 1 else "all"
    if step not in ("prove", "verify", "all"):
        sys.exit("Usage: proofs.py [prove | verify]")
    if step in ("prove", "all"):
        asyncio.run(prove())
    if step == "verify":
        asyncio.run(verify())
    if step == "all":
        print(flush=True)
        if subprocess.run([sys.executable, __file__, "verify"]).returncode:  # a separate, fresh process
            sys.exit(1)


if __name__ == "__main__":
    main()
