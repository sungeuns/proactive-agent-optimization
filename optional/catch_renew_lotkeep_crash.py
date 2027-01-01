"""Opt-in process termination and contention on synthetic, temporary LotKeep databases."""

import json
import multiprocessing
import os
import sqlite3
import sys
import tempfile
from contextlib import closing
from hashlib import sha256
from pathlib import Path

from tools import offerwatch_renew_lotkeep as keep

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/catch-renew-lotkeep-crash.json"
SCOPE = keep.identity("trial", ["OW-Q", "OW-S"], "crash1")
PROFILE = {
    "shop": "trial",
    "skus": SCOPE["skus"],
    "watches": [
        {"id": name, "a": a, "b": b, "fee": 4000, "cap": cap, "repeat": True}
        for name, a, b, cap in [
            ("target", 2, 1, 292000),
            ("peer", 1, 2, 292000),
            ("unaffected", 1, 1, 196000),
            ("under", 2, 1, 291999),
        ]
    ],
}
EXIT = {"prepared": 71, "committed": 72}
CASES = (
    "sellerMiddle",
    "sellerReturn",
    "readerMiddle",
    "readerReturn",
    "readerGap",
    "cancel",
    "lostMiddle",
    "expiredGap",
)
JOURNALS = ("delete", "wal")
N = 8
NO = {"changed": [], "withdrawn": [], "inbox": []}
BOTH = ["peer", "target"]


def need(value):
    if not value:
        raise AssertionError("LotKeep crash trial mismatch")


def hashes():
    paths = ["optional/catch_renew_lotkeep_crash.py"] + [
        f"tools/offerwatch_renew_{name}.py"
        for name in (
            "lotkeep",
            "lotsync",
            "lotsync_client",
            "lotsync_group",
            "lotbell",
            "twinbell",
        )
    ]
    return {p: sha256((ROOT / p).read_bytes()).hexdigest() for p in paths}


def seller(at, blocked=False):
    return {
        "observed": at,
        "local": {
            "product": {
                "id": 10,
                "type": "variable",
                "variations": [11, 12],
                "combine_variations": "yes",
                "min_quantity": 2 if blocked else 1,
                "max_quantity": 4,
                "group_of_quantity": 2 if blocked else 1,
            },
            "variations": [
                {"id": 11 + i, "parent_id": 10, "sku": k}
                for i, k in enumerate(SCOPE["skus"])
            ],
            "stock": {
                "relation": "separate",
                "items": [{"sku": k, "left": 4, "unit": 96000} for k in SCOPE["skus"]],
            },
        },
    }


def read(at, packet=None, cancel=False):
    return {"now": at, "packet": packet, "cancel": ["target"] if cancel else []}


def init(folder, mode, warm=False):
    folder.mkdir(mode=0o700)
    s, r = folder / "seller.db", folder / "reader.db"
    keep.init(s, SCOPE)
    keep.init(r, SCOPE, PROFILE)
    for path in (s, r):
        with closing(keep.connect(path)) as db:
            need(db.execute("PRAGMA journal_mode=" + mode).fetchone() == (mode,))
            need(db.execute("PRAGMA synchronous").fetchone() == (2,))
    if warm:
        packet = keep.apply(s, "seller", seller(800, True))
        keep.apply(r, "reader", read(800, packet))
    packet = keep.apply(s, "seller", seller(1000))
    outcome = keep.apply(r, "reader", read(1000, packet))
    need(sorted(outcome["changed"]) == (BOTH if warm else []))
    return s, r


def state(path, role):
    # A newly opened connection performs journal recovery if necessary.
    with closing(keep.connect(path)) as db:
        need(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)])
        st = keep.read(db, role)
    members = st.get("members", {})
    return {
        "seq": st["head"]["current"]["seq"],
        "marks": st["head"]["lastShort"],
        "entries": {
            k: v["entry"] for k, v in members.items() if v and v["entry"] is not None
        },
        "removed": sorted(k for k, v in members.items() if v is None),
    }


def brief(response):
    if "current" in response:
        return {"seq": response["current"]["seq"], "marks": response["lastShort"]}
    for record in response["inbox"].values():
        need(
            record["total"] == 292000
            and record["until"] == 4450
            and record["entry"] in (3, 4)
        )
    return {"result": response["result"], **{key: sorted(response[key]) for key in NO}}


def worker(conn, parent, path, role, row, exit_at, pause):
    # This hook is reachable only in a child explicitly started by batch().
    def hook(point):
        if point == exit_at:
            need(os.getpid() != parent and os.getppid() == parent)
            os._exit(EXIT[point])
        if pause and point == "prepared":
            conn.send("locked")
            need(conn.poll(10) and conn.recv() == "finish")

    with conn:
        conn.send("ready")
        need(conn.poll(10) and conn.recv() == "go")
        conn.send("attempt")
        reply = keep.apply(path, role, row, hook=hook)
        conn.send(brief(reply))


def take(conn):
    need(conn.poll(15))
    return conn.recv()


def batch(path, role, rows, *, exit_at=None, ordered=False):
    need(rows and (exit_at is None or (exit_at in EXIT and len(rows) == 1)))
    context = multiprocessing.get_context("fork")
    jobs = []
    try:
        for idx, row in enumerate(rows):
            peer, child = context.Pipe()
            p = context.Process(
                target=worker,
                args=(
                    child,
                    os.getpid(),
                    path,
                    role,
                    row,
                    exit_at,
                    ordered and idx == 0,
                ),
            )
            p.start()
            child.close()
            jobs.append((p, peer))
        for _, conn in jobs:
            need(take(conn) == "ready")
        for i, (_, conn) in enumerate(jobs):
            conn.send("go")
            if ordered and i == 0:
                need(take(conn) == "attempt" and take(conn) == "locked")
        for i, (_, conn) in enumerate(jobs):
            if not ordered or i:
                need(take(conn) == "attempt")
        if ordered:
            jobs[0][1].send("finish")
        results = []
        for p, conn in jobs:
            p.join(timeout=15)
            need(p.exitcode == EXIT.get(exit_at, 0))
            results.append(p.exitcode if exit_at else take(conn))
        return results
    finally:
        for p, conn in jobs:
            conn.close()
            p.join(timeout=15)
            if not p.is_alive():
                p.close()


def crash(folder, mode, case, boundary):
    s, r = init(folder, mode, case == "readerMiddle")
    mid, back = seller(1200, True), seller(1450)
    if case in ("sellerMiddle", "lostMiddle"):
        path, role, row = s, "seller", mid
    else:
        middle = keep.apply(s, "seller", mid)
        if case == "sellerReturn":
            path, role, row = s, "seller", back
        else:
            path, role = r, "reader"
            if case == "readerMiddle":
                row = read(1200, middle)
            else:
                if case == "readerReturn":
                    keep.apply(r, "reader", read(1200, middle))
                row = read(1450, keep.apply(s, "seller", back))
                if case == "cancel":
                    need(sorted(keep.apply(r, "reader", row)["inbox"]) == BOTH)
                    row = read(1500, cancel=True)
    data = {"before": state(path, role)}
    data["exit"] = batch(path, role, [row], exit_at=boundary)[0]
    data["afterExit"] = state(path, role)
    if case not in ("lostMiddle", "expiredGap"):
        data["retry"], data["duplicate"] = (
            batch(path, role, [row])[0],
            batch(path, role, [row])[0],
        )
    if case in ("sellerMiddle", "readerMiddle", "lostMiddle"):
        keep.apply(s, "seller", back)
    latest = keep.latest(s)
    at = 4450 if case == "expiredGap" else 1500
    data["reopen"] = batch(r, "reader", [read(at, latest)])[0]
    data["repeat"] = batch(r, "reader", [read(at, latest)])[0]
    data["final"] = state(r, "reader")
    return data


def race(folder, mode, kind):
    s, r = init(folder, mode)
    middle = batch(s, "seller", [seller(1200, True)] * N)
    restored = batch(s, "seller", [seller(1450)] * N)
    need(len({json.dumps(item, sort_keys=True) for item in middle}) == 1)
    need(len({json.dumps(item, sort_keys=True) for item in restored}) == 1)
    current = read(1500, keep.latest(s))
    cancel = read(1500, cancel=True)
    if kind == "same":
        jobs = [current] * N
    else:
        jobs = [cancel, current] * (N // 2)
        if kind == "returnFirst":
            jobs.reverse()
    replies = batch(r, "reader", jobs, ordered=kind in ("returnFirst", "cancelFirst"))
    result = {
        "middle": middle[0],
        "restored": restored[0],
        "attempts": len(jobs),
        "changed": sorted(k for reply in replies for k in reply["changed"]),
        "withdrawn": sorted(k for reply in replies for k in reply["withdrawn"]),
        "targetInReplies": sum("target" in reply["inbox"] for reply in replies),
        "cancelReplies": sum(reply["result"] == "cancelled" for reply in replies),
        "reopen": batch(r, "reader", [current])[0],
        "final": state(r, "reader"),
    }
    # A future independent closure and opening must not reactivate a cancellation.
    keep.apply(s, "seller", seller(1700, True))
    future = keep.apply(s, "seller", seller(1900))
    follow = keep.apply(r, "reader", read(1900, future))
    result["nextReturn"] = sorted(follow["changed"])
    result["nextState"] = state(r, "reader")
    return result


def measure():
    sources = hashes()
    rows = {}
    with tempfile.TemporaryDirectory(prefix="lotkeep-", dir="/tmp") as tmp:
        root = Path(tmp)
        for mode in JOURNALS:
            crashes = {
                case: {b: crash(root / (mode + case + b), mode, case, b) for b in EXIT}
                for case in CASES
            }
            races = {
                kind: race(root / (mode + kind), mode, kind)
                for kind in ("same", "returnFirst", "cancelFirst", "mixed")
            }
            rows[mode] = {"crashes": crashes, "races": races}
    need(not root.exists() and sources == hashes())
    return {
        "sourceSha256": sources,
        "python": sys.version.split()[0],
        "sqlite": sqlite3.sqlite_version,
        "workers": N,
        "journals": rows,
    }


def snapshot(seq, mark=0, active=(), removed=()):
    return {
        "seq": seq,
        "marks": [0, mark, mark, 0],
        "entries": {k: seq for k in active},
        "removed": list(removed),
    }


def reply(inbox=(), changed=(), withdrawn=(), result="current"):
    return {
        "result": result,
        "inbox": list(inbox),
        "changed": list(changed),
        "withdrawn": list(withdrawn),
    }


def expected(case, boundary):
    committed = boundary == "committed"
    start = snapshot(1)
    middle = snapshot(2, 2)
    restored = snapshot(3, 2, BOTH)
    cancelled = snapshot(3, 2, ["peer"], ["target"])
    transitions = {
        "sellerMiddle": (start, middle),
        "lostMiddle": (start, middle),
        "sellerReturn": (middle, snapshot(3, 2)),
        "readerMiddle": (snapshot(2, 1, BOTH), snapshot(3, 3)),
        "readerReturn": (middle, restored),
        "readerGap": (start, restored),
        "expiredGap": (start, restored),
        "cancel": (restored, cancelled),
    }
    before, after = transitions[case]
    data = {
        "before": before,
        "afterExit": after if committed else before,
        "exit": EXIT[boundary],
    }
    if case.startswith("seller"):
        data["retry"] = data["duplicate"] = {k: after[k] for k in ("seq", "marks")}
    elif case in ("readerReturn", "readerGap"):
        data["retry"] = reply(BOTH, [] if committed else BOTH)
        data["duplicate"] = reply(BOTH)
    elif case in ("readerMiddle", "cancel"):
        outcome = "cancelled" if case == "cancel" else "current"
        removed = ["target"] if case == "cancel" else BOTH
        data["retry"] = reply(withdrawn=[] if committed else removed, result=outcome)
        data["duplicate"] = reply(result=outcome)
    if case == "expiredGap":
        data["reopen"] = reply(withdrawn=BOTH if committed else [], result="expired")
        data["repeat"] = reply(result="expired")
        data["final"] = snapshot(3, 2) if committed else start
    else:
        lost = case == "lostMiddle" and not committed
        current = [] if lost else ["peer"] if case == "cancel" else BOTH
        changed = (
            BOTH
            if case in ("sellerMiddle", "sellerReturn", "readerMiddle", "lostMiddle")
            and not lost
            else []
        )
        data["reopen"] = reply(current, changed)
        data["repeat"] = reply(current)
        data["final"] = (
            start
            if lost
            else cancelled
            if case == "cancel"
            else snapshot(4, 3, BOTH)
            if case == "readerMiddle"
            else restored
        )
    return data


def verify_race(kind, row):
    count = row["targetInReplies"]
    same = kind == "same"
    need(type(count) is int and 0 <= count <= (N if same else N // 2))
    if same:
        need(count == N)
    if kind == "returnFirst":
        need(count > 0)
    if kind == "cancelFirst":
        need(count == 0)
    remaining = BOTH if same else ["peer"]
    removed = [] if same else ["target"]
    need(
        row
        == {
            "middle": {"seq": 2, "marks": [0, 2, 2, 0]},
            "restored": {"seq": 3, "marks": [0, 2, 2, 0]},
            "attempts": N,
            "changed": BOTH if count else ["peer"],
            "withdrawn": ["target"] if count and not same else [],
            "targetInReplies": count,
            "cancelReplies": 0 if same else N // 2,
            "reopen": reply(remaining),
            "final": snapshot(3, 2, remaining, removed),
            "nextReturn": remaining,
            "nextState": snapshot(5, 4, remaining, removed),
        }
    )


def verify(data):
    need(set(data) == {"sourceSha256", "python", "sqlite", "workers", "journals"})
    need(data["sourceSha256"] == hashes() and data["workers"] == N)
    need(set(data["journals"]) == set(JOURNALS))
    for mode in JOURNALS:
        trial = data["journals"][mode]
        need(set(trial) == {"crashes", "races"})
        need(set(trial["crashes"]) == set(CASES))
        for case in CASES:
            need(set(trial["crashes"][case]) == set(EXIT))
            for boundary in EXIT:
                target = expected(case, boundary)
                if trial["crashes"][case][boundary] != target:
                    raise AssertionError((mode, case, boundary))
        need(set(trial["races"]) == {"same", "returnFirst", "cancelFirst", "mixed"})
        for kind, row in trial["races"].items():
            verify_race(kind, row)


def encode(raw):
    return (json.dumps(raw, sort_keys=True, indent=2) + "\n").encode()


if __name__ == "__main__":
    if sys.argv[1:] == ["--measure"]:
        result = measure()
        verify(result)
        sys.stdout.buffer.write(encode(result))
    elif not sys.argv[1:]:
        raw = OUT.read_bytes()
        stored = json.loads(raw)
        need(encode(stored) == raw)
        verify(stored)
        print(
            "LotKeep: verified 32 interrupted writes and 8 competing batches offline."
        )
    else:
        raise SystemExit("Expected no arguments or --measure")
