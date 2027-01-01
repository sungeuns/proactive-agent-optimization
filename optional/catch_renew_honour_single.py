"""Check delayed alert trials separately for silent and late changes."""

import json

from . import catch_renew_honour_notice as watch
from .catch_renew_honour import ROOT, answer, first, need, prices, sha
from .catch_renew_honour_single_live import CASES

PATH = ROOT / "results/measured/catch-renew-honour-single.json"
ARMS = ("delayed", "strict", "fallback", "explicit")


def check(t, previous):
    mode = t["mode"]
    late = mode.startswith("late")
    p, b, end, change, state = watch.foundation(t, previous, CASES)
    need(p["act"] >= 2845 and p["end"] >= 3155)
    if late:
        need(b + 1945 <= t["changing"] and p["refreshed"] <= t["changing"] - b)
    else:
        need(change <= t["last"]["started"])
    latest = answer(
        t["last"],
        "cap",
        prices("stable") if late else state,
        b + 1345,
        b + p["refreshed"] + 3,
    )
    totals = {
        r: answer(t["actual"][r], r, state, b + p["act"] - 2, end)
        for r in watch.base.ROUTE
    }
    if late:
        need(latest == 100000)
    else:
        need(latest == totals["cap"])
    valid = totals["cap"] is not None and totals["cap"] <= 100000
    confirmed = latest is not None and latest <= 100000
    msgs = watch.check_messages(t)
    stop = watch.through(msgs, 200) - b
    result = {}
    attempted = []
    for i, (name, row, decision) in enumerate(
        zip(ARMS, p["rows"], p["decisions"], strict=True)
    ):
        need(
            row["index"] == i
            and row["view"]
            == watch.base.QUERY
            | {"through": t["terms"]["end"], "ceiling": 100000, "route": "cap"}
        )
        draw, hidden = row["draw"], row["hidden"]
        connected = stop > p["refreshed"]
        need(row["connected"] is (connected if i in (1, 2) else None))
        should = confirmed and (connected or i != 1) and p["refreshed"] < 1750
        cap = p["end"]
        if i in (1, 2) and connected:
            cap = min(cap, stop)
        if i == 3:
            cap = min(
                [cap]
                + [
                    m["received"] - b
                    for m in msgs
                    if m["event"] != "ok" and m["received"] > b + p["refreshed"]
                ]
            )
        stamps = []
        if should:
            need(p["refreshed"] <= draw < 1750 and draw < hidden <= cap + 45)
            for at, label in row["seen"]:
                need(
                    label == "OA · 100000원 이하"
                    and draw <= at <= hidden
                    and at <= cap + 2
                )
                stamps.append(at)
            need(stamps)
        else:
            need(draw is None and hidden is None and not row["seen"])
        active = hidden is not None and hidden > p["act"]
        if active:
            attempted.append(i)
        need(decision is (valid and active))
        bad = [at for at in stamps if at + b >= change and not valid]
        dwell = first.longest([stamps], p["act"]) if stamps else 0
        result[name] = {
            "mode": mode,
            "eligible": int(valid),
            "success": int(decision and dwell >= 1000),
            "stale": int(bool(bad)),
            "badFrames": len(bad),
            "lag": bad[-1] + b - change if bad else 0,
            "span": bad[-1] - bad[0] if bad else 0,
            "dwell": dwell,
            "seen": int(bool(stamps)),
            "attempt": int(active),
            "failed": int(active and not valid),
        }
    need(t["requested"] == p["requested"] == attempted)
    return end, result


def validate(doc):
    need(len(doc["runs"]) == 2 and doc["browser"] == "153.0.8010.12")
    by = {k: [] for k in ARMS}
    previous = 0
    for rep, run in enumerate(doc["runs"]):
        need(
            run["versions"] == first.ref.VERSIONS
            and run["end"] == [0, 0, 0]
            and run["ids"] == {"OA": 10, "OB": 11}
        )
        need([t["mode"] for t in run["trials"]] == list(CASES)[:: -1 if rep else 1])
        for t in run["trials"]:
            previous, results = check(t, previous)
            for n, v in results.items():
                by[n].append(v)
    return by


def summary(data):
    result = []
    modes = list(CASES)
    for cases in [modes, modes[:10], modes[10:12], modes[12:]]:
        a = {m: [r for r in rows if r["mode"] in cases] for m, rows in data.items()}
        d = watch.stats(a)
        for m, rows in a.items():
            d[m]["failed"] = sum(r["failed"] for r in rows)
        result.append(d)
    return result


def verified():
    watch.verified()
    raw = PATH.read_bytes()
    need(sha(raw) == "17c94a67bce9bc62632586028e16d862b79536aff299e283b86220ec739c206d")
    doc = json.loads(raw)
    original = json.loads(watch.PATH.read_bytes())["hashes"]
    del original["catch_renew_honour_notice.cjs"]
    original["catch_renew_honour_single.cjs"] = sha(
        (ROOT / "optional/catch_renew_honour_single.cjs").read_bytes()
    )
    need(doc["hashes"] == original)
    need(
        sha((ROOT / "optional/catch_renew_honour_single_live.py").read_bytes())
        == "4f57a8c1636c84a9c5da05192443f9b53e3faa5803ed7bf9287f8b91c9afe49c"
    )
    need(
        sha((ROOT / "research/catch-renew-honour-single-plan.ko.md").read_bytes())
        == "c66efc6af1a366e2c074032d9491739a9e0e4bdfa30144251e61b98dd02a6cd4"
    )
    return validate(doc)


if __name__ == "__main__":
    print(json.dumps(summary(verified()), indent=2))
