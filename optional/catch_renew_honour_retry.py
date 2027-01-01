"""Time-bounded recovery vs a delayed first check."""

import json

from . import catch_renew_honour_notice as watch
from .catch_renew_honour import ROOT, answer, first, need, prices, sha
from .catch_renew_honour_retry_live import CASES

PATH = ROOT / "results/measured/catch-renew-honour-retry.json"
ARMS = ("continuous", "ttl200", "reopen", "late")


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
        draw, reopen, first_close, hidden = (
            row[k] for k in ("draw", "reopen", "firstClose", "hidden")
        )
        if i < 3:
            need(draw is not None and t["ready"] - 2 <= b + draw <= t["changing"])
        else:
            need(draw is None)
        again = i == 2 and stop < p["refreshed"] and confirmed and p["refreshed"] < 1750
        later = i == 3 and confirmed and p["refreshed"] < 1750
        need((reopen is not None) == (again or later))
        if reopen is not None:
            need(p["refreshed"] <= reopen < 1750)
        if again:
            need(stop - 3 <= first_close <= stop + 45 and first_close < reopen)
        else:
            need(first_close is None)
        if i in (1, 2) and not again:
            need(hidden <= stop + 45)
        if not confirmed and hidden is not None:
            need(hidden <= p["refreshed"] + 5)
        runs = [[], []]
        for at, label in row["seen"]:
            need(label == "OA · 100000원 이하" and at <= hidden <= p["end"])
            if reopen is not None and at >= reopen:
                runs[1].append(at)
            else:
                need(draw is not None and draw <= at <= (first_close or hidden))
                runs[0].append(at)
        need(
            bool(runs[0]) == (draw is not None)
            and bool(runs[1]) == (reopen is not None)
        )
        active = hidden is not None and hidden > p["act"]
        if active:
            attempted.append(i)
        need(decision is (valid and active))
        bad = [at for part in runs for at in part if at + b >= change and not valid]
        dwell = (
            first.longest([runs[1] if reopen is not None else runs[0]], p["act"])
            if any(runs)
            else 0
        )
        result[name] = {
            "mode": mode,
            "eligible": int(valid),
            "success": int(decision and dwell >= 1000),
            "twice": int(again),
            "stale": int(bool(bad)),
            "badFrames": len(bad),
            "lag": bad[-1] + b - change if bad else 0,
            "span": bad[-1] - bad[0] if bad else 0,
            "dwell": dwell,
            "seen": int(any(runs)),
            "attempt": int(active),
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
    for late in (False, True):
        a = {
            m: [r for r in rows if r["mode"].startswith("late") == late]
            for m, rows in data.items()
        }
        d = watch.stats(a)
        for m, rows in a.items():
            d[m]["twice"] = sum(r["twice"] for r in rows)
        result.append(d)
    return result


def verified():
    watch.verified()
    raw = PATH.read_bytes()
    need(sha(raw) == "7f6db4cc04ddcfaf52e93bb35633b13f5f2f248527787f994165ea5246deaafe")
    doc = json.loads(raw)
    first_pass = json.loads(watch.PATH.read_bytes())["hashes"]
    del first_pass["catch_renew_honour_notice.cjs"]
    first_pass["catch_renew_honour_retry.cjs"] = sha(
        (ROOT / "optional/catch_renew_honour_retry.cjs").read_bytes()
    )
    need(doc["hashes"] == first_pass)
    need(
        sha((ROOT / "optional/catch_renew_honour_retry_live.py").read_bytes())
        == "72aafabaad6ccd93a6608c03a4f171337c7d8abeec634e0777394a488c52549a"
    )
    need(
        sha((ROOT / "research/catch-renew-honour-retry-plan.ko.md").read_bytes())
        == "8b7d5ddcd16cf6bea9b1c5a43f18374a91e7153c5eb0b00633f2446cb67bbddd"
    )
    return validate(doc)


if __name__ == "__main__":
    print(json.dumps(summary(verified()), indent=2))
