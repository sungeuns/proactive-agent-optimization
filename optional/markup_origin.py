"""Replay product, replicated and live price reads, including request traffic."""

import argparse
import json
from hashlib import sha256

from . import markup_live as live
from . import markup_wire as wire
from .markup_channel import remember
from .markup_live import RUNS, exact, fields, need, parse

END = live.END
LIMIT = live.LIMIT
PLAN = wire.PLAN.with_name("markup-origin-plan.ko.md")
OUT = wire.OUT.with_name("markup-origin.json")
METHODS = ("full", "tag", "fresh", "copy", "direct", "source")
LONG = {
    "stable": "H" * 24 + "P",
    "noise": "H" * 24 + "P",
    "postage": "H" * 24 + "L",
    "early": "H" * 24 + "L",
}
SHORT = {"restamp": "HHL", "just": "HHP", "brief": "HLH", "missing": "HHL"}
PRIMARY = LONG | SHORT
CONTROLS = {
    "split": "HHL",
    "proxy": "HHL",
    "never": "HHH",
    "revoke": "HHL",
    "expiry": "HHL",
    "unsafe": "HHL",
}
CASES = PRIMARY | CONTROLS
PAIRS = (
    ("source", "copy"),
    ("direct", "fresh"),
    ("source", "direct"),
    ("source", "full"),
    ("source", "tag"),
    ("copy", "fresh"),
)


def measured(run):
    need(run in RUNS)
    return OUT.parent / "measured" / f"markup-origin-{run}.json"


def quote(code):
    cart = live.offer(code)
    return {k: cart[k] for k in ("sku", "unit", "shipping")}


def notice(name, step, method):
    """Derive the expected notice without consulting the reported reader price."""
    code = CASES[name][step]
    final = step == len(CASES[name]) - 1
    if final and name == "missing":
        return None, b"missing"
    if final and name == "proxy":
        code = "H"
    if method in ("fresh", "copy"):
        if final and name in ("postage", "restamp", "just", "split"):
            code = "H"
        if step == 1 and name == "early":
            code = "L"
    price = quote(code)
    if method == "fresh":
        price["asOf"] = 61 if final and name == "just" else step * 60
    return price, json.dumps(price, separators=(",", ":")).encode()


def queries(row, name, step, code, active):
    final = step == len(CASES[name]) - 1
    read = (
        step
        and active
        and name != "unsafe"
        and not (final and name in ("missing", "proxy"))
    )
    expected = ("direct", "source") if read else ()
    fields(row["queries"], expected)
    intervals = {}
    for method in expected:
        record = row["queries"][method]
        fields(record, ("sku", "unit", "shipping", "start", "finish"))
        start, finish = record["start"], record["finish"]
        need(type(start) is int and type(finish) is int)
        need(row["requested"][method] <= start < finish <= row["cartAt"])
        exact(record, quote(code) | {"start": start, "finish": finish})
        intervals[method] = (start, finish)
    if intervals:
        a, b = sorted(intervals.values())
        need(a[1] <= b[0])
    return {m: end - start for m, (start, end) in intervals.items()}


def request(records, link, index):
    """Account for the fixed local GET, the differing leaf and the conditional header."""
    need(isinstance(records, list) and 1 <= len(records) <= 2)
    sent = 0
    replies = []
    for item in records:
        need(isinstance(item, dict))
        payload = dict(item)
        length = payload.pop("sentBytes", None)
        need(type(length) is int)
        condition = payload.get("condition")
        need(condition is None or isinstance(condition, str))
        leaf = "product" if payload.get("kind") == "product" else link
        need(leaf is not None)
        header = f"If-None-Match: {condition}\r\n" if condition else ""
        base = length - len(leaf) - len(header)
        need(100 <= base <= 4096)
        remember(index, ("get",), base)
        replies.append(payload)
        sent += length
    return replies, sent


def compact_response(name, step, m, saved, replies, item, page, index):
    price, raw = notice(name, step, m)
    sha = sha256(raw).hexdigest()
    size = replies[0].get("zip")
    need(type(size) is int)
    if size:
        need(20 <= size <= len(raw) + 32)
        remember(index, ("notice", sha), size)
    http = wire.response(
        "notice",
        sha,
        len(raw),
        size,
        status=200 if price else 404,
        tagged=price is not None and m in ("copy", "source"),
        condition=saved["etag"],
    )
    need(bool(size) == (http["status"] != 304))
    saved["etag"] = http["etag"]
    expected = [http]
    if price is None:
        expected.append(wire.response("product", item["sha"], item["raw"], item["zip"]))
        price, source = page, "missing"
    elif http["status"] == 304:
        price, source = saved, "cached"
    else:
        source = "notice"
    exact(replies, expected)
    saved.update(unit=price["unit"], shipping=price["shipping"])
    return {"unit": saved["unit"], "shipping": saved["shipping"], "source": source}


def observe(row, name, step, code, active, state, index):
    elapsed = queries(row, name, step, code, active)
    # The "split" control freezes both the product and the copy at the old price.
    page_code = "H" if name == "split" else code
    page = live.offer(page_code)
    item = wire.product(row, name, step, page_code, index)
    seen, costs = {}, {}
    for m in active:
        saved = state[m]
        logs = row["requests"][m]
        replies, sent = request(logs, row["link"], index)
        if saved["link"] is not None:
            seen[m] = compact_response(name, step, m, saved, replies, item, page, index)
        else:
            seen[m] = wire.read(name, step, page, item, m, saved, replies, index)
            if not step and m not in ("full", "tag"):
                saved["link"] = row["link"]
        stats = wire.traffic(logs)
        stats.update(
            sent=sent,
            total=sent + stats["wire"],
            queries=int(m in elapsed),
            query_us=elapsed.get(m, 0),
        )
        costs[m] = stats
    return seen, costs


def audit(run, data):
    proof = wire.replay(
        run,
        data,
        plan=PLAN,
        methods=METHODS,
        cases=CASES,
        reader=observe,
        extra=("quoteCount",),
        phase_extra=("queries",),
    )
    scores, timings, *_ = proof
    exact(
        data["quoteCount"],
        sum(result["queries"] for case in scores.values() for result in case.values()),
    )
    for case in data["cases"]:
        for row, t in zip(case["phases"], timings[case["name"]], strict=True):
            t["query_us"] = max(
                (q["finish"] - q["start"] for q in row["queries"].values()), default=0
            )
    return proof


def aggregate(audits, *, details=True):
    result = wire.aggregate(
        audits,
        details=details,
        methods=METHODS,
        primary=PRIMARY,
        controls=CONTROLS,
        pairs=PAIRS,
    )
    for label, names in (("long", LONG), ("short", SHORT)):
        result[label] = wire.comparisons(audits, METHODS, names, PAIRS)
    for group in (result, result["long"], result["short"]):
        group["ranking"] = {
            label: sorted(METHODS, key=lambda m: group["totals"][m][metric])
            for label, metric in (("response", "wire"), ("total", "total"))
        }
    all_costs = live.sum_counts(
        s for scores, *_ in audits for case in scores.values() for s in case.values()
    )
    result["accounting"].update(
        request_bytes=all_costs["sent"],
        total_bytes=all_costs["total"],
        quote_reads=all_costs["queries"],
    )
    return result


def prefixes(data):
    return wire.prefixes(
        data, methods=METHODS, names=LONG, count=lambda r: r["wire"] + r["sentBytes"]
    )


def report():
    return wire.summary(PLAN, measured, audit, aggregate, prefixes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    doc = report()
    if args.write:
        OUT.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    exact(parse(OUT.read_bytes()), doc)
    print(
        "Verified live quotes, HTTP traffic and displayed alerts",
        doc["pooled"]["accounting"],
    )


if __name__ == "__main__":
    main()
