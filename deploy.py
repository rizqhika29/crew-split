#!/usr/bin/env python3
"""Deploy CrewSplit to GenLayer Studio (studionet).

Usage:
    python deploy.py

Wallet resolution order:
    1. GENLAYER_PRIVATE_KEY environment variable
    2. ./.deploy_key            (key or address-only record)
    3. ../*/.deploy_key         (reuse a wallet that already lives next to the project)
    4. E:/Contract Gen Layer/work-reward-consensus/.deploy_key

The constructor takes (min_split_amount, max_crew_members) and they can be overridden
through the MIN_SPLIT_AMOUNT / MAX_CREW_MEMBERS environment variables. The defaults are
the values the on-chain suite asserts.
"""
import hashlib
import json
import os
import sys
import time
from pathlib import Path

from genlayer_py import create_account, create_client
from genlayer_py.chains import studionet

ROOT = Path(__file__).resolve().parent
CONTRACT_FILE = ROOT / "contracts" / "crew_split.py"
KEY_FILE = ROOT / ".deploy_key"
ENDPOINT = os.environ.get("GENLAYER_ENDPOINT", "https://studio.genlayer.com/api")

MIN_SPLIT_AMOUNT = int(os.environ.get("MIN_SPLIT_AMOUNT", "100"))
MAX_CREW_MEMBERS = int(os.environ.get("MAX_CREW_MEMBERS", "8"))
CONSTRUCTOR_ARGS = [MIN_SPLIT_AMOUNT, MAX_CREW_MEMBERS]
MAX_WAIT_SECONDS = 30


def find_private_key():
    raw = os.environ.get("GENLAYER_PRIVATE_KEY", "").strip().removeprefix("0x")
    if raw:
        return raw, "GENLAYER_PRIVATE_KEY"
    candidates = [Path(r"E:\Contract Gen Layer\work-reward-consensus\.deploy_key"), KEY_FILE]
    for path in candidates:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        key = str(data.get("key") or data.get("private_key") or "").strip().removeprefix("0x")
        if len(key) == 64 and all(ch in "0123456789abcdefABCDEF" for ch in key):
            return key, str(path)
    raise SystemExit("no wallet key found: set GENLAYER_PRIVATE_KEY")


def fee_override(client):
    estimate = client.estimate_transaction_fees()
    return {"distribution": estimate["distribution"], "feeValue": estimate["feeValue"]}


def install_transport(client):
    """Bound RPC requests and retry only reads; never replay transaction submission."""
    import requests
    provider = client.provider
    def request(method, params):
        readonly = method != "eth_sendRawTransaction"
        for attempt in range(3 if readonly else 1):
            remaining = getattr(client, "rpc_deadline", time.monotonic() + 20) - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("RPC deadline reached; inspect existing EVM tx " + str(getattr(client, "last_evm_hash", "unknown")))
            try:
                response = requests.post(provider.url, json={"jsonrpc":"2.0", "id":int(time.time()*1000),
                    "method":method, "params":params}, headers={"User-Agent":"genlayer-py", "Content-Type":"application/json"},
                    timeout=max(0.1,min(8,remaining)))
                response.raise_for_status()
                result = response.json()
                provider._raise_on_error(result,method)
                if method == "eth_sendRawTransaction":
                    client.last_evm_hash = result.get("result")
                return result
            except (requests.RequestException, ValueError):
                if not readonly or attempt == 2:
                    raise
                time.sleep(min(1,max(0,remaining-0.1)))
    provider.make_request = request
    return client


def main():
    key, source = find_private_key()
    account = create_account(bytes.fromhex(key))
    client = create_client(chain=studionet, account=account, endpoint=ENDPOINT)
    install_transport(client)
    client.rpc_deadline = time.monotonic() + MAX_WAIT_SECONDS
    code = CONTRACT_FILE.read_bytes()
    if not code.startswith(b'# {'):
        raise SystemExit("the contract must start with its Depends header")
    print("contract :", CONTRACT_FILE.name, "(%d bytes)" % len(code), flush=True)
    print("deployer :", account.address, flush=True)
    print("wallet   :", source, flush=True)
    print("args     :", CONSTRUCTOR_ARGS, flush=True)

    tx_hash = client.deploy_contract(
        code=code, args=CONSTRUCTOR_ARGS, account=account, fees=fee_override(client))
    print("tx       :", tx_hash, flush=True)
    deadline = time.monotonic() + MAX_WAIT_SECONDS
    receipt = {}
    while time.monotonic() < deadline:
        receipt = client.get_transaction(transaction_hash=tx_hash)
        outcome = str(receipt.get("txExecutionResultName") or "")
        state = (receipt.get("lifecycle") or {}).get("state")
        if outcome.startswith("FINISHED") and state in ("decided", "finalized", "canceled"):
            break
        time.sleep(min(2, max(0, deadline - time.monotonic())))
    outcome = receipt.get("txExecutionResultName") or "unknown"
    print("outcome  :", outcome, flush=True)
    if outcome != "FINISHED_WITH_RETURN":
        raise SystemExit("deployment not confirmed within 30s; inspect existing tx " + str(tx_hash) + ": " + str(receipt)[:2000])
    address = receipt.get("recipient") or receipt.get("to_address")
    if not address:
        raise SystemExit("deployment receipt has no contract address")

    record = {
        "source_sha256": hashlib.sha256(code).hexdigest(),
        "network": "studionet",
        "endpoint": ENDPOINT,
        "contract_address": address,
        "tx_hash": tx_hash,
        "constructor_args": CONSTRUCTOR_ARGS,
        "deployer": str(account.address),
        "wallet_source": source,
        "deployed_at": int(time.time()),
    }
    KEY_FILE.write_text(json.dumps(record, indent=2) + chr(10), encoding="utf-8")
    print("address  :", address, flush=True)
    print("explorer : https://explorer-studio.genlayer.com/address/" + address, flush=True)
    print("saved    :", KEY_FILE, flush=True)


if __name__ == "__main__":
    sys.exit(main())
