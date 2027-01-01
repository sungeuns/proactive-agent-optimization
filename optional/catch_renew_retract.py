"""Replay a seller change against a private Runner database. No live display."""

import hashlib
import io
import json
import multiprocessing
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_retract as host

r, w, need = host.runner, host.w, host.need
ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "results/measured/catch-renew-timing.json"
OUT = DATA.with_name("catch-renew-retract.json")
PLAN = ROOT / "research/catch-renew-retract-plan.ko.md"
SOURCE = "d0d02ee97f582be6089a661fe406afcee724dc67d1e3a5b2d7006378fbf90dff"
PIN = "4dd19c98f88c8ebe49f65150869f74fef36798fee86129b625650849c9869d44"
MODES = (
    "silent",
    "release",
    "broken",
    "bad_doc",
    "expired",
    "full",
    "stock",
    "revoke",
    "notice",
    "notice_bad",
)
RACES = 12


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inputs():
    files = [
        DATA,
        PLAN,
        *[Path(m.__file__) for m in (r, w, r.show, w.p, w.postage, host)],
    ]
    return {str(p.relative_to(ROOT)): sha(p) for p in files}


def material():
    need(sha(DATA) == SOURCE)
    c = json.loads(DATA.read_bytes())["main"]["cases"][-1]
    key, rows = w.parse(c["latest"])
    rows = rows[-4:]
    need(c["scene"] == "later" and [row[0] for row in rows] == [22, 23, 24, 25])
    need([x[2] + x[3] for x in rows] == [99000, 104000, 100000, 100001])
    need(
        c["later"]["cart"] == [201, 96000, 4000, 100000]
        and c["post"]["cart"] == [201, 96000, 4001, 100001]
    )
    lane = next(x for x in c["lanes"] if x["mode"] == "late")
    need([name for name, _ in lane["frames"]] == ["blank", "expected", "blank"])
    stamps = lane["frames"][1][1]
    need(lane["card"]["revision"] == 24 and lane["ack"] == "confirmed")
    need(
        c["later"]["finish"]
        < rows[-1][1]
        <= c["dispatch"]
        < lane["send"]
        <= stamps[0]
        < stamps[-1]
        < lane["done"]
    )
    return key, rows, c, lane, stamps


KEY, ROWS, CASE, LANE, TIMES = material()
CHECKED = CASE["later"]["finish"]
CHANGE = CASE["dispatch"]
FINISH = LANE["done"]
BACK = [26, CHANGE + 1, 96000, 4000, True, CHANGE + 30001]


def docs(rows):
    return [{"format": "csv", "body": r.csv(KEY, rows)}]


OLD = docs(ROWS[:3])
LATEST = docs(ROWS)
RESTORED = docs([*ROWS, BACK])
BROKEN = [{"format": "csv", "body": LATEST[0]["body"].rstrip()[:-4] + "!"}]


@contextmanager
def virtual():
    with (
        patch.object(w, "now", return_value=CHECKED) as clock,
        patch.object(r.show, "monotonic", side_effect=lambda: w.now()),
    ):
        yield clock


def wire(path, q):
    # Exercise the receiver's actual framing and error handling.
    payload = q if type(q) is bytes else (r.p.pack(q) + "\n").encode("ascii")
    out = io.BytesIO()
    code = r.listen(path, io.BytesIO(payload), out)
    need(code == (2 if type(q) is bytes else 0))
    return json.loads(out.getvalue())


def act(path, when, op, **args):
    with virtual() as clock:
        clock.return_value = when
        if op == "change":
            return host.change(path, KEY, args["revision"])
        if op == "apply":
            return host.apply(path, KEY, args["revision"], args["docs"])
        return wire(path, dict(op=op, **args))


def cart(req, when):
    return {
        "ticket": req["ticket"],
        "scope": KEY,
        "revision": req["revision"],
        "checked": when,
        "available": True,
        "unit": 96000,
        "fee": 4000,
        "until": ROWS[2][5] if req["revision"] == 24 else BACK[5],
    }


def initial(path, ready=True):
    with virtual() as clock:
        clock.return_value = ROWS[0][1] + 10
        w.start(path, r.csv(KEY, ROWS[:1]), 100000, True)
    req = act(path, CASE["begin"], "visit", docs=OLD)
    need(req["status"] == "ask")
    if ready:
        need(act(path, CHECKED, "quote", cart=cart(req, CHECKED)) == LANE["card"])
    return req


def claim(path, t):
    return act(path, t, "claim", ttl=5000)


def see(path, handle, at=FINISH, stamps=TIMES):
    return act(path, at, "seen", handle=handle, times=stamps)["status"]


def interrupt(path, mode, h):
    if mode == "silent":
        return "none"
    if mode == "release":
        return act(path, CHANGE, "release", handle=h)["status"] if h else "none"
    if mode == "broken":
        return wire(path, b'{"op":"visit","docs":')["status"]
    if mode == "revoke":
        return act(path, CHANGE, "revoke")["status"]
    if mode == "notice":
        return act(path, CHANGE, "change", revision=25)["status"]
    if mode == "notice_bad":
        return act(path, CHANGE, "apply", revision=25, docs=BROKEN)["status"]
    expired = [*ROWS[-1][:5], CHANGE - 1]
    unavailable = [*ROWS[-1][:4], False, ROWS[-1][5]]
    body = {
        "full": LATEST,
        "bad_doc": BROKEN,
        "expired": docs([expired]),
        "stock": docs([unavailable]),
    }[mode]
    return act(path, CHANGE, "visit", docs=body)["status"]


def single(path, mode, after):
    initial(path)
    original = claim(path, CHECKED + 1) if after else None
    if original:
        need(original["status"] == "claimed")
    action = interrupt(path, mode, original)
    read = act(path, CHANGE + 1, "read")["status"]
    alive = act(path, CHANGE + 1, "check", handle=original)["status"] if after else "-"
    other = claim(path, CHANGE + 2)
    handle = original if alive == "live" else other
    issued = handle["status"] == "claimed"
    if issued:
        need(handle["message"] == LANE["card"])
    if original and other["status"] == "claimed":
        need(
            original["event"] == other["event"] and original["owner"] != other["owner"]
        )
    prior = see(path, original) if original else "-"
    retried = see(path, other) if other["status"] == "claimed" else "-"
    request = original or (other if issued else None)
    receipt = (
        act(path, FINISH, "receipt", event=request["event"])["status"]
        if request
        else "-"
    )
    if request:
        need(see(path, request) == "stale")
    # Separate branch: a dormant host replays the old source and re-asks.
    replica = path.with_suffix(".copy")
    initial(replica)
    h = claim(replica, CHECKED + 1) if after else None
    interrupt(replica, mode, h)
    retry = act(replica, CHANGE + 3, "visit", docs=OLD)
    return [
        action,
        read,
        alive,
        other["status"],
        prior,
        retried,
        receipt,
        retry["status"],
    ]


def restore(path, mode):
    initial(path)
    old = claim(path, CHECKED + 1)
    interrupt(path, mode, old)
    req = act(path, CHANGE + 2, "apply", revision=26, docs=RESTORED)
    if mode == "revoke":
        need(req["status"] == "revoked")
        return ["revoked"]
    need(req["status"] == "ask")
    new = act(path, CHANGE + 3, "quote", cart=cart(req, CHANGE + 3))
    need(new["status"] == "ready" and new["total"] == 100000 and new["revision"] == 26)
    h = claim(path, CHANGE + 4)
    need(old["event"] != h["event"])
    ignored = act(path, CHANGE + 5, "apply", revision=25, docs=LATEST)
    stale = see(path, old)
    # Negative control: a buggy, trusted observer labels old times as new.
    misplaced = see(path, h)
    return [
        ignored["status"],
        stale,
        misplaced,
        act(path, FINISH, "receipt", event=h["event"])["revision"],
    ]


def edge(path, mode):
    req = initial(path, ready=False)
    interrupt(path, mode, None)
    late = act(path, CHANGE + 1, "quote", cart=cart(req, CHECKED))
    read = act(path, CHANGE + 1, "read")
    return [late["status"], read["status"]]


def replay(home):
    return {
        "inputs": inputs(),
        "origin": [
            ROWS[-1][1],
            CHECKED,
            CHANGE,
            LANE["send"],
            TIMES[0],
            TIMES[-1],
            FINISH,
            len(TIMES),
        ],
        "columns": [
            "action",
            "read",
            "check",
            "second_claim",
            "first_seen",
            "second_seen",
            "receipt",
            "replay_24",
        ],
        "before": {mode: single(home / ("b" + mode), mode, False) for mode in MODES},
        "after": {mode: single(home / ("a" + mode), mode, True) for mode in MODES},
        "late_quote": {mode: edge(home / ("q" + mode), mode) for mode in MODES},
        "return_26": {
            mode: restore(home / ("r" + mode), mode)
            for mode in ("full", "notice", "notice_bad", "revoke")
        },
    }


def worker(conn, barrier):
    try:
        while q := conn.recv():
            sync, path, when, op, args = q
            if sync:
                barrier.wait(timeout=8)
            conn.send(act(path, when, op, **args))
    finally:
        conn.close()


class Peer:
    def __init__(self, ctx, barrier):
        self.conn, child = ctx.Pipe()
        self.child = ctx.Process(target=worker, args=(child, barrier))
        self.child.start()
        child.close()

    def read(self):
        need(self.conn.poll(10))
        return self.conn.recv()

    def run(self, path, when, op, **args):
        self.conn.send((False, path, when, op, args))
        return self.read()

    def stop(self, kill=False):
        if kill:
            self.child.kill()
        else:
            self.conn.send(None)
        self.child.join(10)
        self.conn.close()
        need(self.child.exitcode == (-9 if kill else 0))
        self.child.close()


def duels(home):
    ctx = multiprocessing.get_context("spawn")
    barrier = ctx.Barrier(2)
    a, b = Peer(ctx, barrier), Peer(ctx, barrier)
    records = []
    try:
        for operation in ("claim", "seen"):
            for i, order in enumerate(
                ["change_first", "host_first"] + ["race"] * RACES
            ):
                path = home / f"duel-{operation}-{i}"
                initial(path)
                if operation == "claim":
                    args = {"ttl": 5000}
                    when = CHANGE
                else:
                    h = a.run(path, CHECKED + 1, "claim", ttl=5000)
                    args = {"handle": h, "times": TIMES}
                    when = FINISH
                if order == "race":
                    a.conn.send((True, path, when, operation, args))
                    b.conn.send((True, path, when, "change", {"revision": 25}))
                    result = a.read()
                    response = b.read()
                elif order == "change_first":
                    response = b.run(path, when, "change", revision=25)
                    b.stop(kill=True)
                    b = Peer(ctx, barrier)
                    result = a.run(path, when, operation, **args)
                else:
                    result = a.run(path, when, operation, **args)
                    response = b.run(path, when, "change", revision=25)
                need(response["status"] == "retracted")
                target = result if operation == "claim" else h
                retry = b.run(path, when + 1, "visit", docs=OLD)
                second = b.run(path, when + 2, "claim", ttl=4500)
                check = ack = receipt = "-"
                if "event" in target:
                    check = a.run(path, when + 2, "check", handle=target)["status"]
                    ack = a.run(path, FINISH + 3, "seen", handle=target, times=TIMES)[
                        "status"
                    ]
                    receipt = b.run(path, FINISH + 3, "receipt", event=target["event"])[
                        "status"
                    ]
                records.append(
                    [
                        operation,
                        order,
                        result["status"],
                        retry["status"],
                        second["status"],
                        check,
                        ack,
                        receipt,
                    ]
                )
    finally:
        a.stop()
        b.stop()
    return records


def check_duels(records):
    need(len(records) == 2 * (RACES + 2))
    for i, row in enumerate(records):
        operation, order, result, retry, second, check, ack, receipt = row
        need(operation == ("claim" if i < RACES + 2 else "seen"))
        need(
            order
            == (["change_first", "host_first"] + ["race"] * RACES)[i % (RACES + 2)]
        )
        good, bad = (
            ("empty", "claimed") if operation == "claim" else ("stale", "confirmed")
        )
        need(result in (good, bad))
        if order != "race":
            need(result == (good if order == "change_first" else bad))
        need(
            retry == ("skip" if result == "confirmed" else "hold") and second == "empty"
        )
        if result == "empty":
            need([check, ack, receipt] == ["-"] * 3)
        else:
            need(
                check == ack == "stale"
                and receipt == ("confirmed" if result == "confirmed" else "empty")
            )
    return records


def run():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        doc = replay(home)
        doc["duels"] = check_duels(duels(home))
        return doc


def audit(doc):
    with tempfile.TemporaryDirectory() as tmp:
        expected = replay(Path(tmp).resolve())
    need(doc == dict(expected, duels=check_duels(doc["duels"])))
    return doc


def verified():
    need(sha(OUT) == PIN)
    return audit(json.loads(OUT.read_bytes()))


if __name__ == "__main__":
    if sys.argv[1:] == ["--replay"]:
        print(json.dumps(run(), ensure_ascii=True, indent=2))
    else:
        v = verified()
        print(v["after"], len(v["duels"]))
