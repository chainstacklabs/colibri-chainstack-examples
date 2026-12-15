"""Verified contract reads from a Chainstack node with Colibri: a price feed, a DEX pool, ENS, a token
balance, a reverted call and a simulated transaction.

    uv run --env-file .env python src/contracts.py

Reads CHAINSTACK_ENDPOINT and, if your node has a separate one, CHAINSTACK_BEACON_ENDPOINT from .env.
"""

import asyncio
import os
import sys
import time
from urllib.parse import urlsplit

import colibri.client
from colibri import Colibri, RevertError
from colibri.types import ProverMode

ENDPOINT = os.environ.get("CHAINSTACK_ENDPOINT", "")
BEACON = os.environ.get("CHAINSTACK_BEACON_ENDPOINT") or ENDPOINT
if not ENDPOINT.startswith("https://"):
    sys.exit("CHAINSTACK_ENDPOINT is missing or isn't an HTTPS URL. Paste your node's HTTPS endpoint into .env and run with: uv run --env-file .env python src/contracts.py")

# Colibri prints the full endpoint URL when a request fails. Redact the auth token
# (the URL path) and any basic-auth password from everything Colibri prints.
SECRETS = [s for url in (ENDPOINT, BEACON) for s in (urlsplit(url).path.strip("/"), urlsplit(url).password) if s]


def redacting_print(*args, **kwargs):
    text = " ".join(str(arg) for arg in args)
    for secret in SECRETS:
        text = text.replace(secret, "***")
    print(text, **kwargs)


colibri.client.print = redacting_print

# ENS Universal Resolver: resolves any name, whether it lives in ENSv2 or in the legacy ENSv1 registry.
ENS_UNIVERSAL_RESOLVER = "0xeEeEEEeE14D718C2B47D9923Deab1335E144EeEe"
CHAINLINK_ETH_USD = "0x5f4eC3Df9cbd43714FE2740f5E3616155c5b8419"
UNISWAP_V2_USDC_WETH = "0xB4e16d0168e52d35CaCD2c6185b44281Ec28C9Dc"
USDC = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"
WETH = "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2"

# Function selectors: the first 4 bytes of keccak256 of the function signature.
RESOLVE = "0x9061b923"  # resolve(bytes,bytes)
ADDR = "0x3b3b57de"  # addr(bytes32)
LATEST_ROUND_DATA = "0xfeaf968c"  # latestRoundData()
GET_RESERVES = "0x0902f1ac"  # getReserves()
BALANCE_OF = "0x70a08231"  # balanceOf(address)
TRANSFER = "0xa9059cbb"  # transfer(address,uint256)
DEPOSIT = "0xd0e30db0"  # deposit()
ERROR_STRING = "08c379a0"  # Error(string), the standard revert reason


def word(address: str) -> str:
    """An address as a 32-byte ABI argument."""
    return address.lower().removeprefix("0x").rjust(64, "0")


def words(hex_data: str) -> list[int]:
    """ABI-encoded return data as a list of 32-byte integers."""
    data = hex_data.removeprefix("0x")
    return [int(data[i : i + 64], 16) for i in range(0, len(data), 64)]


def dynamic(data: bytes) -> str:
    """A bytes value as an ABI argument: its length, then the bytes padded to 32-byte words."""
    return len(data).to_bytes(32).hex() + data.hex().ljust(-(-len(data) // 32) * 64, "0")


def dns_encode(name: str) -> bytes:
    """A name in DNS wire format, as the Universal Resolver takes it: each label prefixed with its length."""
    return b"".join(bytes([len(label)]) + label.encode() for label in name.split(".")) + b"\0"


def revert_reason(data: str) -> str:
    """Decode an Error(string) revert. Custom Solidity errors are left as hex."""
    raw = bytes.fromhex(data.removeprefix("0x"))
    if raw[:4].hex() != ERROR_STRING:
        return data
    length = int.from_bytes(raw[36:68])
    return raw[68 : 68 + length].decode(errors="replace")


async def keccak(client: Colibri, data: bytes) -> bytes:
    # web3_sha3 is a LOCAL method: Colibri computes it without a request.
    return bytes.fromhex((await client.rpc("web3_sha3", ["0x" + data.hex()])).removeprefix("0x"))


async def namehash(client: Colibri, name: str) -> str:
    """ENS name hash (EIP-137)."""
    node = bytes(32)
    for label in reversed(name.split(".")):
        node = await keccak(client, node + await keccak(client, label.encode()))
    return node.hex()


async def main() -> None:
    client = Colibri(
        chain_id=1,
        prover_mode=ProverMode.LOCAL,  # build every proof from your Chainstack node
        provers=[],  # no Corpus Core prover
        eth_rpcs=[ENDPOINT],  # execution layer: eth_getProof, eth_getCode, blocks
        beacon_apis=[BEACON],  # Beacon Chain endpoint: headers and light client updates
    )

    # One fixed block for every read, so the numbers are consistent with each other.
    head = int(await client.rpc("eth_blockNumber", []), 16)
    block = hex(head - 5)
    print(f"Block {head - 5}\n")

    async def call(to: str, data: str) -> str:
        # eth_call runs the contract code locally, on state that Colibri proves with eth_getProof.
        return await client.rpc("eth_call", [{"to": to, "data": data}, block])

    # ENS: the Universal Resolver finds the name's resolver and calls addr(node) on it, in one verified
    # call. It returns (bytes result, address resolver). A name resolved offchain reverts with
    # OffchainLookup (EIP-3668) instead; this example doesn't follow it.
    name = dns_encode("vitalik.eth")
    query = bytes.fromhex(ADDR[2:] + await namehash(client, "vitalik.eth"))
    args = (64).to_bytes(32).hex() + (64 + len(dynamic(name)) // 2).to_bytes(32).hex() + dynamic(name) + dynamic(query)
    try:
        resolved = await call(ENS_UNIVERSAL_RESOLVER, RESOLVE + args)
    except RevertError as error:
        sys.exit(f"vitalik.eth didn't resolve at this block: {error.data}")
    result_offset = words(resolved)[0] * 2 + 2  # in hex characters, after "0x"
    wallet = "0x" + resolved[result_offset + 64 : result_offset + 128][-40:]
    if len(wallet) != 42 or int(wallet, 16) == 0:
        sys.exit("vitalik.eth has no address at this block.")
    print(f"ENS vitalik.eth:          {wallet}")

    # Independent reads run in parallel. Each one takes a few round trips to your node.
    price_feed, reserves, usdc = await asyncio.gather(
        call(CHAINLINK_ETH_USD, LATEST_ROUND_DATA),
        call(UNISWAP_V2_USDC_WETH, GET_RESERVES),
        call(USDC, BALANCE_OF + word(wallet)),
    )

    # A verified price can still be old: the feed updates on a 0.5% move or every hour. Check its age.
    _, answer, _, updated_at, _ = words(price_feed)
    print(f"Chainlink ETH/USD:        ${answer / 10**8:,.2f}, updated {(time.time() - updated_at) / 60:.0f} min ago")

    usdc_reserve, weth_reserve, _ = words(reserves)
    usdc_reserve, weth_reserve = usdc_reserve / 10**6, weth_reserve / 10**18
    print(f"Uniswap V2 USDC/WETH:     {usdc_reserve:,.0f} USDC / {weth_reserve:,.2f} WETH = ${usdc_reserve / weth_reserve:,.2f} per ETH")

    print(f"USDC of vitalik.eth:      {words(usdc)[0] / 10**6:,.2f} USDC")

    # A call that reverts raises RevertError. The revert itself is verified: the EVM ran the code on
    # proven state and it reverted. RevertError.data holds the ABI-encoded reason.
    too_much = "f" * 64
    try:
        await client.rpc("eth_call", [{"from": wallet, "to": USDC, "data": TRANSFER + word(WETH) + too_much}, block])
        print("Oversized USDC transfer:  did not revert")
    except RevertError as error:
        print(f"Oversized USDC transfer:  reverted: {revert_reason(error.data)}")

    # colibri_simulateTransaction runs a transaction on proven state and returns what it would do:
    # status, gas, decoded logs, a call trace and the state it would change. Nothing is sent.
    sim = await client.rpc(
        "colibri_simulateTransaction",
        [{"from": wallet, "to": WETH, "value": hex(10**16), "data": DEPOSIT}, block],
    )
    status = "success" if sim["status"] == "0x1" else "reverted"
    print(f"Simulated WETH deposit:   {status}, {int(sim['gasUsed'], 16):,} gas")
    for log in sim["logs"]:
        # Colibri decodes the logs of contracts it knows; for others, only log["raw"] is reliable.
        inputs = log.get("inputs", [])
        fields = ", ".join(f"{f['name']}={int(f['value'], 16) if f['type'].startswith('uint') else f['value']}" for f in inputs)
        print(f"   log {log.get('name', 'unknown')}({fields}) from {log['raw']['address']}")
    for change in sim["stateChanges"]:
        print(f"   changes {change['address']}: {len(change['storage'])} storage slot(s)")


if __name__ == "__main__":
    asyncio.run(main())
