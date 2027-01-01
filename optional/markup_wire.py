"""Reconstruct discovery, freshness, conditional HTTP and cart decisions from local traces."""

import argparse
import json
import re
from collections import Counter
from hashlib import sha256
from itertools import accumulate

from . import markup_live as live
from .markup_channel import digest, remember
from .markup_live import END, LIMIT, RUNS, SKU, exact, fields, need, parse

PLAN = live.PLAN.with_name("markup-wire-plan.ko.md")
OUT = live.OUT.with_name("markup-wire.json")
METHODS = ("full", "tag", "link", "fresh", "confirm")
PRIMARY = {
    "late": "HHL",
    "unit": "HHP",
    "brief": "HLH",
    "long": "H" * 24 + "P",
    "noise": "H" * 24 + "P",
    "old": "HHL",
    "missing": "HHP",
}
CONTROLS = {
    "never": "HHH",
    "revoke": "HHL",
    "expiry": "HHL",
    "restamp": "HHL",
    "just": "HHL",
    "phantom": "HHL",
    "wrong": "HHL",
    "unsafe": "HHL",
    "future": "HHL",
}
CASES = PRIMARY | CONTROLS
PAIRS = (
    ("fresh", "link"),
    ("confirm", "fresh"),
    ("confirm", "tag"),
    ("tag", "full"),
    ("link", "full"),
)


def measured(run):
    need(run in RUNS)
    return OUT.parent / "measured" / f"markup-wire-{run}.json"


def notice(name, step, cart):
    """Construct the seller response, including intentionally defective reports."""
    now = step * 60
    price, sku, stamp = cart, SKU, now
    if name == "phantom" and step == 1:
        price = live.offer("L")
    if step == len(CASES[name]) - 1:
        if name == "missing":
            return None, b"missing"
        if name == "wrong":
            sku = "OTHER"
        age = {"old": 60, "restamp": 0, "just": 59, "future": -1}
        if name in age:
            price, stamp = live.offer("H"), now - age[name]
    data = {
        "sku": sku,
        "unit": price["unit"],
        "shipping": price["shipping"],
        "asOf": stamp,
    }
    return data, json.dumps(data, separators=(",", ":")).encode()


def product(row, name, step, code, index):
    ref = row["link"]
    if name == "unsafe":
        need(ref is None)
    else:
        need(isinstance(ref, str) and re.fullmatch(r"notice-[0-9a-f]{16}\.json", ref))
        remember(index, ("case", name), ref)
        remember(index, ("link", ref), name)
    item = row["product"]
    fields(item, ("sha", "raw", "zip"))
    sha = digest(item["sha"])
    need(type(item["raw"]) is int and type(item["zip"]) is int)
    need(0 < item["zip"] < item["raw"] <= 800 * 1024)
    # Remove the ASCII href and the one deliberately variable comment before
    # comparing raw document lengths for the same store and pricing preset.
    href = ref or "https://example.invalid/not-local.json"
    comment = f"<!-- revision {step} -->" if name == "noise" else ""
    remember(index, ("size", code), item["raw"] - len(href) - len(comment))
    # Only the noise case deliberately invalidates the HTML on every tick.
    scope = (name, code, step if name == "noise" else None)
    remember(index, ("page", scope), item)
    remember(index, ("input", sha), scope)
    return item


def response_bytes(kind, status, length, etag):
    """Count the lab's HTTP/1.1 response framing separately from its body."""
    reason = {200: "OK", 304: "Not Modified", 404: "Not Found"}[status]
    headers = [
        f"HTTP/1.1 {status} {reason}",
        "Cache-Control: no-cache",
        "Content-Security-Policy: default-src 'none'; frame-src 'self'; connect-src 'self'; style-src 'unsafe-inline'; base-uri 'none'",
        "Vary: Accept-Encoding",
        "Date: Thu, 01 Jan 1970 00:00:00 GMT",
        "Connection: keep-alive",
        "Keep-Alive: timeout=5",
    ]
    if etag:
        headers.append(f"ETag: {etag}")
    if status != 304:
        mime = "text/html" if kind == "product" else "application/json"
        headers.extend(
            (
                f"Content-Type: {mime}; charset=utf-8",
                "Content-Encoding: gzip",
                f"Content-Length: {length}",
            )
        )
    return length + sum(len(h) + 2 for h in headers) + 2


def response(kind, sha, raw, size, *, tagged=False, condition=None, status=200):
    tag = f'W/"{sha}"' if tagged else None
    if tag and condition == tag:
        status, raw, size = 304, 0, 0
    return {
        "kind": kind,
        "status": status,
        "sha": sha,
        "raw": raw,
        "zip": size,
        "wire": response_bytes(kind, status, size, tag),
        "etag": tag,
        "condition": condition,
    }


def read(name, step, cart, item, method, saved, logs, index):
    need(isinstance(logs, list) and len(logs) in (1, 2))
    expected = []
    price, source = cart, "product"
    if saved["link"] is not None:
        data, raw = notice(name, step, cart)
        sha = sha256(raw).hexdigest()
        # Compression output can vary by zlib build. Recompute the payload and
        # require the same compressed length for every identical response.
        need(isinstance(logs[0], dict))
        size = logs[0].get("zip")
        need(type(size) is int and 20 <= size <= len(raw) + 32)
        remember(index, ("notice", sha), size)
        expected.append(
            response("notice", sha, len(raw), size, status=200 if data else 404)
        )
        if not data:
            source = "missing"
        elif data["sku"] != SKU:
            source = "invalid"
        elif method != "link" and not 0 <= step * 60 - data["asOf"] < 60:
            source = "age"
        elif method == "confirm" and data["unit"] + data["shipping"] <= LIMIT:
            source = "confirm"
        else:
            price, source = data, "notice"
    if source != "notice":
        http = response(
            "product",
            item["sha"],
            item["raw"],
            item["zip"],
            tagged=method == "tag",
            condition=saved["etag"],
        )
        expected.append(http)
        saved["etag"] = http["etag"]
        if http["status"] == 304:
            price, source = saved, "cached"
    exact(logs, expected)
    saved.update(unit=price["unit"], shipping=price["shipping"])
    return {k: saved[k] for k in ("unit", "shipping")} | {"source": source}


def traffic(records):
    return Counter(
        gets=len(records),
        products=sum(item["kind"] == "product" for item in records),
        notices=sum(item["kind"] == "notice" for item in records),
        not_modified=sum(item["status"] == 304 for item in records),
        fallbacks=int(len(records) == 2),
        raw=sum(item["raw"] for item in records),
        zip=sum(item["zip"] for item in records),
        wire=sum(item["wire"] for item in records),
    )


def observe(row, name, step, code, active, state, index):
    item = product(row, name, step, code, index)
    seen, costs = {}, {}
    for m in active:
        records = row["requests"][m]
        seen[m] = read(name, step, live.offer(code), item, m, state[m], records, index)
        costs[m] = traffic(records)
        if not step and m in ("link", "fresh", "confirm"):
            state[m]["link"] = row["link"]
    return seen, costs


def trial(
    case, number, sequence, first, index, *, cases=CASES, reader=observe, extra=()
):
    fields(case, ("name", "restart", "staleRejected", "phases"))
    name = tuple(cases)[number]
    need(case["name"] == name and isinstance(case["phases"], list))
    need(case["restart"] is True and case["staleRejected"] is True)
    scores = {m: Counter(watches=1, with_registration=1) for m in sequence}
    state = {
        m: {"spent": 0, "done": False, "revoked": False, "link": None, "etag": None}
        for m in sequence
    }
    timings, registration, revisits = [], {}, {m: Counter() for m in sequence}
    first_offer = None
    for step, (code, row) in enumerate(zip(cases[name], case["phases"], strict=True)):
        fields(
            row,
            (
                *live.CLOCKS,
                "order",
                "revoked",
                "first",
                "probe",
                "requested",
                "carts",
                "messages",
                "accepted",
                "rows",
                "product",
                "link",
                "requests",
                "seen",
                "state",
                *extra,
            ),
        )
        offset = (3 * number + step) % len(sequence)
        exact(row["order"], sequence[offset:] + sequence[:offset])
        cart = live.offer(code)
        exact(row["probe"], cart)
        exact(row["first"], first)
        last = step == len(cases[name]) - 1
        revoked = name == "revoke" and last
        need(row["revoked"] is revoked)
        active = () if revoked else sequence
        fields(row["requests"], active)
        timing = live.clocks(row, active, step == 0, name == "expiry" and last)
        timings.append(dict(timing, cart_at_us=row["cartAt"]))
        seen, costs = reader(row, name, step, code, active, state, index)
        for m, stats in costs.items():
            scores[m].update(stats)
            if step:
                revisits[m].update(stats)
            else:
                registration[m] = stats
        exact(row["seen"], seen)
        checks = {
            m: cart
            for m, v in seen.items()
            if not step
            or (not state[m]["spent"] and v["unit"] + v["shipping"] <= LIMIT)
        }
        exact(row["carts"], checks)
        first += 1 + len(checks)
        eligible = not revoked and cart["total"] <= LIMIT
        if eligible and first_offer is None:
            first_offer = step
        candidates = checks if eligible else {}
        messages, rows = live.deliveries(row, candidates, step == 0)
        if step:
            for m, saved in state.items():
                saved["spent"] += int(m in checks)
                saved["done"] |= m in rows
                saved["revoked"] = revoked
                hit = m in rows and row["ack"] < END
                scores[m]["eligible"] = int(first_offer is not None)
                scores[m].update(
                    reads=int(m in seen),
                    checks=int(m in checks),
                    with_registration=int(m in checks),
                    attempts=int(m in messages),
                    withheld=int(m in candidates and m not in messages),
                    timely_receipts=int(m in messages and row["accepted"]),
                    late_receipts=int(m in messages and not row["accepted"]),
                    suppressed=int(m in messages and row["accepted"] and m not in rows),
                    insertions=int(m in rows),
                    late_screens=int(m in rows and not hit),
                    hits=int(hit),
                    first_hit=int(hit and first_offer == step),
                )
        exact(row["state"], state)
    return first, scores, timings, registration, revisits


def replay(run, data, *, plan, methods, cases, reader, extra=(), phase_extra=()):
    """Share the enrollment, cart and display rules across HTTP reader trials."""
    fields(
        data,
        (
            "run",
            "browser",
            "end",
            "limit",
            "plan_sha256",
            "cases",
            "orders",
            "cartCount",
            *extra,
        ),
    )
    need(run in RUNS and data["run"] == run)
    need(data["plan_sha256"] == sha256(plan.read_bytes()).hexdigest())
    need(
        isinstance(data["browser"], str)
        and re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", data["browser"])
    )
    exact([data["end"], data["limit"], data["orders"]], [END, LIMIT, 0])
    need(isinstance(data["cases"], list) and len(data["cases"]) == len(cases))
    sequence = methods if run == "first" else methods[::-1]
    first, index, trials, timing, registration, revisits = 1, {}, {}, {}, {}, {}
    for i, (name, case) in enumerate(zip(cases, data["cases"], strict=True)):
        try:
            first, trials[name], timing[name], registration[name], revisits[name] = (
                trial(
                    case,
                    i,
                    sequence,
                    first,
                    index,
                    cases=cases,
                    reader=reader,
                    extra=phase_extra,
                )
            )
        except ValueError as error:
            raise ValueError(f"Invalid {run} ledger in {name}") from error
    exact(data["cartCount"], first - 1)
    return trials, timing, registration, revisits


def audit(run, data):
    return replay(run, data, plan=PLAN, methods=METHODS, cases=CASES, reader=observe)


def comparisons(audits, methods, names, pairs):
    paired = {}
    for new, old in pairs:
        counts = Counter(both=0, gained=0, lost=0, neither=0)
        for trials, *_ in audits:
            for n in names:
                counts[
                    live.outcome(trials[n][new]["hits"], trials[n][old]["hits"])
                ] += 1
        paired[f"{new}_vs_{old}"] = counts
    totals = {
        m: live.sum_counts(a[0][n][m] for a in audits for n in names) for m in methods
    }
    return {"totals": totals, "paired": paired}


def aggregate(
    audits,
    *,
    details=True,
    methods=METHODS,
    primary=PRIMARY,
    controls=CONTROLS,
    pairs=PAIRS,
):
    def total(names, part=0):
        return {
            m: live.sum_counts(a[part][n][m] for a in audits for n in names)
            for m in methods
        }

    def maximum(names, start=0):
        rows = [
            row
            for _, timing, _, _ in audits
            for n in names
            for row in timing[n][start:]
        ]
        return {k: max(row[k] for row in rows) for k in rows[0]}

    cases = primary | controls
    probes = len(audits) * sum(map(len, cases.values()))
    overall = total(cases)
    checks = sum(c["with_registration"] for c in overall.values())
    summary = comparisons(audits, methods, primary, pairs)
    result = {
        "totals": summary["totals"],
        "registration": total(primary, 2),
        "revisits": total(primary, 3),
        "paired": summary["paired"],
        "max_us": maximum(cases),
        "max_primary_us": maximum(primary, 1),
        "accounting": {
            "probes": probes,
            "agent_carts": checks,
            "all_carts": checks + probes,
            "orders": 0,
            "restarts": len(audits) * len(cases),
            "page_reads": sum(c["gets"] for c in overall.values()),
            "response_bytes": sum(c["wire"] for c in overall.values()),
        },
    }
    if details:
        result["cases"] = {n: total([n]) for n in primary}
        result["controls"] = {n: total([n]) for n in controls}
    return result


def prefixes(
    data, *, methods=METHODS, names=("long", "noise"), count=lambda r: r["wire"]
):
    """Count the first 10× saving and whether the final cut preserves it."""
    cumulative, thresholds = {}, {}
    for case in data["cases"]:
        name = case["name"]
        if name not in names:
            continue
        curves = {}
        for m in methods:
            curves[m] = list(
                accumulate(
                    sum(count(r) for r in p["requests"][m]) for p in case["phases"]
                )
            )
        cumulative[name] = curves
        pairs = {}
        for method in methods[1:]:
            for reference in ("full", "tag"):
                if method == reference:
                    continue
                reached = [
                    n
                    for n, (cost, base) in enumerate(
                        zip(curves[method], curves[reference], strict=True), 1
                    )
                    if 10 * cost <= base
                ]
                pairs[f"{method}_vs_{reference}"] = {
                    "first": reached[0] if reached else None,
                    "final": len(case["phases"]) in reached,
                }
        thresholds[name] = pairs
    return {"cumulative": cumulative, "thresholds": thresholds}


def summary(plan, measured, audit, aggregate, prefixes):
    raw = {run: measured(run).read_bytes() for run in RUNS}
    records = {run: parse(data) for run, data in raw.items()}
    audits = {run: audit(run, data) for run, data in records.items()}
    need(audits["first"][1] != audits["repeat"][1])
    links = [
        c["phases"][0]["link"]
        for data in records.values()
        for c in data["cases"]
        if c["name"] != "unsafe"
    ]
    need(len(links) == len(set(links)))
    return {
        "plan_sha256": sha256(plan.read_bytes()).hexdigest(),
        "measured_sha256": {
            run: sha256(payload).hexdigest() for run, payload in raw.items()
        },
        "deadline_us": END,
        "limit_krw": LIMIT,
        "runs": {
            run: aggregate([result], details=False) | prefixes(records[run])
            for run, result in audits.items()
        },
        "pooled": aggregate(list(audits.values())),
    }


def report():
    return summary(PLAN, measured, audit, aggregate, prefixes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    doc = report()
    if args.write:
        OUT.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    exact(parse(OUT.read_bytes()), doc)
    print(
        "Verified conditional requests, freshness and displays",
        doc["pooled"]["accounting"],
    )


if __name__ == "__main__":
    main()
