"""Exercise a temporary native OpenClaw MCP runtime in a disconnected Bubblewrap lab."""

import hashlib
import json
import subprocess
from pathlib import Path

from . import catch_finish_host as original

ROOT = Path(__file__).resolve().parents[1]
WORKER = Path(__file__).with_suffix(".cjs")
ENCORE = ROOT / "tools/offerwatch_renew_encore.js"
PLAN = ROOT / "research/catch-renew-doorbell-host-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-doorbell-host.json"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def sandbox():
    cmd = original.sandbox(ENCORE)
    cmd[cmd.index(original.WORKER)] = WORKER
    cmd[cmd.index("/lab/finish.pyz")] = "/lab/encore.js"
    return cmd


def measure(mode="all"):
    raw = subprocess.check_output(
        [*sandbox(), mode], env={}, stdin=subprocess.DEVNULL, timeout=80
    )
    d = json.loads(raw)
    d["sources"] = [
        sha(x.read_bytes())
        for x in (
            WORKER,
            ENCORE,
            PLAN,
            PLAN.with_name("catch-renew-doorbell-host-lean-plan.ko.md"),
        )
    ]
    return d


PIN = "3ba5403373092cbfc51973fa191c3af8e5d79146fb320fe52dc118c151ba1317"
SOURCES = (
    WORKER,
    ENCORE,
    PLAN,
    PLAN.with_name("catch-renew-doorbell-host-lean-plan.ko.md"),
)
NAMES = [
    "offer",
    "ongoing",
    "cancel",
    "short",
    "sold",
    "shift",
    "later",
    "offline",
    "closed",
]
KINDS = ["first", "bait", "sale", "repeat", "conflict", "second", "old", "resume"]
ROUNDS = [2, 3, 5, 5, 5, 6, 5, 8]
MODES = ["lean", "all", "all", "lean"]


def need(value):
    if not value:
        raise ValueError("unexpected doorbell host observation")


def price(sku, r):
    if (
        r == 1
        or (r == 4 and sku not in ("later", "offline", "ongoing"))
        or (r == 5 and sku == "later")
        or (r == 7 and sku == "offline")
        or (r in (6, 8) and sku == "closed")
    ):
        return 102000
    return (
        99000
        if r == 3 or (r == 4 and sku in ("later", "offline", "ongoing"))
        else 100000
    )


def snapshot(snap, index, times):
    r = ROUNDS[index - 1]
    need(snap["kind"] == KINDS[index - 1] and snap["index"] == index)
    need(
        snap["times"]
        == {str(i): times[str(i)] for i in range(1, max(ROUNDS[:index]) + 1)}
    )
    t = times[str(r)]
    if index in (1, 2, 3, 6, 8):
        need(t == snap["created"])
    table = [["Encore1", "Demo", "04524", r]]
    quote = {}
    for sku in sorted(NAMES):
        value = price(sku, r)
        ok = sku != "sold" or r < 5
        shown = value + int(index == 5 and sku == "offer")
        quote[sku] = value + int(sku == "shift" and r >= 5) if ok else None
        end = t + (1001 if sku == "short" and r >= 5 else 25000)
        table.append(["P", sku, t, shown - 4000, 4000, int(ok), end, times["1"]])
        if ok:
            for k in (1, 2):
                peak = shown
                for start in range(r - k, 0, -1):
                    x = min(price(sku, j) for j in range(start, start + k))
                    if x > peak:
                        table.append(["W", k, start, x])
                        peak = x
    need(snap["quote"] == {"round": r, "prices": quote})
    need(snap["json"] == json.dumps(table, separators=(",", ":")))
    html = (
        "<table>"
        + "".join(
            "<tr>" + "".join(f"<td>{x}</td>" for x in row) + "</tr>" for row in table
        )
        + "</table>"
    )
    need(snap["html"] == html)


def inspect_session(d, key, m, delays):
    session = d[key]
    live = key == "live"
    active = m != "idle"
    logs = session["logs"][m]
    reads = [x for x in session["reads"] if x["m"] == m]
    notices = [x for x in session["notices"] if x[0] == m]
    sent = [x for x in logs if x[1] == "sent"]
    connections = 1 + int(active and d["path"] == "all")
    need(sum(x[1] == "initialize" for x in logs) == connections)
    need(len(sent) == (6 * connections if live else 0))
    need([n[1] for n in notices] == (list(range(2, 8)) if live and active else []))
    if live:
        need(sorted(x[2] for x in sent) == sorted(list(range(2, 8)) * connections))
        for at, _, i, kind in sent:
            need(kind == KINDS[i - 1] and at >= d["snaps"][i - 1]["created"])
    events = [(1, "initial")] if live else []
    if active:
        events = (
            [
                (1, "initial"),
                (2, "signal"),
                (3, "signal"),
                (4, "signal"),
                (5, "signal"),
                (6, "signal"),
                (6, "finish"),
                (7, "signal"),
            ]
            if live
            else [(8, "resume")]
        )
    calls = iter(x for x in logs if x[1] == "resources/read")

    def check_call(start, end, i, name):
        item = next(calls, None)
        need(
            item
            and item[2:] == [i, "offerwatch://lab/" + name]
            and start <= item[0] <= end
        )

    actions = {
        (2, "signal"): ("drop", [x for x in NAMES if x != "cancel"], []),
        (3, "signal"): ("cross", ["offer", "shift", "closed"], ["offer", "closed"]),
        (6, "signal"): ("cross", ["later"], ["later"]),
        (6, "finish"): (
            "finish",
            ["offer", "ongoing", "shift", "later", "offline"],
            ["offer", "later"],
        ),
        (8, "resume"): ("cross", ["offline"], ["offline"]),
    }
    need(len(events) == len(reads))
    for (i, reason), rec in zip(events, reads, strict=True):
        snap = d["snaps"][i - 1]
        raw = snap[m if active else "json"].encode()
        need((rec["bytes"], rec["hash"]) == (len(raw), sha(raw)))
        need(rec["round"] == ROUNDS[i - 1] and rec["source"] == reason)
        need(rec.get("reject") == {4: "duplicate", 5: "conflict", 7: "rewind"}.get(i))
        start, loaded = rec["at"], rec["loaded"]
        need(session["before"] <= start <= loaded <= session["finished"])
        check_call(start, loaded, i, "latest")
        if reason == "signal":
            need([m, i, start] in notices)
            phase = session["phases"][i - 2]
            need(phase[:2] == [snap["kind"], snap["created"]])
            need(
                snap["created"]
                <= min(x[0] for x in sent if x[2] == i)
                <= start
                <= loaded
                <= phase[2]
            )
            delays.append(loaded - snap["created"])
        if not live:
            need(session["phases"][0][2] <= start)
            need(
                rec["unspentReview"] == ["cancel", "short", "shift", "later", "offline"]
            )
        expected = actions.get((i, reason))
        if expected:
            need(len(rec["actions"]) == 1)
            a = rec["actions"][0]
            need((a["method"], a["ids"], a["matches"]) == expected)
            check_call(loaded, a["done"], i, "quote")
            need(loaded <= a["done"] <= session["finished"])
            t = snap["times"][str(rec["round"])]
            need(t <= loaded and a["done"] + 1000 < t + 25000)
            if i >= 3:
                need(loaded + 1000 >= t + 1001)
        else:
            need(rec["actions"] == [])
    need(next(calls, None) is None)


def audit(reports):
    need([d["path"] for d in reports] == MODES)
    delays = []
    for d in reports:
        need(d["sources"] == [sha(p.read_bytes()) for p in SOURCES])
        need(d["version"] == "2026.12.12" and d["node"] == "v24.19.0")
        need(d["entry"] == original.EXPECTED["runtime_entry"])
        need(
            d["owner"]
            == "bd06d0349ae8fc9dc67a9c31fefa6ee1fe6448db8ea7bca58ee36f7074198af7"
        )
        need(len(d["snaps"]) == 8)
        times = d["snaps"][-1]["times"]
        need(all(times[str(i)] < times[str(i + 1)] for i in range(1, 8)))
        for i, s in enumerate(d["snaps"], 1):
            snapshot(s, i, times)
        live, cold = d["live"], d["cold"]
        need(
            live["pid"] != cold["pid"]
            and live["finished"] <= times["8"] <= cold["before"]
        )
        need(
            len(live["notices"]) == 12
            and len(live["reads"]) == 17
            and len(live["phases"]) == 6
        )
        need(not cold["notices"] and len(cold["reads"]) == 2)
        phase = cold["phases"][0]
        need(phase[0] == "quiet" and phase[2] - phase[1] >= 240)
        for key in ("live", "cold"):
            for m in ("html", "json", "idle"):
                inspect_session(d, key, m, delays)
    return {"received": len(delays), "min_ms": min(delays), "max_ms": max(delays)}


def read():
    raw = OUT.read_bytes()
    need(sha(raw) == PIN)
    return json.loads(raw)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    print(audit([measure(m) for m in MODES] if args.replay else read()))
