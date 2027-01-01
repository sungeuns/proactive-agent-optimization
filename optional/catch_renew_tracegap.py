"""Reconstruct cart truth, requests, private verdicts and actual screen timing."""

import json
import sys
from collections import Counter

from tools import offerwatch_renew_tracegap as gaps
from tools.offerwatch_renew_clock import parse_price

from . import catch_renew_resume as s
from . import catch_renew_tracegap_capture as capture
from . import catch_renew_tracegap_cases as design
from .catch_renew_resume import MS, check, digest, feed, plan, same, wave

PINS = {
    "first": "eaa69cdd06b0e2a47c0361c259aa670c1d092b9f3d1cdb698f108a497b7c4e93",
    "repeat": "32ab70ebe530e2da1a72dd5ae05572bfb395db93f26d6e739de78807ccae58a6",
}
OUT = capture.path("first").with_name("catch-renew-tracegap.json")


def load(mode):
    raw = capture.path(mode).read_bytes()
    check(digest(raw) == PINS[mode], "record")
    doc = json.loads(raw)
    same(doc["mode"], mode, "mode")
    same(doc["sources"], capture.sources(), "inputs")
    return doc["shop"]


def verdict(h, cap, method):
    # Explore all completions on each side of the cap. A known outage resets history.
    check(h[-1] == (cap, 1), "final total")
    if method == "now":
        return "yes"
    outcomes = {False}
    for price, stock in h[:-1]:
        if None in (price, stock):
            if method == "block":
                return "hold"
            if method == "skip":
                continue
        outcomes = {
            available and (previous or expensive)
            for previous in outcomes
            for available in ((False, True) if stock is None else (bool(stock),))
            for expensive in ((False, True) if price is None else (price > cap,))
        }
    return "hold" if len(outcomes) == 2 else "yes" if True in outcomes else "no"


def verify_requests(row, records, end, counts):
    m, fmt = row["method"], row["format"]
    raw, archive = design.mask(row["scene"], records)
    prices = {
        k: plan.feed.document(rec, fmt, True)
        for k, rec in row["sale"]["catalog"].items()
    }
    for k, t in prices.items():
        same(parse_price(t, fmt), (wave.unit(k), end), "rendered terms")
    body = {"prices": prices, "until": end}
    if m != "now":
        body["journal"] = gaps.render(raw).decode()
    if m in design.SAFE:
        p = row["public"]["result"]
        body.update(
            current=feed.u.render(("demo", "04524", 6, p["rows"])).decode(),
            issued=p["at"],
        )
    same(len(feed.u.pack(body)), row["input"], "payload")
    h = dict(sorted(raw.items()))
    skipped = {}
    prev = row["since"]
    n = 0
    for _ in range(4 if m == "adaptive" else 1):
        if m in ("once", "adaptive"):
            ask = gaps.plan(h, skipped)
        elif m in ("all", "missing"):
            ask = [
                (k, r)
                for k in h
                for r in range(2, 6)
                if m == "all" or None in h[k][r - 1]
            ]
        else:
            break
        if not ask:
            break
        sent, received, request, reply = row["lookups"][n]
        at, done, size1, size2 = row["service"][n]
        check(
            prev <= sent <= at <= done - 40 * MS
            and done <= received <= row["opened"] <= row["ready"],
            "public lookup before private read",
        )
        prev = received
        same(request, feed.u.pack(ask).decode(), "requested rows")
        data = [archive[pair] for pair in ask]
        same(reply, feed.u.pack(data).decode(), "archive")
        same(
            [size1, size2], [len(request.encode()), len(reply.encode())], "HTTP bodies"
        )
        for (k, r), answer in zip(ask, data, strict=True):
            skipped.setdefault(k, set()).add(r)
            if answer is not None:
                h[k][r - 1] = answer
        counts.update(
            calls=1,
            rows=len(ask),
            misses=data.count(None),
            askBytes=size1,
            replyBytes=size2,
        )
        n += 1
    same([len(row["lookups"]), len(row["service"])], [n, n], "trace count")
    return {k: verdict(v, wave.unit(k) + 4000, m) for k, v in h.items() if k != "OW-G"}


def trial(row, rep, history, stats, records):
    start = wave.catalog(row["sale"], "plain", 2) * MS
    cutoff = start + 1000 * MS
    pub = row["public"]
    check(
        row["sale"]["ready"] * MS
        <= pub["start"]
        < pub["end"]
        < start
        <= row["since"]
        <= row["opened"]
        <= row["ready"],
        "start",
    )
    seller = Counter()
    same(
        wave.probe(pub, ("full", list(plan.SKUS)), "plain", stats, seller),
        history[-1],
        "published",
    )
    c = Counter(inputBytes=row["input"], readerNs=row["ready"] - row["since"])
    status = verify_requests(row, records, start // MS + 2000, c)
    same(row["status"], status, "observed verdicts")
    valid = set(s.choose(history, 1, "history"))
    selected = {k for k, v in status.items() if v == "yes"}
    hold = {k for k, v in status.items() if v == "hold"}
    order = list(plan.SKUS[:: -1 if rep else 1])
    q = row["quote"]
    before, after = row["approval"]
    check(
        row["ready"] <= q["start"] < q["end"] <= before <= after <= row["finish"],
        "final quote",
    )
    same(
        wave.probe(q, ("full", order), "plain", stats, c),
        history[-1],
        "verified totals",
    )
    confirmed = selected & valid if after < cutoff else set()
    prev = after
    sent = []
    for k in order:
        if k not in selected or k not in plan.FACES:
            continue
        if k not in row["issued"]:
            check(row["finish"] >= cutoff - MS, "lost notification")
            continue
        t, u, tag = row["issued"][k]
        check(prev <= t <= u <= row["finish"] and t < cutoff + MS and tag > 0, "issue")
        sent.append(k)
        prev = u
    same(sent, list(row["issued"]), "issued")
    seen = s.visible(row, start, valid, c)
    c.update(
        targets=len(valid),
        selected=len(selected),
        wrong=len(selected - valid),
        held=len(hold),
        heldTargets=len(hold & valid),
        confirmed=len(confirmed),
        issued=len(sent),
        approvalNs=after - start,
        elapsedNs=row["finish"] - start,
    )
    return {
        "counts": dict(c),
        "seller": dict(seller),
        "seen": seen,
        "confirmed": sorted(confirmed),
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
    history, _, proof = s.bench(shop["bench"], rep, stats)
    records = [case["board"]["result"]["rows"] for case in shop["bench"]]
    cases = {}
    for row, combo in zip(shop["trials"], design.matrix(rep), strict=True):
        same([row["scene"], row["format"], row["method"]], list(combo), "condition")
        cases["-".join(combo)] = trial(row, rep, history, stats, records)
    check(next(stats, None) is None, "extra request")
    return {"cases": cases, "proof": proof}


def compute():
    runs = [audit(load(m), bool(i)) for i, m in enumerate(PINS)]
    totals = {}
    for scene in design.SCENES:
        for method in design.METHODS:
            rows = [
                run["cases"][f"{scene}-{fmt}-{method}"]["counts"]
                for run in runs
                for fmt in ("html", "json")
            ]
            c = Counter()
            for r in rows:
                c.update(r)
            for k in ("maxGapNs", "approvalNs", "elapsedNs", "readerNs"):
                c[k] = max(r[k] for r in rows)
            totals[scene + "-" + method] = dict(c)
    return {"runs": runs, "results": totals}


def main():
    doc = compute()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("x") as file:
            json.dump(doc, file, indent=2, sort_keys=True)
    same(doc, json.loads(OUT.read_bytes()), "summary")
    for m, c in doc["results"].items():
        print(
            m,
            *[
                c.get(k, 0)
                for k in (
                    "confirmed",
                    "wrong",
                    "held",
                    "visible",
                    "falseDisplay",
                    "calls",
                    "rows",
                    "misses",
                    "askBytes",
                    "replyBytes",
                    "approvalNs",
                    "elapsedNs",
                    "maxGapNs",
                    "lateFrames",
                    "unknown",
                )
            ],
        )


if __name__ == "__main__":
    main()
