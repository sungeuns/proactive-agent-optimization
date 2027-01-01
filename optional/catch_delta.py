"""Measure actual MCP pipe bytes and replay withdrawal, expiry and restart cases."""

import hashlib
import json
import sys
import tempfile
from pathlib import Path

from tools import offerwatch_catch_delta_cli as cli

sync = cli.sync
agent = sync.agent
need = agent.check
ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "results/measured/catch-delta.json"
T = 1800000000
SKU = "P0000"
CASES = (
    "offline",
    "forgotten",
    "removed",
    "inactive",
    "expired",
    "returned",
    "renewed",
    "cancel",
    "fee",
    "stock",
    "late",
    "change_back",
    "corrupt",
    "pending_removed",
    "unchanged",
    "revisit",
)
TARGET = {"offline", "forgotten", "renewed", "corrupt"}


def label(i, run, shared):
    key = f"{0 if shared else i}-{run}"
    return "E" + hashlib.sha256(key.encode()).hexdigest()[:32]


def board(n, tick, k=0, shared=False):
    items = [
        {
            "sku": f"P{i:04}",
            "price": 99000,
            "active": True,
            "start": T - 60,
            "end": T + 600,
            "episode": label(i, int(i < k), shared),
        }
        for i in range(n)
    ]
    return {
        "version": 1,
        "at": T + tick,
        "store": "shop1",
        "channel": "mobile",
        "currency": "KRW",
        "offers": items,
    }


def sources():
    files = [
        Path(__file__),
        ROOT / "research/catch-delta-plan.ko.md",
        *(
            Path(m.__file__)
            for m in (agent, sync, cli, cli.server, cli.server.protocol)
        ),
    ]
    return {
        str(f.relative_to(ROOT)): hashlib.sha256(f.read_bytes()).hexdigest()
        for f in files
    }


def stat(record):
    need(
        all(
            type(record[k]) is int and record[k] >= 0
            for k in ("body", "gzip", "sent", "received", "wire")
        )
    )
    need(record["sent"] + record["received"] == record["wire"])
    need(
        0 < record["sent"] < record["received"] and record["body"] <= record["received"]
    )


def scenarios():
    return [
        (n, k, shared)
        for n in (10, 100, 1000)
        for k in (1, 10, 100, 1000)
        if k <= n
        for shared in (False, True)
    ]


def scale(tmp, n, k, shared):
    source = tmp / "store.db"
    old = board(n, 0, 0, shared)
    latest = board(n, 3, k, shared)
    token = sync.publish(source, old)
    initial, join = cli.fetch(source, preflight=False)
    need(sync.restore(None, initial) == old)
    for tick in (1, 2):
        sync.publish(source, board(n, tick, k * tick // 3, shared))
    sync.publish(source, latest)
    row = {"n": n, "changes": k, "shared": shared, "join": join}
    for key in ("full", "adaptive", "direct_full", "direct"):
        reply, stats = cli.fetch(
            source,
            token,
            full=key in ("full", "direct_full"),
            preflight=not key.startswith("direct"),
        )
        device = tmp / (key + ".db")
        sync.initialize(device, initial)
        sync.install(device, reply)
        need(sync.local(device) == latest)
        need(
            len(
                [
                    a
                    for a, b in zip(latest["offers"], old["offers"], strict=True)
                    if a != b
                ]
            )
            == k
        )
        row[key] = stats
    return row


def boards(case):
    old = board(100, 0)
    mid = board(100, 1, 1)
    end = board(100, 2, 1)
    end["offers"][-1]["episode"] = label(99, 1, False)
    row = end["offers"][0]
    if case in ("returned", "renewed"):
        mid["offers"].pop(0)
    if case in ("returned", "change_back"):
        row["episode"] = old["offers"][0]["episode"]
    if case == "removed":
        end["offers"].pop(0)
    if case == "inactive":
        row["active"] = False
    if case == "expired":
        row.update(active=False, end=T + 2)
    if case == "late":
        row["end"] = T + 5
    if case == "unchanged":
        return [old]
    if case == "revisit":
        return [old, board(100, 1), board(100, 2)]
    return [old, mid, end]


def quote(board, sku, now):
    item = agent.pick(board, sku)
    q = {key: board[key] for key in ("currency", "store", "channel")}
    q.update({key: item[key] for key in ("episode", "sku", "end", "price", "active")})
    q.update(stock=True, fee=0, checked_ms=now)
    return q


def replay(tmp, case, full, network):
    history = boards(case)
    source = tmp / "shop.db"
    device = tmp / "device.db"
    keep = 2 if case == "forgotten" else 32
    base = sync.publish(source, history[0], keep)
    sync.initialize(device, sync.answer(source))
    sync.device(device, "arm", {"now": T * 1000, "sku": SKU, "limit": 100000})
    for b in history[1:]:
        sync.publish(source, b, keep)
    end = history[-1]
    if network:
        reply, stats = cli.fetch(source, base, full=full)
    else:
        reply = sync.answer(source, None if full and len(history) > 1 else base)
        stats = {
            "kind": reply["kind"],
            "body": 0 if reply["kind"] == "same" else len(agent.encode(reply)),
            "gzip": 0 if reply["kind"] == "same" else sync.cost(reply),
        }
    if case == "corrupt":
        bad = dict(reply, token="0" * 64)
        try:
            sync.install(device, bad)
        except ValueError:
            need(sync.cursor(device) is None)
        else:
            raise AssertionError("corrupt transfer accepted")
        recovered = sync.pull(device, source)
        need(recovered["kind"] == "full")
    else:
        sync.install(device, reply)
    need(sync.local(device) == end)
    now = end["at"] * 1000 + 50
    found = sync.device(device, "inspect", {"now": now})["requests"]
    status = "quiet"
    if found:
        need(len(found) == 1 and found[0]["sku"] == SKU)
        q = quote(end, SKU, now + 15)
        if case == "fee":
            q["fee"] = 1001
        if case == "stock":
            q["stock"] = False
        if case == "cancel":
            sync.device(device, "cancel", {"sku": SKU})
        if case == "pending_removed":
            removed = board(100, 3)
            removed["offers"].pop(0)
            sync.publish(source, removed)
            sync.install(
                device, sync.answer(source, None if full else sync.cursor(device))
            )
            now += 1000
        request = {
            "sku": SKU,
            "quote": q,
            "now": now + 30,
            "ticket": found[0]["ticket"],
        }
        status = sync.device(device, "confirm", request)["status"]
        need(sync.device(device, "confirm", request)["status"] == "spent")
        if status == "local_card":
            need(not sync.device(device, "inspect", {"now": now + 50})["requests"])
    need((status == "local_card") == (case in TARGET))
    return {"case": case, "status": status, "checks": len(found), "transfer": stats}


def measure():
    scale_rows = []
    for args in scenarios():
        with tempfile.TemporaryDirectory() as d:
            scale_rows.append(scale(Path(d), *args))
    trials = []
    for case in CASES:
        pair = {}
        for key in ("full", "adaptive"):
            with tempfile.TemporaryDirectory() as d:
                pair[key] = replay(Path(d), case, key == "full", True)
        trials.append(pair)
    unchanged = {}
    with tempfile.TemporaryDirectory() as d:
        source = Path(d) / "still.db"
        base = sync.publish(source, board(100, 0))
        for key in ("poll", "direct", "direct_full"):
            reply, stats = cli.fetch(
                source, base, full=key == "direct_full", preflight=key == "poll"
            )
            need(sync.restore(board(100, 0), reply) == board(100, 0))
            unchanged[key] = stats
    return {
        "sources": sources(),
        "scale": scale_rows,
        "cases": trials,
        "unchanged": unchanged,
    }


def verify(data):
    need(data["sources"] == sources())
    for value in data["unchanged"].values():
        stat(value)
    need(
        data["unchanged"]["poll"]["body"] == 0
        and data["unchanged"]["direct"]["kind"] == "same"
    )
    for row, (n, k, shared) in zip(data["scale"], scenarios(), strict=True):
        need((row["n"], row["changes"], row["shared"]) == (n, k, shared))
        old, new = board(n, 0, 0, shared), board(n, 3, k, shared)
        full, patch = sync.packed(new), sync.diff(old, new)
        prefer = patch if sync.cost(patch) < sync.cost(full) else full
        for mode, obj in (
            ("join", sync.packed(old)),
            ("full", full),
            ("adaptive", prefer),
            ("direct", prefer),
            ("direct_full", full),
        ):
            value = row[mode]
            stat(value)
            need(
                (value["kind"], value["body"], value["gzip"])
                == (obj["kind"], len(agent.encode(obj)), sync.cost(obj))
            )
        need(sync.restore(old, prefer) == new)
        need(
            row["full"]["wire"] - row["direct_full"]["wire"]
            == row["adaptive"]["wire"] - row["direct"]["wire"]
            > 0
        )
    for pair, case in zip(data["cases"], CASES, strict=True):
        for k in ("full", "adaptive"):
            actual = pair[k]
            stat(actual["transfer"])
            with tempfile.TemporaryDirectory() as d:
                expected = replay(Path(d), case, k == "full", False)
            for term in ("kind", "body", "gzip"):
                need(actual["transfer"][term] == expected["transfer"][term])
            for term in ("case", "checks", "status"):
                need(actual[term] == expected[term])
        need(pair["full"]["status"] == pair["adaptive"]["status"])
    return True


def main():
    need(sys.argv[1:] in ([], ["--write"], ["--replay"]))
    if sys.argv[1:]:
        data = measure()
        verify(data)
        if "--write" in sys.argv:
            FILE.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n")
        need(json.loads(FILE.read_bytes()) == data)
    data = json.loads(FILE.read_bytes())
    verify(data)
    print("MCP comparisons", len(data["scale"]), "device paths", len(data["cases"]) * 2)
    for item in data["scale"]:
        a, b = item["full"], item["adaptive"]
        print(
            item["n"],
            item["changes"],
            "shared" if item["shared"] else "distinct",
            b["kind"],
            a["wire"],
            b["wire"],
            round(a["wire"] / b["wire"], 2),
            round(a["gzip"] / b["gzip"], 2),
        )


if __name__ == "__main__":
    main()
