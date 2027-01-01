"""Reconcile the concurrent local trial with carts, full payloads and pixel traces."""

import json
from collections import Counter

from tools.sale_times import unique

from . import lantern_latch_pulse_gap_window_overlap_batch_shop_run as run
from . import lantern_latch_pulse_gap_window_overlap_shop as source
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

FILE = run.FILE
PIN = "d1e4bde56e7fc775ee959fac6ca245484a18faec563e04be0431f5cc2277144e"
s, base, audit = source.s, source.base, source.audit
SKU, PEER = source.SKUS
ARMS = run.ARMS


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(raw == canonical(doc) and digest(raw) == PIN)
    return doc


def publication(tables, body):
    stamps = [t for t, _ in tables]
    rows = []
    for i in range(500):
        k = f"SKU{i:04d}"
        prices = [board[k] if i < 2 else 99000 for _, board in tables]
        points = [
            [j, v] for j, v in enumerate(prices) if all(v > p for p in prices[j + 1 :])
        ]
        rows.append([k, points])
    want = ["OfferWatch-Trail-1", "Coast", stamps, rows]
    exact(run.shop.merchant.parse(body.encode()), want)


def inputs(row, earliest):
    t = earliest
    tables = []
    previous = 0
    tags = ["target", *(f"watch{i}" for i in range(1, 500))]
    for i, (step, value) in enumerate(
        zip(
            row["steps"],
            (99000, 99000, 99000 if row["case"] == "quiet" else 101000, 99000),
            strict=True,
        )
    ):
        edit, t = audit.edit(step["edit"], t, (value, 99000), 12000)
        if i:
            need(edit["at"] < previous and tables[-1][0] < edit["at"] // 1000)
        previous = edit["until"]
        board, t = base.carts(step["carts"], edit, t, previous)
        tables.append((edit["at"] // 1000, board))
        if i == 1:
            first, body, end = row["opening"]
            s.clock(t, first, end)
            t = end
            publication(tables, body)
            want = digest(
                canonical(
                    dict.fromkeys(tags, source.result("started", through=tables[-1][0]))
                )
            )
            exact(sorted(row["init"]), sorted(ARMS))
            for k in row["order"]:
                begin, got, stop = row["init"][k]
                s.clock(t, begin, stop, previous - 1)
                exact(got, want)
                t = stop
    view = row["view"]
    s.clock(t, view["begin"], view["start"], view["start"] + 5000, previous - 1)
    publication(tables, view["body"])
    exact(view["consent"], row["case"] != "withdrawn")
    exact(view["sale"], previous)
    at = tables[-1][0]
    exact(view["observed"], at)
    entered = tables[-2][1][SKU] > 100000 >= tables[-1][1][SKU]
    response = {
        k: source.result("advanced", through=at, pending=k == "target" and entered)
        for k in tags
    }
    for entry in row["results"].values():
        exact(entry["responses"], digest(canonical(response)))
    deadline = max(
        view["start"] + 5010, max(v["end"] for v in row["results"].values()) + 850
    )
    rise, t = audit.edit(row["rise"], deadline, run.shop.HIGH, 12000)
    _, stop = base.carts(row["rise_carts"], rise, t, rise["until"])
    return edit, tables[-2][0] if entered else None, stop


def checkout(log, view, edit, over, screen, ids):
    start = view["start"]
    firm = start + 5000
    s.clock(start, log["start"], log["end"], edit["until"] - 1)
    need(log["end"] // 1000 < edit["at"] // 1000 + 220)
    out = {
        "finish_ms": log["end"] - start,
        "status": "empty",
        "review_ms": None,
        "check_ms": None,
        "ms": 0,
    }
    if over is None:
        exact(sorted(log), ["end", "responses", "start"])
        return out
    when, ticket = log["review"]
    at = view["observed"]
    exact(ticket, source.result("review", observed=at, over_at=over, total=99000))
    begin, q, stop = log["cart"]
    now = log["check"]
    s.clock(log["start"], when, begin, q["at"], q["end"], stop, now, log["end"])
    exact(
        q,
        {
            "at": q["at"],
            "end": q["end"],
            "sku": SKU,
            "stock": True,
            "quantity": 1,
            "currency": "KRW",
            "unit": 95000,
            "fee": 4000,
            "total": 99000,
            "until": edit["until"],
        },
    )
    need(now < q["at"] + 1600)
    expected = (
        "withdrawn"
        if not view["consent"]
        else "late"
        if firm - now <= 3630
        else "ready"
    )
    exact(log["status"], expected)
    exact("send" in log, expected == "ready")
    args = {
        "sku": SKU,
        "cap": 100000,
        "observed": at,
        "sale": edit["until"],
        "firm": firm,
        "consent": view["consent"],
    }
    exact(run.shop.gate.check(ticket, q, now=now, **args), expected)
    if "send" in log:
        a, ident, b = log["send"]
        s.clock(now, a, b, log["end"])
        exact(run.shop.gate.check(ticket, q, now=b, **args), "ready")
        exact(log["key"], "SKU0000=99000")
        need(type(ident) is int and ident > 0 and (screen, ident) not in ids)
        ids.add((screen, ident))
    out.update(
        status=expected,
        review_ms=when - start,
        check_ms=now - start,
        left_ms=firm - now,
    )
    return out


def grade(doc):
    exact(doc["before"], doc["after"])
    exact(doc["before"]["orders"], 0)
    exact(doc["sources"], run.sources())
    exact(len(doc["templates"]), 2)
    for template in doc["templates"]:
        exact(sorted(template.values()), sorted([*run.old.PANELS, "blank"]))
        need(all(len(k) == 64 and bytes.fromhex(k).hex() == k for k in template))
    prior = frames = unknown = gap = carts = 0
    cases = {}
    counts = {k: Counter() for k in ARMS}
    ids = set()
    for i, (row, (name, position)) in enumerate(
        zip(doc["cases"], run.CASES, strict=True)
    ):
        exact(row["case"], name)
        exact(row["position"], position)
        exact(row["order"], ARMS if i % 2 == 0 else ARMS[::-1])
        for collection in ("results", "screens"):
            exact(sorted(row[collection]), sorted(ARMS))
        edit, over, stop = inputs(row, prior)
        view = row["view"]
        carts += 10
        cases[name] = {}
        for arm in row["order"]:
            screen = row["screens"][arm]
            exact(screen["screen"], row["order"].index(arm))
            log = row["results"][arm]
            stats = checkout(log, view, edit, over, screen["screen"], ids)
            carts += "cart" in log
            samples = screen["samples"]
            s.clock(prior, samples[0][0], samples[0][2], row["steps"][0]["edit"][0])
            s.clock(stop, samples[-1][0], samples[-1][2])
            mark = log["send"][0] if "send" in log else log["start"]
            spans, g, u = s.periods(
                samples, mark, log["end"], dict.fromkeys(source.SKUS, 99000)
            )
            frames += len(samples)
            unknown += u
            gap = max(gap, g)
            exact(spans[PEER], [])
            exact(len(spans[SKU]), int("send" in log))
            if spans[SKU]:
                event = spans[SKU][0]
                need(not event["wrong"] and not event["shared"])
                s.clock(mark, event["first"], event["cleared"], view["start"] + 4999)
                stats.update(
                    ms=event["ms"],
                    first_ms=event["first"] - view["start"],
                    clear_ms=event["cleared"] - view["start"],
                )
            valid = over is not None and view["consent"]
            totals = counts[arm]
            totals["valid"] += valid
            totals["timely"] += valid and stats["ms"] >= 3000
            totals["unwanted"] += not valid and bool(spans[SKU])
            totals[stats["status"]] += 1
            cases[name][arm] = stats
        prior = max(v["samples"][-1][2] for v in row["screens"].values())
    return {
        "cases": cases,
        "methods": counts,
        "panels": len(ids),
        "frames": frames,
        "unknown": unknown,
        "max_gap_ms": gap,
        "carts": carts,
    }


if __name__ == "__main__":
    print(json.dumps(grade(read()), sort_keys=True))
