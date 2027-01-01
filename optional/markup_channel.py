"""Replay the equal-text publication trial using the saved WooCommerce ledgers."""

import argparse
import json
import re
from collections import Counter
from hashlib import sha256

from . import markup_live as live
from .markup_live import END, LIMIT, RUNS, exact, fields, need, parse

PLAN = live.PLAN.with_name("markup-channel-plan.ko.md")
OUT = live.OUT.with_name("markup-channel.json")
READERS = ("css", "line", "markdown", "text")
MODES = READERS[2:]
VARIANTS = "ABC"
METHODS = tuple(reader + v for reader in READERS for v in VARIANTS)
LAYOUTS = ("normal", "renamed", "long", "lead")
PRIMARY = {
    f"{layout}-{kind}": schedule
    for layout in LAYOUTS
    for kind, schedule in (("late", "HHL"), ("brief", "HLH"))
}
CONTROLS = {"never": "HHH", "revoke": "HHL", "expiry": "HHL", "stale": "HHL"}
CASES = PRIMARY | CONTROLS
VERSION = "2026.12.12"


def measured(run):
    return OUT.parent / "measured" / f"markup-channel-{run}.json"


def remember(index, key, value):
    """Identical retained hashes must describe compatible observations."""
    need(index.setdefault(key, value) == value)


def digest(value):
    need(isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value))
    return value


def publications(row, layout, cart, stale, index):
    need(row["sameText"] is True and row["paired"] is True)
    fields(row["hashes"], VARIANTS)
    fields(row["bytes"], VARIANTS)
    previous = 0
    for v in VARIANTS:
        key = digest(row["hashes"][v])
        size = row["bytes"][v]
        need(type(size) is int and previous < size <= 800 * 1024)
        previous = size
        remember(
            index,
            ("html", key),
            (size, v, layout, cart["shipping"], stale and v == "C"),
        )


def quote(source, cart, *, stale=False):
    if source in ("unknown", "conflict"):
        return {"source": source, "unit": None, "shipping": None}
    shipping = 4000 if stale else cart["shipping"]
    return {"source": source, "unit": cart["unit"], "shipping": shipping}


def extracted(mode, meta, seen, cart, index, *, extractor="readability"):
    # Only hashes and counters survive collection. A sentence may be present
    # inside other text without satisfying the standalone-line parser.
    fields(meta, ("sha256", "bytes", "extractor", "gets", "truncated", "quotes", "ld"))
    key = digest(meta["sha256"])
    exact(meta["gets"], 1)
    need(meta["extractor"] == extractor)
    need(type(meta["ld"]) is bool and type(meta["truncated"]) is bool)
    size, count = meta["bytes"], meta["quotes"]
    need(type(count) is int and count >= 0)
    sentence = (
        f"LEAD-B 국내 비회원 단품 가격 {cart['unit']:,}원 배송비 {cart['shipping']:,}원"
    )
    minimum = count * len(sentence.encode()) + int(meta["ld"]) * len("shippingRate")
    need(type(size) is int and size >= minimum)
    need((size == 0) == (key == sha256(b"").hexdigest()))
    fields(seen, ("source", "unit", "shipping"))
    source = seen["source"]
    need(source in ("unknown", "conflict", "line"))
    need(source != "line" or count >= 1)
    need(size > 0 or source == "unknown")
    remember(index, ("output", key), (size, meta["ld"]))
    remember(index, ("count", key, cart["unit"], cart["shipping"]), count)
    remember(index, (mode, key), seen)
    return quote(source, cart)


def acquisition(row, layout, cart, stale, revoked, index):
    active = () if revoked else METHODS
    fields(row["seen"], active)
    fields(row["extract"], (m for m in active if m[:-1] in MODES))
    expected = {}
    for m in active:
        reader, variant = m[:-1], m[-1]
        if reader in MODES:
            expected[m] = extracted(
                reader, row["extract"][m], row["seen"][m], cart, index
            )
        elif reader == "css" and layout != "normal":
            expected[m] = quote(
                "ld" if variant == "C" else "unknown", cart, stale=stale
            )
        elif stale and variant == "C":
            expected[m] = quote("conflict", cart)
        else:
            expected[m] = quote(reader, cart)
    exact(row["seen"], expected)
    return expected


def trial(
    case, number, sequence, first, index, *, cases=CASES, read=None, preflight=None
):
    extra = ("preflight",) if preflight else ()
    fields(case, ("name", "restart", "staleRejected", "phases", *extra))
    name = tuple(cases)[number]
    need(case["name"] == name and isinstance(case["phases"], list))
    need(case["restart"] is True and case["staleRejected"] is True)
    choice = preflight(case["preflight"], index) if preflight else None
    state = {m: {"spent": 0, "done": False, "revoked": False} for m in sequence}
    scores = {m: Counter(watches=1, with_registration=1) for m in sequence}
    timings, extraction = [], []
    first_offer = None
    for step, (code, row) in enumerate(zip(cases[name], case["phases"], strict=True)):
        fields(
            row,
            (
                *live.CLOCKS,
                "order",
                "revoked",
                "probe",
                "first",
                "hashes",
                "bytes",
                "sameText",
                "paired",
                "requested",
                "carts",
                "messages",
                "accepted",
                "rows",
                "seen",
                "state",
                "extract",
            ),
        )
        shift = (3 * number + step) % len(sequence)
        exact(row["order"], sequence[shift:] + sequence[:shift])
        cart = live.offer(code)
        exact(row["probe"], cart)
        exact(row["first"], first)
        revoked = name == "revoke" and step == 2
        need(row["revoked"] is revoked)
        if read is None:
            layout = name.split("-")[0] if name in PRIMARY else "renamed"
            stale = name == "stale" and step == 2
            publications(row, layout, cart, stale, index)
            seen = acquisition(row, layout, cart, stale, revoked, index)
            samples = row["extract"]
        else:
            seen, samples = read(row, name, step, cart, index, choice)
        timings.append(
            live.clocks(row, seen, step == 0, name == "expiry" and step == 2)
        )
        timings[-1]["cart_at_us"] = row["cartAt"]
        extraction.append((samples, seen))
        # Every watch gets its own enrollment cart. On later observations a
        # missing or ambiguous price spends the same single check as a low one.
        checks = {
            m: cart
            for m, value in seen.items()
            if step == 0
            or (
                not state[m]["spent"]
                and (
                    value["unit"] is None or value["unit"] + value["shipping"] <= LIMIT
                )
            )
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
                saved["revoked"] = revoked
                saved["done"] |= m in rows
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
    return first, scores, timings, extraction


def replay(run, data, *, plan, cases, methods, read, preflight=None, extra=()):
    """Replay all watches. Each study separately reconciles its reader traffic."""
    fields(
        data,
        (
            *extra,
            "run",
            "plan_sha256",
            "browser",
            "openclaw",
            "end",
            "limit",
            "orders",
            "cartCount",
            "cases",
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
    first, index, trials, timing, extraction = 1, {}, {}, {}, {}
    for i, case in enumerate(data["cases"]):
        name = tuple(cases)[i]
        try:
            first, trials[name], timing[name], extraction[name] = trial(
                case,
                i,
                sequence,
                first,
                index,
                cases=cases,
                read=read,
                preflight=preflight,
            )
        except ValueError as error:
            raise ValueError(f"Invalid {run} ledger in {name}") from error
    exact(data["cartCount"], first - 1)
    return trials, timing, extraction


def audit(
    run, data, *, plan=PLAN, cases=CASES, methods=METHODS, read=None, preflight=None
):
    trials, timing, extraction = replay(
        run,
        data,
        plan=plan,
        cases=cases,
        methods=methods,
        read=read,
        preflight=preflight,
    )
    gets = sum(len(meta) for phases in extraction.values() for meta, _ in phases)
    if preflight:
        gets += sum(len(case["preflight"]) for case in data["cases"])
    exact(data["openclaw"], {"version": VERSION, "gets": gets})
    return trials, timing, extraction


def agreement(observations, mode):
    counts = Counter()
    for meta, seen in observations:
        ids = [mode + v for v in VARIANTS]
        records = [meta[m] for m in ids]
        a, b, c = [record["sha256"] for record in records]
        counts.update(
            triplets=1,
            same_abc=int(a == b == c),
            same_ab=int(a == b),
            same_ac=int(a == c),
            same_bc=int(b == c),
            same_seen=int(seen[ids[0]] == seen[ids[1]] == seen[ids[2]]),
            lines=sum(seen[m]["source"] == "line" for m in ids),
            truncated=sum(record["truncated"] for record in records),
            quotes_present=sum(record["quotes"] > 0 for record in records),
            ld=sum(record["ld"] for record in records),
        )
    return counts


def aggregate(audits, *, details=False):
    def total(names):
        return {
            m: live.sum_counts(t[n][m] for t, _, _ in audits for n in names)
            for m in METHODS
        }

    paired = {}
    for reader in READERS:
        for new, old in ("CA", "BA", "CB"):
            left, right = reader + new, reader + old
            counts = Counter(both=0, gained=0, lost=0, neither=0)
            for trials, _, _ in audits:
                for name in PRIMARY:
                    a, b = trials[name][left], trials[name][right]
                    counts[live.outcome(a["hits"], b["hits"])] += 1
            paired[f"{left}_vs_{right}"] = counts
    extraction = {}
    for layout in LAYOUTS:
        observations = [
            record
            for _, _, samples in audits
            for name in PRIMARY
            if name.startswith(layout + "-")
            for record in samples[name][1:]
        ]
        extraction[layout] = {mode: agreement(observations, mode) for mode in MODES}

    def maxima(rows):
        return {k: max(row[k] for row in rows) for k in rows[0]}

    timings = [row for _, t, _ in audits for name in CASES for row in t[name]]
    primary = [row for _, t, _ in audits for name in PRIMARY for row in t[name][1:]]
    probes = len(timings)
    overall = total(CASES)
    all_checks = sum(c["with_registration"] for c in overall.values())
    reads = {m: c["reads"] + c["watches"] for m, c in overall.items()}
    result = {
        "totals": total(PRIMARY),
        "paired": paired,
        "extraction": extraction,
        "max_us": maxima(timings),
        "max_primary_us": maxima(primary),
        "accounting": {
            "probes": probes,
            "agent_carts": all_checks,
            "all_carts": probes + all_checks,
            "orders": 0,
            "restarts": len(CASES) * len(audits),
            "page_reads": sum(reads.values()),
            "openclaw_gets": sum(n for m, n in reads.items() if m[:-1] in MODES),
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
    print(
        "Publication, reader, cart and screen evidence verified",
        doc["pooled"]["accounting"],
    )


if __name__ == "__main__":
    main()
