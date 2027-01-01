"""Rebuild seller summaries and compare each display with six separate guest carts."""

import json
import sys
from collections import Counter
from struct import pack

from tools.offerwatch_renew_clock import parse_price

from . import catch_renew_keepsake_capture as capture
from . import catch_renew_keepsake_cases as design
from . import catch_renew_resume as s
from .catch_renew_resume import MS, check, digest, feed, plan, same, wave

PINS = {
    "first": "5b82b1afbd486ae185b55ca8da0088c17eded060fb2e738e0d6b5bb7ffeb8fd2",
    "repeat": "c70d22baf19b452dd004025e036fa78c90174098117461037834fdf185feea27",
}
OUT = capture.path("first").with_name("catch-renew-keepsake.json")
u = feed.u


def load(mode):
    raw = capture.path(mode).read_bytes()
    check(digest(raw) == PINS[mode], "record")
    doc = json.loads(raw)
    same(doc["mode"], mode, "mode")
    same(doc["sources"], capture.sources(), "inputs")
    return doc["shop"]


def build(history):
    # Walk backwards from the actual carts, ending at the first unavailable SKU.
    points = {}
    walls = {}
    body = bytearray()
    for k in sorted(plan.SKUS):
        price = wall = 0
        records = []
        for r in range(len(history), 0, -1):
            total = history[r - 1][k]
            if total is None:
                walls[k] = wall = r
                break
            if total > price:
                price = total
                records.append([r, total])
        records.reverse()
        body.extend(pack(">II", wall, len(records)))
        for i, amount in records:
            body.extend(pack(">II", i, amount))
        if len(records) > 1:
            points[k] = records[:-1]
    return bytes(body), walls, points


def writes(bench, history):
    prev = None
    summary = []
    for i, b in enumerate(bench, 1):
        st = b["store"]
        check(
            b["board"]["end"] <= st["start"] < st["end"] <= b["cart"][0]["start"],
            "commit before guest carts",
        )
        raw = build(history[:i])[0]
        check(
            0 < len(raw) == st["bytes"] < st["db"] and st["db"] % 512 == 0,
            "database size",
        )
        items = b["board"]["result"]["rows"]
        csv = u.render(("demo", "04524", i, items))
        mark = u.pack(
            {
                "version": "OfferWatch-Continuous-1",
                "shop": "demo",
                "zone": "04524",
                "revision": i,
                "digest": digest(csv),
                "products": digest(u.pack(sorted(items))),
                "previous": digest(prev) if prev else None,
                "state": digest(raw),
            }
        )
        same(st["head"], mark.decode(), "marker and payload")
        prev = mark
        summary.append(
            {
                "bytes": len(raw),
                "csv": len(csv),
                "db": st["db"],
                "ns": st["end"] - st["start"],
            }
        )
    return summary


def expected(history, profile, method):
    valid = {}
    candidate = []
    held = 0
    for i, k in enumerate(plan.SKUS):
        if k == "OW-G":
            continue
        join, cap = design.prefs(profile, i, k)
        last = None
        for r in range(join, 6):
            total = history[r - 1][k]
            if total is None:
                last = None
            elif total > cap:
                last = r
        if history[-1][k] <= cap and last is not None:
            valid[k] = last
        if method == "stale":
            held += 1
        elif history[-1][k] <= cap:
            if method == "bit" and (join != 1 or cap != history[0][k]):
                held += 1
            elif (
                method == "now"
                or (method == "previous" and last == 5)
                or (method in ("bit", "archive", "compact") and last is not None)
            ):
                candidate.append(k)
    return valid, sorted(candidate), held


def packet(row, bench, history, until):
    q = row["public"]["result"]
    m = row["method"]
    req = {
        "current": u.render(("demo", "04524", 6, q["rows"])).decode(),
        "at": q["at"],
        "until": until,
    }
    public = {}
    if m in ("stale", "compact"):
        req["head"] = bench[4 if m == "stale" else 5]["store"]["head"]
        public = {"blocked": True}
    elif m == "previous":
        req["previous"] = public["previous"] = history[4]
    elif m == "bit":
        eligible = []
        for k in sorted(plan.SKUS):
            last = max((i for i in range(5) if history[i][k] is None), default=-1)
            eligible.append(
                any(history[i][k] > history[0][k] for i in range(last + 1, 5))
            )
        public = {
            "bitmap": format(
                sum(int(ok) << i for i, ok in enumerate(eligible)), "016x"
            ),
            "first": history[0],
        }
        req.update(public)
    if m in ("archive", "compact"):
        if m == "archive":
            entries = []
            raw = None
            for i, c in enumerate(bench[:5], 1):
                data = c["board"]["result"]
                old = u.render(("demo", "04524", i, data["rows"]))
                entries.append([old.decode(), data["at"]])
                raw = feed.publish(raw, old, data["at"], until)
            req["archive"] = entries
            raw = feed.publish(raw, req["current"].encode(), q["at"], until)
        else:
            _, walls, highs = build(history)
            raw = u.pack(
                {
                    "format": feed.FORMAT,
                    "shop": "demo",
                    "zone": "04524",
                    "first": 1,
                    "revision": 6,
                    "issued": q["at"],
                    "until": until,
                    "items": q["rows"],
                    "breaks": walls,
                    "highs": highs,
                }
            )
        public = {"packet": raw.decode(), "stamp": feed.marker(raw).decode()}
    same(row["response"], public, "seller data")
    same(row["requestBytes"], len(u.pack(req)), "request size")
    fmt = row["format"]
    prices = {
        k: plan.feed.document(v, fmt, True) for k, v in row["sale"]["catalog"].items()
    }
    for k, item in prices.items():
        same(parse_price(item, fmt), (wave.unit(k), until), "price and expiry")
    same(
        row["input"],
        len(u.pack({"prices": prices, "until": until, "public": public})),
        "agent input",
    )
    return len(u.pack(public))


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
        <= row["sent"]
        <= row["ready"],
        "start",
    )
    seller = Counter()
    same(
        wave.probe(pub, ("full", list(plan.SKUS)), "plain", stats, seller),
        history[-1],
        "published",
    )
    public_bytes = packet(row, records, history, start // MS + 2000)
    c = Counter(
        inputBytes=row["input"],
        sellerBytes=public_bytes,
        requestBytes=row["requestBytes"],
        readerNs=row["ready"] - row["sent"],
        sellerNs=row["sent"] - row["since"],
    )
    m = row["method"]
    golden, picked, held = expected(history, row["profile"], m)
    same(row["result"], {"picked": picked, "held": held}, "private result")
    valid = set(golden)
    selected = set(picked)
    order = list(plan.SKUS[:: -1 if rep else 1])
    approved = duplicate = None
    if m in ("compact", "archive") and selected:
        approved = [
            {"sku": k, "total": history[-1][k], "revision": 6, "witness": golden[k]}
            for k in order
            if k in selected
        ]
        duplicate = []
    same(row["accepted"], approved, "approved")
    same(row["duplicate"], duplicate, "exactly once")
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
        held=held,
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
    records = shop["bench"]
    proof["writes"] = writes(records, history)
    cases = {}
    for row, combo in zip(shop["trials"], design.matrix(rep), strict=True):
        same([row["profile"], row["format"], row["method"]], list(combo), "condition")
        cases["-".join(combo)] = trial(row, rep, history, stats, records)
    check(next(stats, None) is None, "extra request")
    return {"cases": cases, "proof": proof}


def compute():
    runs = [audit(load(m), bool(i)) for i, m in enumerate(PINS)]
    totals = {}
    for scene in design.PROFILES:
        for method in design.METHODS:
            rows = [
                run["cases"][f"{scene}-{fmt}-{method}"]["counts"]
                for run in runs
                for fmt in ("html", "json")
            ]
            c = Counter()
            for r in rows:
                c.update(r)
            for k in ("maxGapNs", "approvalNs", "elapsedNs", "readerNs", "sellerNs"):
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
                    "targets",
                    "confirmed",
                    "wrong",
                    "held",
                    "faceTargets",
                    "visible",
                    "falseDisplay",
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
