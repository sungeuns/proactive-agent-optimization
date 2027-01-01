"""Audit local directory reads, price pages, private decisions and virtual displays."""

import argparse
import base64
import gzip
import json
from collections import Counter

from tools.sitemap_queue import Queue, scope, snapshot

from .woo.prices import require
from .woo.reader import SKU, price_of
from .woo.screen import decode, inspect
from .woo.sitemap_trial import END, LANES, MAPS, PLAN, PROGRESS, REPORT, STEP, mapping
from .woo.sweep_wire import SKUS, parse, tag


def unpack(raw):
    return gzip.decompress(base64.b64decode(raw, validate=True))


def read(req, path, cache, bodies, counts):
    target, status, length, key = req
    cached = cache.get(path) == key
    require(
        target == path and status == (304 if cached else 200),
        "Wrong conditional request",
    )
    compressed = base64.b64decode(bodies[key], validate=True)
    require(
        tag(compressed) == key and length == (0 if cached else len(compressed)),
        "Corrupt body",
    )
    cache[path] = key
    counts.update(reads=1, body=length, conditional=int(cached))
    return gzip.decompress(compressed).decode()


def checkout(result, low, high, amount):
    doc, (start, end, total, fee, discount) = result
    require(
        low <= start <= end <= high
        and total == price_of(doc) == amount
        and not doc["tax"]
        and discount == doc["discount"] == 10000
        and fee == doc["shipping"] == (15000 if amount == 105000 else 0),
        "Invalid cart amount or clock",
    )
    return end


def score(data, row, lane):
    counts = Counter()
    kind, position = row["case"]
    order = [(99 - position + i) % 100 for i in range(100)]
    links = [data["links"][i] for i in order]
    host = scope(links)
    pairs = list(zip(data["ids"], SKUS, strict=True))
    before = unpack(data["bodies"][row["registration"]["map"][0][3]]).decode()
    initial = snapshot(before.encode(), host)
    require(initial.keys() >= set(links), "Unknown page")
    cache = {}
    reg = row["registration"][lane]
    if lane in MAPS:
        directory = "/day" if lane == "day" else "/map"
        (req,) = reg
        raw = read(req, directory, cache, data["bodies"], counts)
        require(raw == mapping(before, lane == "day"), "Changed enrollment")
        q = Queue(links, snapshot(raw.encode(), host))
    else:
        require(not reg, "Unexpected setup read")
    counts["setup_body"] = counts["body"]
    counts["setup"] = counts["reads"]
    base = row["base"]
    display = None
    require(
        len(row["rounds"]) == 2
        and (0 if kind == "scheduled" else STEP if kind == "delivery" else 1)
        <= row["start"]
        < END,
        "Unknown observation span",
    )
    for step, rec in enumerate(row["rounds"]):
        low = base + step * STEP
        src = rec["source"]
        scan = rec["scans"][lane]
        require(
            low
            <= src["start"]
            <= src["built"]
            <= scan["at"]
            <= rec["done"]
            < low + STEP,
            "Invalid observation time",
        )
        amount = (
            105000
            if kind == "fee" or (kind == "delivery" and not step)
            else 110000
            if kind == "higher"
            else 90000
        )
        checkout(rec["reference"], scan["at"], rec["done"], amount)
        if kind != "delivery" or step:
            require(base + row["start"] <= src["start"], "Price not available yet")
        raw = unpack(src["origin"])
        current = snapshot(raw, host)
        dirty = {
            i for i, link in enumerate(data["links"]) if current[link] != initial[link]
        }
        expected = {99}
        if kind == "scheduled":
            expected = set()
        if kind == "busy":
            expected.update(i for i, v in enumerate(src["prices"]) if v == 159000)
            require(len(expected) == 4, "Missing traffic")
        require(
            dirty == expected
            and len(src["prices"]) == 100
            and src["prices"][-1] == (120000 if kind == "higher" and step else 100000)
            and all(
                v == (159000 if i in expected else 150000)
                for i, v in enumerate(src["prices"][:-1])
            ),
            "Changed source",
        )
        calls = list(scan["http"])
        require(1 <= len(calls) <= 2, "Budget exceeded")
        reasons = []
        if lane in MAPS:
            text = read(calls.pop(0), directory, cache, data["bodies"], counts)
            stale = kind == "frozen" or (kind == "late" and not step)
            require(
                text == mapping(before if stale else raw.decode(), lane == "day"),
                "Unexpected XML",
            )
            plan = q.plan(snapshot(text.encode(), host), 1)
            picks = [order[n - 1] for n in plan]
            reasons = list(plan.values())
        elif lane in ("grid", "api"):
            picks = list(range(100))
        else:
            picks = order[step * 2 : step * 2 + 2]
        require(picks == scan["picks"] and reasons == scan["why"], "Invalid selection")
        if lane in ("grid", "api"):
            jobs = [("/" + lane, pairs)]
        else:
            prefix = "item_data" if lane.endswith("_data") else "item"
            jobs = [(f"/{prefix}/{i:02}", [pairs[i]]) for i in picks]
        rows = []
        for (path, binding), call in zip(jobs, calls, strict=True):
            text = read(call, path, cache, data["bodies"], counts)
            rows += parse(path, text, binding, base // 1000, base // 1000 + 5)
        require(
            rows == [[*pairs[i], src["prices"][i], 1] for i in picks],
            "Mismatched price or identity",
        )
        wanted = [s for _, s, p, stock in rows if stock and p <= 110000]
        require(scan["wanted"] == wanted, "Wrong public candidate")
        needed = bool(wanted) and display is None and not (step and kind == "stop")
        require(
            needed == (lane in rec["received"]) == (lane in rec["decisions"]),
            "Unexpected private request",
        )
        require(
            (rec["revoked"] is not None) == (not step and kind == "stop"),
            "Wrong revocation",
        )
        retry = False
        if needed:
            counts["carts"] += 1
            arrived = checkout(rec["received"][lane], scan["at"], rec["done"], amount)
            state, at = rec["decisions"][lane]
            if kind == "stop":
                require(arrived <= rec["revoked"] <= at, "Bad stop time")
            expect = (
                "inactive"
                if kind == "stop"
                else "ineligible"
                if amount > 100000
                else "recorded"
            )
            require(
                arrived <= at <= rec["done"] and state == expect, "Invalid decision"
            )
            retry = lane == "retry" and state == "ineligible"
            if state == "recorded":
                display = at - base
        if lane in MAPS:
            q.confirm(plan, plan if retry else ())
    view = row["screens"][lane]
    requested = view["requested_ms"]
    present = display is not None
    require(
        row["receipts"][lane] == ([[SKU, 90000]] if present else [])
        and (
            (requested is None and not present)
            or (present and display <= requested < END)
        ),
        "Unexpected receipt",
    )
    eligible = kind not in ("stop", "fee", "higher")
    verdict = inspect(view["samples"], start=row["start"], end=END, eligible=eligible)
    require(
        view["score"] == verdict
        and all(present and requested <= p["by"] for p in verdict["brackets"]),
        "Unattributed display",
    )
    outcome = verdict["outcome"] if verdict["coverage"] else "unknown"
    counts.update(
        {outcome: 1, "requested": int(present), "samples": len(decode(view["samples"]))}
    )
    counts["max_gap"] = max(
        b - a for a, b in zip(view["samples"]["ticks"], view["samples"]["ticks"][1:])
    )
    return counts


def verify(data, *, partial=False):
    require(
        len(data["ids"]) == len(set(data["ids"])) == len(data["links"]) == 100
        and data["versions"]["wordpress"] == "7.2"
        and data["versions"]["woocommerce"] == "11.4.1",
        "Wrong installation",
    )
    trials = data["trials"]
    require(
        [tuple(t["case"]) for t in trials]
        == list(PLAN[: len(trials)] if partial else PLAN)
        and (partial or data["orders"] == 0),
        "Incomplete observations",
    )
    counts = {}
    for row in trials:
        require(
            price_of(row["initial"]) == price_of(row["reset"]) == 140000,
            "Price control failed",
        )
        for key in ("registration", "screens", "receipts"):
            require(row[key].keys() == set(LANES), "Missing lane")
        for rec in row["rounds"]:
            require(
                rec["scans"].keys() == set(LANES)
                and rec["received"].keys() <= set(LANES)
                and rec["decisions"].keys() <= set(LANES),
                "Unexpected reads",
            )
        by_lane = counts.setdefault(row["case"][0], {k: Counter() for k in LANES})
        for lane in LANES:
            c = score(data, row, lane)
            by_lane[lane]["max_gap"] = max(c.pop("max_gap"), by_lane[lane]["max_gap"])
            by_lane[lane].update(c)
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--accept-run", action="store_true")
    args = parser.parse_args()
    raw = (PROGRESS if args.accept_run else REPORT).read_bytes()
    summary = verify(json.loads(raw))
    print(json.dumps(summary, ensure_ascii=False))
    if args.accept_run:
        with REPORT.open("xb") as out:
            out.write(raw)


if __name__ == "__main__":
    main()
