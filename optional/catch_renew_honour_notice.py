"""Independent checks for the display and merchant-change trials."""

import json

from . import catch_renew_honour as base
from .catch_renew_honour import ROOT, answer, need, prices, sha
from .catch_renew_honour_notice_live import CASES

PATH = ROOT / "results/measured/catch-renew-honour-notice.json"
ARMS = ("last", "after", "before", "ttl200", "ttl125")


def check_messages(t):
    p, mode = t["page"], t["mode"]
    msgs = p["messages"]
    kinds = [m["event"] for m in msgs if m["event"] != "ok"]
    need(
        kinds
        == {
            "fee": ["before", "after"],
            "stock": ["before", "after"],
            "cancel": ["before"],
            "blind": ["after"],
            "lateFee": ["after"],
        }.get(mode, [])
    )
    need(len(msgs) >= 10 and len(msgs) <= len(t["wire"]))
    before = 0
    for i, w in enumerate(t["wire"]):
        # A stop can be emitted in the same clock millisecond as the last renewal.
        need(w["sent"] >= before and w["event"] in ("ok", "before", "after"))
        if w["sent"] == before:
            need(t["wire"][i - 1]["event"] == "ok" and w["event"] == "before")
        before = w["sent"]
        if w["event"] == "before":
            need(p["start"] + 640 <= before <= t["changing"] + 2)
        if w["event"] == "after":
            need(before >= t["change"]["at"])
        if i < len(msgs):
            m = msgs[i]
            need(w["sent"] == m["sent"] and w["event"] == m["event"])
            need(
                m["sent"] + 87
                <= w["relayed"]
                <= m["received"] + 2
                <= p["start"] + p["end"] + 2
            )
        else:
            need(w["event"] == "ok" and w["sent"] >= p["start"] + p["end"] - 180)
    return msgs


def through(messages, period):
    expiry = 0
    for m in messages:
        if expiry and m["received"] >= expiry:
            return expiry
        if m["event"] != "ok":
            return m["received"]
        expiry = m["sent"] + period
        if m["received"] >= expiry:
            return m["received"]
    return expiry


def foundation(t, previous, cases):
    mode = t["mode"]
    p = t["page"]
    b = p["start"]
    end = b + p["end"]
    need(p["blank"] is True and p["end"] >= 2250 and end < t["terms"]["end"])
    need(t["reg"] == "back" and t["name"] == cases[mode])
    need(t["terms"]["end"] == (t["terms"]["start"] // 1000 + 5) * 1000)
    for i, (state, cart) in enumerate(zip(t["setup"], t["history"], strict=True)):
        need(state == prices("full" if i == 1 else "stable") | {"at": state["at"]})
        need(previous <= state["at"])
        if i == 2:
            need(state["at"] <= t["terms"]["start"] <= cart["started"])
        answer(cart, "base", state, state["at"], b)
        previous = cart["finished"]
    need(len(t["history"]) == 3)
    answer(t["initial"], "cap", prices("stable"), previous, b)
    need(
        t["checks"]
        == [
            {"status": "empty", "items": []},
            {
                "status": "check",
                "items": [
                    {
                        "sku": "OA",
                        "revision": 3,
                        "total": 100000,
                        "until": t["terms"]["end"],
                    }
                ],
            },
        ]
    )
    change = t["change"]["at"]
    state = prices(cases[mode])
    need(t["change"] == state | {"at": change})
    need(
        b + 145
        <= b + p["received"]
        <= t["inspect"] + 2
        <= t["ready"] + 2
        < t["changing"]
        <= change
    )
    need(b + 645 <= t["changing"] and p["act"] >= 1695)
    return p, b, end, change, state


def check(t, previous):
    mode = t["mode"]
    p, b, end, change, state = foundation(t, previous, CASES)
    latest = answer(t["last"], "cap", state, max(b + 1345, change), b + p["act"] + 4)
    totals = {
        r: answer(t["actual"][r], r, state, b + p["act"] - 2, end) for r in base.ROUTE
    }
    need(latest == totals["cap"])
    valid = latest is not None and latest <= 100000
    msgs = check_messages(t)
    result = {}
    attempted = []
    for i, (name, row, decision) in enumerate(
        zip(ARMS, p["rows"], p["decisions"], strict=True)
    ):
        need(
            row["index"] == i
            and row["view"]
            == base.QUERY
            | {"through": t["terms"]["end"], "ceiling": 100000, "route": "cap"}
        )
        limit = end
        if i >= 3:
            limit = min(limit, through(msgs, 200 if i == 3 else 125))
        elif i:
            events = ("after", "before") if i == 2 else ("after",)
            limit = min([limit] + [m["received"] for m in msgs if m["event"] in events])
        times = []
        if row["draw"] is not None:
            need(b + row["draw"] >= t["ready"] - 2 and t["ready"] <= limit + 2)
            need(b + row["hidden"] <= limit + 45)
            for at, label in row["seen"]:
                need(
                    label == "OA · 100000원 이하"
                    and row["draw"] <= at <= row["hidden"]
                    and b + at <= limit + 2
                )
                times.append(at)
            need(times)
        else:
            need(row["hidden"] is None and not row["seen"] and limit <= t["ready"] + 12)
        active = row["hidden"] is not None and row["hidden"] > p["act"]
        if active:
            attempted.append(i)
        need(decision is (valid and active))
        bad = [at for at in times if at + b >= change and not valid]
        dwell = base.first.longest([times], p["act"]) if times else 0
        result[name] = {
            "mode": mode,
            "eligible": int(valid),
            "success": int(decision and dwell >= 1000),
            "stale": int(bool(bad)),
            "badFrames": len(bad),
            "lag": bad[-1] + b - change if bad else 0,
            "span": bad[-1] - bad[0] if bad else 0,
            "dwell": dwell,
            "seen": int(bool(times)),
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
            run["versions"] == base.first.ref.VERSIONS
            and run["end"] == [0, 0, 0]
            and run["ids"] == {"OA": 10, "OB": 11}
        )
        need([t["mode"] for t in run["trials"]] == list(CASES)[:: -1 if rep else 1])
        for t in run["trials"]:
            previous, results = check(t, previous)
            for n, v in results.items():
                by[n].append(v)
    return by


def stats(data):
    return {
        k: {
            s: sum(x[s] for x in a)
            for s in ("eligible", "seen", "success", "attempt", "stale", "badFrames")
        }
        | {"maxLag": max(x["lag"] for x in a), "maxSpan": max(x["span"] for x in a)}
        for k, a in data.items()
    }


def verified():
    from .catch_renew_roster_kit import guarded

    raw = PATH.read_bytes()
    need(sha(raw) == "04564c16c9be04db0a1ddc895c1d7127397cd7d7ec8fd4116d496f0b9c4e0b4c")
    doc = json.loads(raw)
    files = [
        "optional/catch_renew_honour_notice.cjs",
        "optional/catch_renew_honour_live.py",
        "tools/offerwatch_renew_honour.js",
        "tools/offerwatch_renew_crossing.js",
        "optional/catch_renew_honour_woo.php",
        "optional/catch_renew_honour_woo_live.py",
    ]
    expected = {(ROOT / name).name: sha((ROOT / name).read_bytes()) for name in files}
    expected[base.first.APP] = sha(guarded())
    need(expected == doc["hashes"])
    for file, checksum in [
        (
            "optional/catch_renew_honour_notice_live.py",
            "866077f23e5df0f4879bd5e3f59ecdc42a3eaf23f87b27b7092c8c32a0c347f8",
        ),
        (
            "tools/offerwatch_renew_honour_window.js",
            "6068fa94b265681f8b9c594a37b2fb22c631d762f883a804137c4d9246dc0e0a",
        ),
        (
            "research/catch-renew-honour-notice-plan.ko.md",
            "310d0a1efd8d36bdf6014825dd806e600efc3f8d14bd5f461d8645ffe2426a10",
        ),
    ]:
        need(sha((ROOT / file).read_bytes()) == checksum)
    return validate(doc)


if __name__ == "__main__":
    print(json.dumps(stats(verified()), indent=2))
