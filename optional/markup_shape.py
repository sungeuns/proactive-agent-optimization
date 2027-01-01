"""Audit equal-text layout interventions and a separate one-item seller notice."""

import argparse
import json
from collections import Counter
from hashlib import sha256
from itertools import pairwise

from . import markup_channel as channel
from . import markup_live as live
from .markup_live import END, LIMIT, RUNS, exact, fields, need, parse

PLAN = channel.PLAN.with_name("markup-shape-plan.ko.md")
OUT = channel.OUT.with_name("markup-shape.json")
MODES = channel.MODES
VARIANTS = "ABCDEF"
METHODS = tuple(mode + v for mode in MODES for v in VARIANTS)
PREFLIGHT = tuple(mode + v for mode in MODES for v in "BC")
LENGTHS = (1, 5, 13, 43, 121)
PRIMARY = {
    f"p{n}-{kind}": schedule
    for n in LENGTHS
    for kind, schedule in (("late", "HHL"), ("brief", "HLH"))
}
CONTROLS = {
    "cut": "HHL",
    "never": "HHH",
    "revoke": "HHL",
    "expiry": "HHL",
    "stale": "HHL",
    "phantom": "HHH",
    "shift": "HHL",
}
CASES = PRIMARY | CONTROLS
PAIRS = ("BA", "CB", "DB", "DC", "EB", "EC", "DE", "FB", "FE", "DF")


def measured(run):
    return OUT.parent / "measured" / f"markup-shape-{run}.json"


def preflight(records, index):
    # The seller's calibration sees no later checkout or alert result.
    fields(records, PREFLIGHT)
    high = live.offer("H")
    for m, meta in records.items():
        channel.extracted(
            ("preflight", m[:-1]), meta, channel.quote("unknown", high), high, index
        )

    def passes(variant):
        return all(
            records[mode + variant]["quotes"] == 1
            and not records[mode + variant]["truncated"]
            for mode in MODES
        )

    choice = "C" if passes("C") and not passes("B") else "B"
    return choice, records


def notice(name, step, cart):
    # Only the short notice can diverge from the independently probed cart.
    if name == "stale" and step == 2:
        cart = live.offer("H")
    elif name == "phantom" and step == 1:
        cart = live.offer("L")
    sentence = (
        f"LEAD-B 국내 비회원 단품 가격 {cart['unit']:,}원 배송비 {cart['shipping']:,}원"
    )
    title = "단품 배송 안내"
    html = (
        f'<!doctype html><html lang="ko"><meta charset="utf-8"><title>{title}</title>'
        f"<main><article><h1>{title}</h1><p>{sentence}</p></article></main></html>"
    )
    return cart, html.encode(), f"{title}\n{sentence}"


def publications(row, name, step, cart, index, choice, html):
    need(row["sameText"] is True and row["paired"] is True)
    sizes, hashes = row["bytes"], row["hashes"]
    fields(sizes, VARIANTS)
    fields(hashes, VARIANTS)
    length = 43
    if name in PRIMARY:
        length = int(name.split("-")[0][1:])
    elif name == "cut":
        length = 512
    elif name == "shift" and step == 0:
        length = 1
    for v in VARIANTS:
        need(type(sizes[v]) is int and 0 < sizes[v] <= 800 * 1024)
        channel.digest(hashes[v])
        if v not in "DE":
            channel.remember(index, ("size", length, v), sizes[v])
            channel.remember(
                index, ("html", hashes[v]), (sizes[v], length, v, cart["shipping"])
            )
    need(sizes["D"] == len(html) < sizes["A"] < sizes["B"] == sizes["C"])
    need(sizes["F"] == sizes["B"] - len("<article></article>"))
    need(hashes["D"] == sha256(html).hexdigest())
    need(hashes["E"] == hashes[choice] and sizes["E"] == sizes[choice])
    need(len(set(hashes.values())) == 5)


def short_read(meta, mode, text):
    body = (("# " if mode == "markdown" else "") + text).encode()
    exact(
        meta,
        {
            "sha256": sha256(body).hexdigest(),
            "bytes": len(body),
            "extractor": "raw-html",
            "gets": 1,
            "truncated": False,
            "quotes": 1,
            "ld": False,
        },
    )


def comparable(mode, record):
    # Absolute Markdown links may contain different fixed-width sample IDs.
    if mode == "text":
        return record
    return {k: v for k, v in record.items() if k != "sha256"}


def read(row, name, step, cart, index, calibration):
    choice, preview = calibration
    disclosed, html, text = notice(name, step, cart)
    publications(row, name, step, cart, index, choice, html)
    active = () if row["revoked"] else METHODS
    fields(row["seen"], active)
    fields(row["extract"], active)
    expected, samples = {}, {}
    for m in active:
        mode, variant = m[:-1], m[-1]
        meta = row["extract"][m]
        if variant == "D":
            short_read(meta, mode, text)
            expected[m] = channel.quote("line", disclosed)
        else:
            expected[m] = channel.extracted(mode, meta, row["seen"][m], cart, index)
            if meta["truncated"]:
                need(expected[m]["source"] == "unknown")
            props = comparable(mode, meta)
            channel.remember(
                index, (mode, "input", row["hashes"][variant]), (props, expected[m])
            )
            if step == 0 and m in preview:
                exact(props, comparable(mode, preview[m]))
        samples[m] = dict(meta, html_bytes=row["bytes"][variant])
        if variant == "E":
            samples[m]["choice"] = choice
    exact(row["seen"], expected)
    return expected, samples


def audit(run, data):
    verified = channel.audit(
        run,
        data,
        plan=PLAN,
        cases=CASES,
        methods=METHODS,
        read=read,
        preflight=preflight,
    )
    # Repeated copies use the same fixture. Longer descriptions must increase
    # the full page size. The shift control changes from one to 43 paragraphs.
    sizes = [
        case["phases"][0]["bytes"]["B"]
        for case in data["cases"]
        if case["name"].endswith("-late") or case["name"] == "cut"
    ]
    need(all(a < b for a, b in pairwise(sizes)))
    return verified


def aggregate(audits, *, details=False):
    def total(names):
        return {
            m: live.sum_counts(t[n][m] for t, _, _ in audits for n in names)
            for m in METHODS
        }

    paired = {}
    for mode in MODES:
        for left, right in PAIRS:
            new, old = mode + left, mode + right
            counts = Counter(both=0, gained=0, lost=0, neither=0)
            for trials, _, _ in audits:
                for name in PRIMARY:
                    case = trials[name]
                    counts[live.outcome(case[new]["hits"], case[old]["hits"])] += 1
            paired[f"{new}_vs_{old}"] = counts

    registration = {m: Counter() for m in METHODS}
    extraction = {m: Counter() for m in METHODS}
    preview = Counter(gets=0, html_bytes=0, extracted_bytes=0, B=0, C=0)
    for _, _, observations in audits:
        for name in PRIMARY:
            first = observations[name][0][0]
            preview[first["textE"]["choice"]] += 1
            for m in PREFLIGHT:
                preview.update(
                    gets=1,
                    html_bytes=first[m]["html_bytes"],
                    extracted_bytes=first[m]["bytes"],
                )
            for step, (samples, seen) in enumerate(observations[name]):
                totals = registration if step == 0 else extraction
                for m, record in samples.items():
                    totals[m].update(
                        reads=1,
                        html_bytes=record["html_bytes"],
                        extracted_bytes=record["bytes"],
                        quotes=record["quotes"],
                        quotes_present=int(record["quotes"] > 0),
                        lines=int(seen[m]["source"] == "line"),
                        truncated=int(record["truncated"]),
                        ld=int(record["ld"]),
                    )

    def maxima(names, start):
        rows = [r for _, t, _ in audits for name in names for r in t[name][start:]]
        return {k: max(row[k] for row in rows) for k in rows[0]}

    cases = len(CASES) * len(audits)
    probes = 3 * cases
    overall = total(CASES)
    checks = sum(c["with_registration"] for c in overall.values())
    reads = sum(c["reads"] + c["watches"] for c in overall.values())
    extra = cases * len(PREFLIGHT)
    result = {
        "totals": total(PRIMARY),
        "paired": paired,
        "registration": registration,
        "extraction": extraction,
        "primary_preflight": preview,
        "max_primary_us": maxima(PRIMARY, 1),
        "max_us": maxima(CASES, 0),
        "accounting": {
            "probes": probes,
            "agent_carts": checks,
            "all_carts": probes + checks,
            "orders": 0,
            "restarts": cases,
            "page_reads": reads,
            "preflight_gets": extra,
            "openclaw_gets": reads + extra,
        },
    }
    if details:
        result["cases"] = {
            name: {
                m: {k: c[k] for k in ("checks", "hits", "first_hit", "timely_receipts")}
                for m, c in total([name]).items()
            }
            for name in PRIMARY
        }
        result["controls"] = {name: total([name]) for name in CONTROLS}
    return result


def report():
    raw = {run: measured(run).read_bytes() for run in RUNS}
    audits = {run: audit(run, parse(payload)) for run, payload in raw.items()}
    need(audits["first"][1] != audits["repeat"][1])
    return {
        "plan_sha256": sha256(PLAN.read_bytes()).hexdigest(),
        "measured_sha256": {
            run: sha256(payload).hexdigest() for run, payload in raw.items()
        },
        "deadline_us": END,
        "limit_krw": LIMIT,
        "runs": {run: aggregate([result]) for run, result in audits.items()},
        "pooled": aggregate(list(audits.values()), details=True),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    doc = report()
    if args.write:
        OUT.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    exact(parse(OUT.read_bytes()), doc)
    print("Layout and notice trial verified", doc["pooled"]["accounting"])


if __name__ == "__main__":
    main()
