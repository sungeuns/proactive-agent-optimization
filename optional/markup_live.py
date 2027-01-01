"""Independently replay WooCommerce decisions, cart costs and receipt/display clocks."""

import argparse
import json
import re
from collections import Counter
from hashlib import sha256
from pathlib import Path

from tools.sale_times import invalid_number, unique

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/markup-live-plan.ko.md"
OUT = ROOT / "results/markup-live.json"
PACKING_PLAN = PLAN.with_name("markup-live-packing-plan.ko.md")
PACKING_OUT = OUT.with_name("markup-live-packing.json")
RUNS = ("first", "repeat")
SKU = "LEAD-B"
END = 3_000_000
LIMIT = 100_000
METHODS = (
    "plain",
    "native",
    "rate",
    "text",
    "retry",
    "unit",
    "shipping",
    "terms",
    "lag",
)
DISCLOSED = ("rate", "text")
PAIRS = (
    ("native", "plain"),
    ("rate", "native"),
    ("text", "plain"),
    ("rate", "text"),
    ("retry", "plain"),
    ("unit", "retry"),
    ("shipping", "unit"),
    ("terms", "shipping"),
    ("terms", "retry"),
    ("lag", "terms"),
)
PRICES = {
    "H": (97500, 4000, 0),
    "L": (97500, 2500, 0),
    "F": (97500, 2500, 2200),
    "P": (96000, 4000, 0),
}
PRIMARY = {
    "late": "HHL",
    "early": "HLL",
    "brief": "HLH",
    "unit": "HHP",
    "fee": "FFL",
    "mixed": "HFL",
}
CONTROLS = {"never": "HHH", "revoke": "HHL", "expiry": "HHL"}
CASES = PRIMARY | CONTROLS
CLOCKS = ("cartAt", "cartDone", "sent", "received", "ack")


def measured(run, *, packing=False):
    report_file = PACKING_OUT if packing else OUT
    return report_file.parent / "measured" / f"{report_file.stem}-{run}.json"


def need(ok):
    if not ok:
        raise ValueError("Inconsistent live WooCommerce observation")


def exact(actual, expected):
    # A Python dictionary comparison alone equates booleans, floats and integers.
    need(
        json.dumps(actual, sort_keys=True, allow_nan=False)
        == json.dumps(expected, sort_keys=True, allow_nan=False)
    )


def fields(row, names):
    need(isinstance(row, dict) and set(row) == set(names))


def parse(raw):
    return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid_number)


def offer(code):
    unit, shipping, fee = PRICES[code]
    return {
        "sku": SKU,
        "unit": unit,
        "shipping": shipping,
        "fee": fee,
        "total": unit + shipping + fee,
    }


def publication(row, cart, labels, prior):
    """Reconstruct the version partition and allowed page sharing within a phase."""
    for key, pattern, value in (
        ("version", r"v[0-9a-f]{16}", cart["shipping"]),
        ("allVersion", r"a[0-9a-f]{16}", (cart["shipping"], cart["fee"])),
    ):
        label = row[key]
        need(isinstance(label, str) and re.fullmatch(pattern, label))
        if value not in labels:
            need(label not in labels.values())
            labels[value] = label
        need(labels[value] == label)
    marks = {
        "shipping": row["version"],
        "terms": row["allVersion"],
        "lag": prior or row["allVersion"],
    }
    hashes = row["hashes"]
    fields(hashes, METHODS)
    groups = {}
    for m, h in hashes.items():
        need(isinstance(h, str) and re.fullmatch("[0-9a-f]{64}", h))
        key = "plain" if m in ("retry", "unit") else marks.get(m, m)
        need(groups.setdefault(key, h) == h)
    need(len(set(groups.values())) == len(groups))
    return marks


def clocks(row, active, opening, held):
    fields(row["requested"], active)
    t = [row[k] for k in CLOCKS]
    need(all(type(v) is int and v >= 0 for v in t) and t == sorted(t))
    starts = row["requested"].values()
    need(all(type(v) is int and 0 <= v <= t[0] for v in starts))
    need(row["accepted"] is (opening or row["received"] < END))
    if held:
        need(row["received"] >= END)
    return {
        "page_skew_us": max(starts) - min(starts) if starts else 0,
        "cart_batch_us": row["cartDone"] - row["cartAt"],
        "ack_us": row["ack"],
        "inbox_us": row["received"] - row["sent"],
    }


def select(method, seen, state):
    if state["spent"] >= (1 if method in METHODS[:4] else 2):
        return False
    unit = seen["unit"]
    label = seen["label"]
    if method in ("shipping", "terms", "lag", "unit") and state["failed"] == [
        unit,
        label,
    ]:
        return False
    if label is not None and label == state["initial"]:
        return unit + state["gap"] <= LIMIT
    return unit + (seen["shipping"] or 0) + seen.get("packing", 0) <= LIMIT


def deliveries(row, eligible, opening):
    """An eligible candidate may time out before submission or before insertion."""
    messages = {m: {"sku": SKU, "total": cart["total"]} for m, cart in eligible.items()}
    if opening or (not row["messages"] and row["sent"] >= END):
        messages = {}
    exact(row["messages"], messages)
    rows = {
        m: {"text": f"{SKU} {message['total']}", "visible": True}
        for m, message in messages.items()
    }
    if not row["accepted"]:
        rows = {}
    elif row["ack"] >= END:
        # The browser checks the deadline again just before each insertion.
        # If the window closes mid-batch, only a prefix may have been drawn.
        need(isinstance(row["rows"], dict))
        sequence = [key for key in row["order"] if key in rows]
        rows = {k: rows[k] for k in sequence[: len(row["rows"])]}
    exact(row["rows"], rows)
    return messages, rows


def trial(case, index, order, labels, first, *, packing=False):
    fields(case, ("name", "restart", "staleRejected", "phases"))
    name = tuple(CASES)[index]
    need(
        case["name"] == name
        and case["restart"] is True
        and case["staleRejected"] is True
    )
    need(isinstance(case["phases"], list))
    scores = {
        m: Counter(
            watches=1,
            eligible=0,
            hits=0,
            first_hit=0,
            timely_receipts=0,
            checks=0,
            with_registration=1,
            attempts=0,
            late_receipts=0,
            late_screens=0,
            insertions=0,
            suppressed=0,
            withheld=0,
            reads=0,
        )
        for m in METHODS
    }
    previous = None
    state = {}
    first_offer = None
    timing = []
    for step, (code, row) in enumerate(zip(CASES[name], case["phases"], strict=True)):
        fields(
            row,
            (
                *CLOCKS,
                "order",
                "revoked",
                "version",
                "allVersion",
                "probe",
                "first",
                "hashes",
                "requested",
                "carts",
                "messages",
                "accepted",
                "rows",
                "seen",
                "state",
            ),
        )
        offset = (3 * index + step) % len(order)
        exact(row["order"], order[offset:] + order[:offset])
        cart = offer(code)
        exact(row["probe"], cart)
        exact(row["first"], first)
        labels_now = publication(row, cart, labels, previous)
        previous = row["allVersion"]
        revoked = name == "revoke" and step == 2
        need(row["revoked"] is revoked)
        if step == 0:
            need(cart["total"] > LIMIT)
            state = {
                m: {
                    "gap": cart["total"] - cart["unit"],
                    "initial": labels_now.get(m),
                    "spent": 0,
                    "failed": None,
                    "done": False,
                    "revoked": False,
                }
                for m in METHODS
            }
        if revoked:
            for saved in state.values():
                saved["revoked"] = True
        if not revoked and first_offer is None and cart["total"] <= LIMIT:
            first_offer = step
        seen = {
            m: {
                "unit": cart["unit"],
                "shipping": cart["shipping"] if m in DISCLOSED else None,
                "label": labels_now.get(m),
            }
            for m, s in state.items()
            if not (s["revoked"] or s["done"])
        }
        if packing:
            for m in DISCLOSED:
                if m in seen:
                    seen[m]["packing"] = cart["fee"]
        exact(row["seen"], seen)
        timing.append(clocks(row, seen, step == 0, name == "expiry" and step == 2))
        checks = {
            m: cart for m, v in seen.items() if step == 0 or select(m, v, state[m])
        }
        exact(row["carts"], checks)
        first += 1 + len(checks)
        candidates = checks if cart["total"] <= LIMIT else {}
        messages, rows = deliveries(row, candidates, step == 0)
        if step:
            for m, saved in state.items():
                score = scores[m]
                if m in checks:
                    saved["spent"] += 1
                    if m not in candidates:
                        saved["failed"] = [cart["unit"], seen[m]["label"]]
                if m in rows:
                    saved["done"] = True
                hit = m in rows and row["ack"] < END
                score["eligible"] = int(first_offer is not None)
                score.update(
                    reads=int(m in seen),
                    checks=int(m in checks),
                    with_registration=int(m in checks),
                    attempts=int(m in messages),
                    withheld=int(m in candidates and m not in messages),
                    late_receipts=int(m in messages and not row["accepted"]),
                    timely_receipts=int(m in messages and row["accepted"]),
                    insertions=int(m in rows),
                    suppressed=int(m in messages and row["accepted"] and m not in rows),
                    late_screens=int(m in rows and not hit),
                    hits=int(hit),
                    first_hit=int(hit and step == first_offer),
                )
        exact(row["state"], state)
    return first, scores, timing


def audit(run, data, *, packing=False):
    plan = PACKING_PLAN if packing else PLAN
    extra = ("packing",) if packing else ()
    fields(
        data,
        (
            *extra,
            "run",
            "plan_sha256",
            "browser",
            "end",
            "limit",
            "orders",
            "cartCount",
            "cases",
        ),
    )
    if packing:
        need(data["packing"] is True)
    need(run in RUNS and data["run"] == run)
    need(data["plan_sha256"] == sha256(plan.read_bytes()).hexdigest())
    need(
        isinstance(data["browser"], str)
        and re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", data["browser"])
    )
    exact([data["end"], data["limit"], data["orders"]], [END, LIMIT, 0])
    need(isinstance(data["cases"], list) and len(data["cases"]) == len(CASES))
    order = METHODS if run == "first" else METHODS[::-1]
    first = 1
    labels = {}
    trials = {}
    durations = []
    for i, case in enumerate(data["cases"]):
        first, scores, timing = trial(case, i, order, labels, first, packing=packing)
        trials[case["name"]] = scores
        durations.extend(timing)
    exact(data["cartCount"], first - 1)
    return trials, durations


def outcome(new, old):
    if new:
        return "both" if old else "gained"
    return "lost" if old else "neither"


def aggregate(audits, *, details=False):
    def total(cases):
        return {
            m: dict(sum_counts(t[c][m] for t, _ in audits for c in cases))
            for m in METHODS
        }

    paired = {}
    for left, right in PAIRS:
        counts = Counter(gained=0, lost=0, both=0, neither=0)
        for trials, _ in audits:
            for c in PRIMARY:
                a, b = trials[c][left]["hits"], trials[c][right]["hits"]
                counts[outcome(a, b)] += 1
        paired[f"{left}_vs_{right}"] = counts
    timings = [stamp for _, rows in audits for stamp in rows]
    probes = len(timings)
    all_checks = sum(row["with_registration"] for row in total(CASES).values())
    result = {
        "totals": total(PRIMARY),
        "paired": paired,
        "max_us": {k: max(t[k] for t in timings) for k in timings[0]},
        "accounting": {
            "probes": probes,
            "agent_carts": all_checks,
            "all_carts": probes + all_checks,
            "orders": 0,
            "restarts": len(audits) * len(CASES),
        },
    }
    if details:
        result["cases"] = {
            name: {
                arm: {
                    field: r[field]
                    for field in ("checks", "hits", "first_hit", "timely_receipts")
                }
                for arm, r in total([name]).items()
            }
            for name in PRIMARY
        }
        result["controls"] = {k: total([k]) for k in CONTROLS}
    return result


def sum_counts(items):
    result = Counter()
    for item in items:
        result.update(item)
    return result


def capture(packing):
    plan = PACKING_PLAN if packing else PLAN
    raw = {run: measured(run, packing=packing).read_bytes() for run in RUNS}
    audits = {
        run: audit(run, parse(payload), packing=packing) for run, payload in raw.items()
    }
    need(audits["first"][1] != audits["repeat"][1])
    doc = {
        "plan_sha256": sha256(plan.read_bytes()).hexdigest(),
        "measured_sha256": {
            run: sha256(payload).hexdigest() for run, payload in raw.items()
        },
        "deadline_us": END,
        "limit_krw": LIMIT,
        "runs": {run: aggregate([result]) for run, result in audits.items()},
        "pooled": aggregate(list(audits.values()), details=True),
    }
    return doc, audits


def comparison(baseline, packing):
    """Match runs by order and case. Separate before/after runs have independent clocks."""
    result = {}
    for run in RUNS:
        need(baseline[run][1] != packing[run][1])
    for method in DISCLOSED:
        counts = Counter(gained=0, lost=0, both=0, neither=0)
        for run in RUNS:
            for name in PRIMARY:
                before = baseline[run][0][name][method]
                after = packing[run][0][name][method]
                counts[outcome(after["hits"], before["hits"])] += 1
                for key in ("checks", "hits", "first_hit", "timely_receipts"):
                    counts["before_" + key] += before[key]
                    counts["after_" + key] += after[key]
        result[method] = dict(counts)
    return result


def report(*, packing=False):
    doc, audits = capture(packing)
    if packing:
        original, baseline = capture(False)
        source = OUT.read_bytes()
        exact(parse(source), original)
        doc.update(
            packing=True,
            baseline_sha256=sha256(source).hexdigest(),
            comparison=comparison(baseline, audits),
        )
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--packing",
        action="store_true",
        help="Check the follow-up with explicit packing fees against the original runs.",
    )
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    doc = report(packing=args.packing)
    target = PACKING_OUT if args.packing else OUT
    if args.write:
        target.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    exact(parse(target.read_bytes()), doc)
    print(
        "Live cart checks, clean restarts and screen evidence verified",
        doc["pooled"]["accounting"],
    )


if __name__ == "__main__":
    main()
