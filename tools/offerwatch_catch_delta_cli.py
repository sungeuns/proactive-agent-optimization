"""Offline merchant publishing, one local stdio client and replayable examples."""

import os
import select
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from tools import offerwatch_catch_delta as sync
from tools import offerwatch_catch_delta_mcp as server

agent = sync.agent
need = sync.need
PROTOCOL = "2025-11-25"


def run_server(path):
    prefix = (
        [sys.executable, "-I", "-B", str(Path(__loader__.archive).absolute())]
        if globals().get("__loader__") and hasattr(__loader__, "archive")
        else [sys.executable, "-B", "-m", "tools.offerwatch_catch_delta_cli"]
    )
    return subprocess.Popen(
        [*prefix, "mcp", str(Path(path).absolute())],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        bufsize=0,
    )


def line(pipe):
    until = time.monotonic() + 8
    buf = bytearray()
    while len(buf) <= agent.LIMIT:
        need(select.select([pipe], [], [], max(0, until - time.monotonic()))[0])
        chunk = os.read(pipe.fileno(), 65536)
        need(chunk)
        buf.extend(chunk)
        if buf.endswith(b"\n"):
            return bytes(buf)
    raise ValueError("Oversize response")


def fetch(source, base=None, *, full=False, preflight=True):
    """One local reconnect. No user identity, SKU, budget or private file is passed."""
    if base is not None:
        sync.check_token(base)
    stats = {"sent": 0, "received": 0, "body": 0, "gzip": 0}
    with run_server(source) as proc:

        def rpc(method, key, params):
            packet = {"jsonrpc": "2.0", "method": method, "params": params}
            if key is not None:
                packet["id"] = key
            encoded = agent.encode(packet) + b"\n"
            need(proc.stdin.write(encoded) == len(encoded))
            stats["sent"] += len(encoded)
            if key is None:
                return None
            raw = line(proc.stdout)
            stats["received"] += len(raw)
            answer = agent.read(raw)
            need(answer["jsonrpc"] == "2.0" and answer["id"] == key)
            return answer["result"]

        def resource(uri, key):
            values = rpc("resources/read", key, {"uri": uri})["contents"]
            need(
                len(values) == 1
                and values[0]["uri"] == uri
                and values[0]["mimeType"] == "application/json"
            )
            return agent.read(values[0]["text"].encode())

        try:
            hello = rpc(
                "initialize",
                1,
                {
                    "protocolVersion": PROTOCOL,
                    "capabilities": {},
                    "clientInfo": {"name": "local", "version": "1"},
                },
            )
            need(hello["protocolVersion"] == PROTOCOL)
            rpc("notifications/initialized", None, {})
            tip = resource(server.HEAD, 2) if preflight else None
            if tip is not None:
                agent.fields(tip, sync.HEAD)
                sync.check_token(tip["token"])
            if tip is not None and base == tip["token"]:
                data = dict(tip, kind="same", version=1)
            else:
                uri = (
                    server.UPDATES
                    if full or base is None
                    else server.UPDATES + "/" + base
                )
                data = resource(uri, 3)
                need(
                    tip is None
                    or (
                        agent.context(data) == agent.context(tip)
                        and (
                            data["at"] > tip["at"]
                            or (
                                data["at"] == tip["at"]
                                and data["token"] == tip["token"]
                            )
                        )
                    )
                )
                stats["body"] = len(agent.encode(data))
                stats["gzip"] = sync.cost(data)
            proc.stdin.close()
            need(proc.wait(timeout=5) == 0)
        finally:
            if proc.poll() is None:
                proc.kill()
    stats.update(kind=data["kind"], wire=stats["sent"] + stats["received"])
    return data, stats


def transfer(source, device, *, first=False, full=False, preflight=False):
    base = None if first else sync.cursor(device)
    data, stats = fetch(source, base, full=full, preflight=preflight)
    if first:
        sync.initialize(device, data)
    else:
        sync.install(device, data)
    return stats


def example(index):
    agent.num(index, 0, 3)
    at = 1800000000
    offers = []
    for i in range(1, 101):
        if index == 3 and i == 1:
            continue
        new = (index >= 1 and i == 1) or (index >= 2 and i == 99)
        offers.append(
            {
                "sku": f"P{i:03}",
                "price": 99000,
                "start": at - 300,
                "end": at + 600,
                "active": True,
                "episode": ("B" if new else "A") + str(i),
            }
        )
    return {
        "version": 1,
        "store": "shop1",
        "at": at + index,
        "channel": "mobile",
        "currency": "KRW",
        "offers": offers,
    }


def demo():
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "public.db"
        device = Path(tmp) / "personal.db"
        t = example(0)["at"] * 1000
        sync.publish(source, example(0))
        first = transfer(source, device, first=True)
        sync.device(device, "arm", {"sku": "P001", "limit": 100000, "now": t})
        for i in (1, 2):
            sync.publish(source, example(i))
        report = transfer(source, device)
        event = sync.device(device, "inspect", {"now": t + 2020})["requests"][0]
        sync.publish(source, example(3))
        remove = transfer(source, device)
        late = sync.device(
            device,
            "confirm",
            {"now": t + 3100, "ticket": event["ticket"], "sku": "P001", "quote": {}},
        )
        need(sync.local(device) == example(3))
        return {
            "first": first,
            "reconnect": report,
            "found": event["sku"],
            "withdrawal": remove,
            "old_request": late["status"],
            "sent_to_customer": False,
        }


def read_file(path):
    with Path(path).open("rb") as f:
        return agent.read(f.read(agent.LIMIT + 1))


def command(args):
    if args in ([], ["demo"]):
        return demo()
    op = args[0]
    if op == "sample" and len(args) == 2:
        return example(int(args[1]))
    if op == "publish-complete" and len(args) in (3, 4):
        keep = sync.RETAIN if len(args) == 3 else int(args[3])
        return {"token": sync.publish(args[1], read_file(args[2]), keep)}
    if op in ("start", "sync", "sync-full", "sync-poll") and len(args) == 3:
        return transfer(
            args[1],
            args[2],
            first=op == "start",
            full=op == "sync-full",
            preflight=op == "sync-poll",
        )
    if op == "show" and len(args) == 2:
        return sync.local(args[1])
    if op == "answer" and len(args) in (2, 3):
        return sync.answer(args[1], args[2] if len(args) == 3 else None)
    if op in ("pin", "install") and len(args) == 3:
        fn = sync.initialize if op == "pin" else sync.install
        return {"token": fn(args[1], read_file(args[2]))}
    if op == "cursor" and len(args) == 2:
        return {"token": sync.cursor(args[1])}
    if op == "cancel" and len(args) == 3:
        return sync.device(args[1], op, {"sku": args[2]})
    if op in ("arm", "inspect", "confirm"):
        now = time.time_ns() // 1_000_000
        if op == "arm" and len(args) == 4:
            return sync.device(
                args[1], op, {"sku": args[2], "limit": int(args[3]), "now": now}
            )
        if op == "inspect" and len(args) == 2:
            return sync.device(args[1], op, {"now": now})
        if op == "confirm" and len(args) == 5:
            return sync.device(
                args[1],
                op,
                {
                    "now": now,
                    "sku": args[2],
                    "ticket": int(args[3]),
                    "quote": read_file(args[4]),
                },
            )
    raise ValueError("Unexpected command")


def main():
    try:
        if len(sys.argv) == 3 and sys.argv[1] == "mcp":
            server.main(sys.argv[2])
            return
        print(agent.encode(command(sys.argv[1:])).decode())
    except (*sync.ERRORS, OSError, sqlite3.Error, subprocess.SubprocessError):
        print("처리 보류. 공개판, 기기 상태와 명령을 확인하세요.", file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()
