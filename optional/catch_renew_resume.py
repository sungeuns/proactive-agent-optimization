"""Audit six independent cart states, disconnected trials and literal screen runs."""

import json
import sys
from collections import Counter
from datetime import datetime

from tools import offerwatch_renew_resume as feed
from tools.offerwatch_renew_clock import parse_price

from . import catch_renew_resume_capture as capture
from . import catch_renew_resume_cases as design
from . import catch_renew_wave as wave
from .catch_renew_wave import MS, check, digest, plan, same

PINS = {
    "first": "e78d0a1b69ecad4778a61776c8acbc97c60696a34affe87c1df3b77192f7c50e",
    "repeat": "e2d6d78fbd3699dcb19602c7b11cd4dfc1673a7cf69a88f7df70b8c3d7331526",
}
OUT = capture.path("first").with_name("catch-renew-resume.json")


def load(mode):
    raw = capture.path(mode).read_bytes()
    check(digest(raw) == PINS[mode], "record")
    doc = json.loads(raw)
    same(doc["mode"], mode, "mode")
    same(doc["sources"], capture.sources(), "inputs")
    return doc["shop"]


def expected(i, k, r):
    price = wave.unit(k)
    if r == 2 and k != "OW-F" and (i % 4 != 3 or i == 63):
        price += 1000
    return [price, 4000, int(r == 5 and k == "OW-F"), 1, int(r == 3 and k == "OW-C")]


def request(q, stats, kind, keys, c):
    same(q["policy"], kind, "policy")
    start, stop = q["start"], q["end"]
    (t,) = q["trace"]
    same(t[:3], ["POST", "lab-quote", 200], "request")
    check(
        all(type(n) is int and n > 0 for n in t[3:])
        and t[3] >= 100
        and t[4] > t[5] + 100
        and stop - start >= sum(t[6:]),
        "receipt",
    )
    calls, pre, n, us, sessions = next(stats)
    check(
        calls == 3 * int(kind == "cart") and 0 < pre <= n and us > 0 and sessions >= 0,
        "log",
    )
    c.update(requests=1, items=len(keys), queries=n, phpUs=us, wireBytes=t[3] + t[4])
    return q["result"]


def bench(records, rep, stats):
    keys = list(plan.SKUS)
    carts = Counter()
    boards = Counter()
    history = []
    old = None
    previous = 0
    currency = {"zone": "04524", "quantity": 1, "currency": "KRW"}
    for r, case in zip(range(1, 7), records, strict=True):
        page = case["page"]
        end = (page["base"] + 30) * 1000
        same(page["state"]["counts"], [2, 2, int(r == 3)], "hold")
        check(
            previous <= page["state"]["at"] * MS <= page["ready"] * MS < end * MS,
            "state",
        )
        rows = {k: expected(i, k, r) for i, k in enumerate(keys)}
        same(list(page["catalog"]), keys, "public catalog")
        for k, rec in page["catalog"].items():
            offer = rec["offer"]
            check(
                int(offer["price"]) == rec["unit"] == rows[k][0]
                and datetime.fromisoformat(
                    offer["validThrough"].replace("Z", "+00:00")
                ).timestamp()
                * 1000
                == rec["until"]
                == end,
                "terms",
            )
        q = case["board"]
        result = request(q, stats, "full", keys, boards)
        same(result, {**currency, "rows": rows, "at": result["at"]}, "public totals")
        check(
            page["ready"] <= q["start"] // MS <= result["at"] <= q["end"] // MS,
            "observed",
        )
        previous = q["end"]
        prices = {}
        for q, k in zip(case["cart"], keys[:: -1 if rep else 1], strict=True):
            check(previous <= q["start"] < q["end"] < end * MS, "cart order")
            previous = q["end"]
            got = request(q, stats, "cart", [k], carts)
            unit, shipping, fee, _, held = rows[k]
            oracle = (
                {"status": 400, "error": wave.wc.HELD}
                if held
                else {
                    "status": 201,
                    "unit": unit,
                    "shipping": shipping,
                    "fee": fee,
                    "total": unit + shipping + fee,
                }
            )
            same(got, {**currency, "sku": k, **oracle}, "cart truth")
            prices[k] = got.get("total")
        if r < 6:
            old = feed.publish(
                old, feed.u.render(("demo", plan.ZONE, r, rows)), result["at"], end
            )
        history.append(prices)
    return history, old, {"guest": dict(carts), "public": dict(boards)}


def choose(history, joined, method):
    result = {}
    for k in plan.SKUS:
        if k == "OW-G":
            continue
        cap = history[joined - 1][k]
        if history[-1][k] is None or history[-1][k] > cap:
            continue
        if method == "now":
            result[k] = 6
            continue
        indices = {"previous": [5], "baseline": [joined]}.get(method, range(joined, 6))
        for i in indices:
            amount = history[i - 1][k]
            if amount is None and method != "skip":
                result.pop(k, None)
            elif amount is not None and amount > cap:
                result[k] = i
    return result


def payload(page, fmt, board, old, method, joined, records, end):
    p = board["result"]
    if method in feed.MODES:
        data = feed.publish(
            old, feed.u.render(("demo", "04524", 6, p["rows"])), p["at"], end
        )
        addition = {"packet": data.decode(), "marker": feed.marker(data).decode()}
    else:
        steps = {
            "now": [],
            "baseline": [joined],
            "previous": [5],
            "history": [1, 2, 3, 4, 5],
        }
        addition = {
            "rows": [
                [i, records[i - 1]["board"]["result"]["rows"]] for i in steps[method]
            ]
        }
    prices = {
        k: plan.feed.document(rec, fmt, True) for k, rec in page["catalog"].items()
    }
    for k, text in prices.items():
        same(parse_price(text, fmt), (wave.unit(k), end), "rendered price and deadline")
    return feed.u.pack({"prices": prices, "until": end, **addition})


def visible(row, start, valid, counts):
    # Count any glimpse of an ineligible message. Only uninterrupted valid runs count.
    wave.visible(row, start, valid, counts)
    seen = []
    for index, k in enumerate(plan.FACES):
        begin = last = None
        for group in row["frames"]:
            t, label = group[index]
            if label != k or t >= start + 2000 * MS:
                begin = None
                continue
            if begin is None or t - last > 100 * MS:
                begin = t
            last = t
            if t - begin >= 500 * MS and k in valid:
                seen.append(k)
                break
    counts["visible"] = len(seen)
    return seen


def trial(row, rep, history, old, stats, records):
    joined, fmt, m = row["join"], row["format"], row["method"]
    page = row["sale"]
    start = wave.catalog(page, "plain", 2) * MS
    cutoff = start + 1000 * MS
    pub = row["public"]
    check(
        page["ready"] * MS
        <= pub["start"]
        < pub["end"]
        < start
        <= row["since"]
        < row["ready"]
        < cutoff,
        "publication",
    )
    cost = Counter()
    same(
        wave.probe(pub, ("full", list(plan.SKUS)), "plain", stats, cost),
        history[-1],
        "published",
    )
    body = payload(page, fmt, pub, old, m, joined, records, start // MS + 2000)
    same(len(body), row["input"], "input")
    selected = choose(history, joined, m)
    valid = set(choose(history, joined, "history"))
    same(row["selected"], selected, "observed selection")
    order = list(plan.SKUS[:: -1 if rep else 1])
    c = Counter(
        targets=len(valid),
        selected=len(selected),
        wrong=len(set(selected) - valid),
        readerNs=row["ready"] - row["since"],
        inputBytes=len(body),
    )
    q = row["quote"]
    check(row["ready"] <= q["start"] < q["end"] < cutoff, "verification")
    same(
        wave.probe(q, ("full", order), "plain", stats, c),
        history[-1],
        "verified totals",
    )
    prev = q["end"]
    confirmed = []
    sent = []
    used = []
    for k in order:
        if k not in selected:
            continue
        if k not in row["decisions"]:
            check(row["finish"] >= cutoff and prev >= cutoff - 3 * MS, "lost candidate")
            continue
        a, b, ok = row["decisions"][k]
        check(prev <= a <= b and a < cutoff + MS and ok is True, "actual confirmation")
        used.append(k)
        if b < cutoff and k in valid:
            confirmed.append(k)
        prev = b
        if k in row["issued"]:
            t, u, tag = row["issued"][k]
            check(
                k in plan.FACES and b <= t <= u and t < cutoff + MS and tag > 0, "issue"
            )
            prev = u
            sent.append(k)
        elif k in plan.FACES:
            check(b >= cutoff - MS, "unsent")
    same(used, list(row["decisions"]), "confirmations")
    same(sent, list(row["issued"]), "notifications")
    check(prev <= row["finish"], "finish")
    seen = visible(row, start, valid, c)
    c.update(
        confirmed=len(confirmed), issued=len(sent), elapsedNs=row["finish"] - start
    )
    return {
        "counts": dict(c),
        "seller": dict(cost),
        "seen": seen,
        "confirmed": confirmed,
    }


def audit(shop, rep):
    wave.wc.validate_install(shop)
    wave.screens(shop)
    keys = shop["expanded"]
    same(list(keys), list(plan.SKUS), "scope")
    check(
        len(set(keys.values())) == 64
        and all(keys[k] == v for k, v in shop["ids"].items()),
        "identifiers",
    )
    stats = iter(shop["metrics"])
    wave.probe(shop["warm"], ("cart", ["OW-A"]), "warm", stats, Counter())
    history, old, proof = bench(shop["bench"], rep, stats)
    cases = {}
    for row, combo in zip(shop["trials"], design.matrix(rep), strict=True):
        same([row["join"], row["format"], row["method"]], list(combo), "condition")
        cases["-".join(map(str, combo))] = trial(
            row, rep, history, old, stats, shop["bench"]
        )
    check(next(stats, None) is None, "extra request")
    return {"cases": cases, "proof": proof}


def compute():
    runs = [audit(load(m), bool(i)) for i, m in enumerate(PINS)]
    totals = {}
    for method in design.METHODS:
        rows = [
            row["counts"]
            for run in runs
            for k, row in run["cases"].items()
            if k.endswith("-" + method)
        ]
        c = sum(map(Counter, rows), Counter())
        c["maxGapNs"] = max(r["maxGapNs"] for r in rows)
        totals[method] = dict(c)
    return {"runs": runs, "results": totals}


def main():
    doc = compute()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("x") as file:
            json.dump(doc, file, indent=2, sort_keys=True)
    same(doc, json.loads(OUT.read_bytes()), "summary")
    for m, c in doc["results"].items():
        print(m, c.get("confirmed", 0), c.get("visible", 0), c.get("falseDisplay", 0))


if __name__ == "__main__":
    main()
