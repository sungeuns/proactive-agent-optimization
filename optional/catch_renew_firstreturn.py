"""Recompute the FirstReturn browser result from local recordings."""

import json
from hashlib import sha256
from statistics import median

from . import catch_renew_firstreturn_capture as trial

ROOT = trial.ROOT
OUT = ROOT / "results/catch-renew-firstreturn.json"
PIN = "055af7db08a43e136268b2177df1471bffa638e9929287bb1ae97935cda12853"
ARMS = trial.ARMS
LIMIT = 450
POS = ("fresh", "again")
integer = trial.woo.integer


def need(x):
    if not x:
        raise ValueError("Inconsistent FirstReturn observation")


def check_quote(q, price, fee, stock):
    trial.woo.gate.verify("quote", q)
    need(q["version"] == 0 and q["status"] == (201 if stock else 400))
    if stock:
        need(type(q["amount"]) is int and q["amount"] == price + fee)
    else:
        need(q["amount"] is None)


def replay_pages(row):
    initial, edit = row["initial"], row["edit"]
    s = row["state"]
    p = 105000 if s in ("again", "same", "lower") else 120000
    middle = {"same": 104000, "lower": 105000}.get(s, 120000)
    final = 104000 if s == "lower" else 105000
    for moment, price in [(initial, p), (edit, final)]:
        need(moment["price"] == price)
        trial.woo.gate.cold.verify(
            "read",
            {
                "amount": price,
                "html": moment["html"],
                "begin": moment["at"],
                "end": moment["at"],
            },
        )
    need(initial["fee"] == 5000 and initial["stock"] is True)
    check_quote(initial["receipt"], p, 5000, True)
    need(
        edit["fee"] == (5001 if s == "fee" else 5000)
        and edit["stock"] is (s != "stock")
    )
    clock = [
        initial["at"],
        initial["receipt"]["begin"],
        initial["receipt"]["end"],
        row["enrolled"],
        row["killed"],
        edit["start"],
        edit["saved"],
        edit["at"],
        row["restart"],
        row["retry"],
    ]
    need(clock == sorted(clock) and all(type(t) is int for t in clock))
    changes = [[f"OW-X{i:03}", 105000] for i in range(1, 101)]
    changes.insert(row["rank"] - 1, ["OW-D", final])
    changes.insert(0, ["OW-D", middle])
    return trial.pages(initial, edit | {"changes": changes})


def outcome(state, key, second):
    if state == "off":
        return "off"
    if state == "fee":
        return "fee"
    if state == "stock":
        return "unavailable"
    if second:
        return "seen"
    if state in ("same", "lower") or (state == "again" and key in ("html", "json")):
        return "same"
    return "card"


def check_run(row, second, pages):
    start = row["retry" if second else "restart"]
    arms = row["repeat" if second else "arms"]
    carts = row["retry_carts" if second else "first_carts"]
    quotes = dict(carts)
    need(len(quotes) == len(carts) and set(arms) == set(ARMS))
    end = start
    for _, q in carts:
        check_quote(q, row["edit"]["price"], row["edit"]["fee"], row["edit"]["stock"])
        need(
            q["store"] == "demo"
            and q["sku"] == "OW-D"
            and q["last"] == 3
            and q["units"] == 1
            and q["currency"] == "KRW"
        )
        need(end <= q["begin"] <= q["end"] < q["validUntil"])
        end = q["end"]
    for key in ARMS:
        a = arms[key]
        action = outcome(row["state"], key, second)
        need(a["action"]["status"] == action)
        verify = action in ("card", "fee", "unavailable")
        need(verify == (key in quotes))
        calls = [f"page/{i}" for i in range(0, 102, 20)] if key == "history" else [key]
        if action == "off":
            calls = []
        need(integer(a["pages"], 0, 6) == len(calls))
        if verify:
            calls.append("cart/" + key)
        need(len(a["trace"]) == len(calls))
        prev = start
        total = 0
        for route, (url, t0, t1, n) in zip(calls, a["trace"], strict=True):
            need(route == url and prev <= t0 and t0 + row["lag"] <= t1)
            if url.startswith("cart/"):
                q = quotes[key]
                need(t0 + row["lag"] <= q["begin"] <= q["end"] <= t1)
                need(n == len(trial.body(q)))
            else:
                need(n == len(pages[url]))
            total += n
            prev = t1
        need(total == a["bytes"])
        if action != "off":
            need(prev <= a["decision"])
            if not second:
                need(a["decision"] <= row["retry"])
        if action == "card":
            need(a["action"] == {"status": "card", "amount": 110000, "version": 3})
            display = a["display"]
            need(
                display["key"] == key and display["text"] == key + " · OW-D · 110,000원"
            )
            need(a["decision"] <= display["append"] <= display["shown"] <= row["retry"])
            need(display["shown"] < quotes[key]["validUntil"])
            need(integer(a["ms"], 1, 60000) == display["shown"] - start)
        else:
            need(
                a["ms"] is None
                and "display" not in a
                and a["action"] == {"status": action}
            )


def valid(r, k, deadline=LIMIT, save=False):
    ms = r["arms"][k]["ms"]
    extra = r["restart"] - r["edit"]["saved"] if save else 0
    return ms is not None and ms + extra < deadline


def scores(rows, k):
    times = [r["arms"][k]["ms"] for r in rows if r["arms"][k]["ms"] is not None]
    return {
        "displayed": len(times),
        "median_displayed_ms": median(times),
        "before_deadline": sum(valid(r, k) for r in rows),
        "since_save": sum(valid(r, k, save=True) for r in rows),
        "by_state": {s: sum(valid(r, k) for r in rows if r["state"] == s) for s in POS},
        "by_lag": {
            str(d): sum(valid(r, k) for r in rows if r["lag"] == d) for d in (40, 120)
        },
        "sensitivity": {
            str(d): sum(valid(r, k, d) for r in rows)
            for d in (300, 350, 400, 450, 500, 1000)
        },
        "public_bytes": sum(
            n
            for r in rows
            for url, _, _, n in r["arms"][k]["trace"]
            if not url.startswith("cart/")
        ),
        "public_requests": sum(r["arms"][k]["pages"] for r in rows),
        "all_bytes": sum(r["arms"][k]["bytes"] for r in rows),
    }


def summarize(data):
    need(data["sources"] == trial.sources() and data["browser"] == "153.0.8010.12")
    rows = data["rows"]
    design = [c for n in (1, 2) for c in trial.design(n)]
    need(len(rows) == len(design) == 34)
    for row, case in zip(rows, design, strict=True):
        need(all(type(row[k]) is type(v) and row[k] == v for k, v in case.items()))
        pages = replay_pages(row)
        for second in (False, True):
            check_run(row, second, pages)
    eligible = [r for r in rows if r["state"] in POS]
    return {
        "sha256": PIN,
        "shops": 2,
        "forced_stops": len(rows),
        "edits": len(rows) * 102,
        "eligible": len(eligible),
        "limit_exclusive": LIMIT,
        "trial_carts": sum(len(r["first_carts"]) for r in rows),
        "retry_carts": sum(len(r["retry_carts"]) for r in rows),
        "false_cards": sum(
            a["ms"] is not None
            for r in rows
            if r["state"] not in POS
            for a in r["arms"].values()
        ),
        "second_cards": sum(
            a["ms"] is not None for r in rows for a in r["repeat"].values()
        ),
        "arms": {k: scores(eligible, k) for k in ARMS},
        "to_steps": {
            k: {
                "gained": sum(valid(r, "steps") and not valid(r, k) for r in eligible),
                "lost": sum(valid(r, k) and not valid(r, "steps") for r in eligible),
            }
            for k in ARMS
            if k != "steps"
        },
    }


def replay():
    raw = trial.OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return summarize(json.loads(raw))


def frozen():
    doc = replay()
    need(json.loads(OUT.read_bytes()) == doc)
    return doc


if __name__ == "__main__":
    print(json.dumps(frozen(), indent=2))
