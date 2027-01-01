"""Run inside the FirstReturn kit. Each action opens an independent local process."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def call(name, args, data):
    raw = subprocess.check_output(
        [sys.executable, "-I", "-B", "-S", ROOT / name, *args],
        input=json.dumps(data).encode(),
        timeout=10,
    )
    return json.loads(raw)


def check(ok):
    if not ok:
        raise RuntimeError("unexpected local result")


def load(path):
    uri = "offerwatch://local/first-return"
    commands = [
        (
            "initialize",
            {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "local", "version": "1"},
            },
        ),
        ("notifications/initialized", {}),
        ("resources/list", {}),
        ("resources/read", {"uri": uri}),
    ]
    requests = [
        {"jsonrpc": "2.0", "method": m, "params": v} | ({"id": n} if n != 1 else {})
        for n, (m, v) in enumerate(commands)
    ]
    out = subprocess.check_output(
        [sys.executable, "-I", "-B", "-S", ROOT / "ReturnMCP.py", path],
        timeout=10,
        input="".join(json.dumps(r) + "\n" for r in requests).encode(),
    )
    init, listing, read = map(json.loads, out.splitlines())
    check(init["result"]["capabilities"] == {"resources": {}})
    check([r["uri"] for r in listing["result"]["resources"]] == [uri])
    return json.loads(read["result"]["contents"][0]["text"])


def demo():
    with tempfile.TemporaryDirectory() as td:
        db = Path(td) / "local.sqlite"
        path = Path(td) / "public.json"
        row = json.loads((ROOT / "firstreturn.json").read_bytes())
        selected = call("Prices.py", ["choose"], row)
        page = call("Prices.py", ["compact"], selected)
        path.write_text(json.dumps(page))
        scope = {k: row[k] for k in ("store", "sku")}
        states = []

        def save(r):
            states.append(r["status"])
            return r

        save(
            call(
                "Return.py",
                ["start", db],
                scope | {"seq": 1, "price": 105000, "cap": 110000},
            )
        )
        current = load(path)
        check(current == page)
        save(call("Return.py", ["resume", db], {"page": current}))
        quote = scope | {
            "currency": "KRW",
            "last": 3,
            "status": 201,
            "amount": 110000,
            "units": 1,
            "validUntil": 2000,
        }
        req = {"page": current, "quote": quote, "now": 1500}
        save(call("Return.py", ["resume", db], req))
        # Ignore the previous output as if the receiving process had disappeared.
        save(call("Return.py", ["resume", db], req | {"now": 1550}))
        req = req | {
            "page": load(path),
            "quote": quote | {"validUntil": 2400},
            "now": 1600,
        }
        recovered = save(call("Inbox.py", [db], req))
        check(recovered["card"]["amount"] == 110000)
        save(
            call("Inbox.py", [db], req | {"now": 1650, "displayed": recovered["card"]})
        )
        save(call("Inbox.py", [db], req | {"now": 1700}))
        save(call("Return.py", ["stop", db], None))
        save(call("Inbox.py", [db], req | {"now": 1750}))
        check(
            states
            == [
                "watching",
                "check",
                "card",
                "seen",
                "upsert",
                "recorded",
                "acknowledged",
                "off",
                "off",
            ]
        )
        return {
            "states": states,
            "recovered": recovered["card"],
            "screen": "simulated",
            "messages_sent": 0,
        }


if __name__ == "__main__":
    print(json.dumps(demo(), indent=2))
