"""Review workload on pinned Hong Kong English archives, all identifiers transient."""

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from . import catch_renew_dailywatch_prices as src

PLAN = src.ROOT / "research/catch-renew-offercheck-queue-plan.ko.md"
PINSHA = "136885170ea662f596d99f88cc605b3f587e46b4d8df8eb888322858b28682bf"
OUT = src.FILE.with_name("catch-renew-offercheck-queue.json")
PIN = "750e2ae0aa01480ff9d36c3272bbbc44d2dff7146974ab16ced26c627b2f364e"
CUES = {
    "Buy 2 item(s) for $": "pair",
    "Buy 2 at $": "at",
    "Buy 2 to save $": "save",
    "2 for $": "lower",
    "2 For $": "upper",
}
EXPR = re.compile(
    "(" + "|".join(map(re.escape, CUES)) + r")((?:0|[1-9][0-9]{0,6})[.][0-9]{2})"
)
PANELS = {
    "train": ("202409",),
    "shift": ("202410", "202411"),
    "2025": ("202509", "202510", "202511"),
    "2026": ("202609", "202610", "202611"),
}
need = src.need


def parse(unit, text):
    m = EXPR.fullmatch(text)
    if not m:
        return None
    code = CUES[m[1]]
    amount = int(m[2].replace(".", ""))
    total = 2 * unit - amount if code == "save" else amount
    if not amount or total <= 0 or total > 2 * unit:
        return code, None, "invalid"
    if total <= unit:
        return code, total, "low"
    if total == 2 * unit:
        return code, total, "equal"
    return code, total, "ordinary"


def events(folder, months):
    for ym in months:
        for d, rows in src.csv_days(folder, ym):
            seen = set()
            for row in rows:
                need(len(row) == 9)
                top, b, c, sku, brand, name, shop, amount, text = row
                need(shop and sku and (shop, sku) not in seen)
                seen.add((shop, sku))
                yield (
                    d.toordinal(),
                    (shop, sku, top, b, c, brand, name),
                    src.price(amount),
                    text,
                )


def learn(hist):
    return {
        key for key, n in hist.items() if n >= 100 and key[1] in ("pair", "at", "save")
    }


def panel(rows, known):
    metrics = Counter(
        dict.fromkeys(
            [
                "rows",
                "blank",
                "missingPrice",
                "offers",
                "compound",
                "unresolved",
                "invalid",
                "low",
                "equal",
                "ordinary",
                "missed",
                "missedShortForm",
                "missedStandard",
                "changedFormSamePrices",
                "afterFirstDay",
                "switched",
                "switchesByAmountOnly",
            ],
            0,
        )
    )
    product = set()
    review = set()
    grouped = set()
    flagged = set()
    amounts = defaultdict(set)
    bands = defaultdict(set)
    counts = Counter()
    previous = {}
    per_item = defaultdict(Counter)
    trace = defaultdict(set)
    first_seen = {}
    syntax = Counter()
    for day, item, unit, text in rows:
        metrics["rows"] += 1
        if not text:
            metrics["blank"] += 1
            continue
        if not unit:
            metrics["missingPrice"] += 1
            continue
        shop = item[0]
        metrics["offers"] += 1
        product.add((item, unit, text))
        literal = (shop, text)
        review.add(literal)
        parsed = parse(unit, text)
        if not parsed:
            metrics["unresolved"] += 1
            metrics["compound"] += "/" in text and EXPR.search(text) is not None
            grouped.add((shop, "other", text))
            flagged.add((shop, "other", text))
            continue
        form, total, band = parsed
        syntax[shop, form] += 1
        counts[form] += 1
        metrics[band] += 1
        bands[literal].add(band)
        grouped.add((shop, "rule", form))
        flagged.add(
            (shop, "rule", form) if band == "ordinary" else (shop, "check", text, unit)
        )
        if total is None:
            continue
        amounts[literal].add(total)
        lost = (shop, form) not in known
        metrics["missed"] += lost
        metrics["missedShortForm"] += lost and form in ("lower", "upper")
        metrics["missedStandard"] += lost and band == "ordinary"
        if lost:
            first = first_seen.setdefault((shop, form), day)
            metrics["afterFirstDay"] += first < day and band == "ordinary"
        per_item[item]["valid"] += 1
        per_item[item]["lost"] += lost
        trace[item].add(form)
        if item in previous:
            last, old, word, old_unit, old_total = previous[item]
            if last == day - 1:
                metrics["switched"] += old != form
                metrics["changedFormSamePrices"] += (
                    old != form and old_unit == unit and old_total == total
                )
                metrics["switchesByAmountOnly"] += old == form and word != text
        previous[item] = day, form, text, unit, total
    stable = [c for c in per_item.values() if c["valid"] >= 10]
    risk = [c for c in stable if 2 * c["lost"] >= c["valid"]]
    return {
        "metrics": dict(metrics),
        "forms": dict(counts),
        "queue": {
            "byItem": len(product),
            "verbatim": len(review),
            "syntax": len(grouped),
            "flagged": len(flagged),
            "newForms": len(first_seen),
        },
        "ambiguity": {
            "exactTexts": len(bands),
            "mixedBands": sum(len(x) > 1 for x in bands.values()),
            "mixedTotals": sum(len(x) > 1 for x in amounts.values()),
        },
        "items": {
            "ever": len(per_item),
            "multiForm": sum(len(f) > 1 for f in trace.values()),
            "tenDays": len(stable),
            "halfMissed": len(risk),
            "allMissed": sum(c["lost"] == c["valid"] for c in risk),
            "riskMissedDays": sum(c["lost"] for c in risk),
        },
    }, syntax


def signature():
    need(src.digest(PLAN.read_bytes()) == PINSHA)
    script = Path(__file__).read_bytes()
    key = f'PIN = "{PIN}"'.encode()
    need(script.count(key) == 1)
    return {
        "plan": PINSHA,
        "source": src.digest(script.replace(key, b'PIN = ""')),
        "loader": src.digest(Path(src.__file__).read_bytes()),
        "archives": src.PINS,
    }


def build(folder):
    _, syntax = panel(events(folder, PANELS["train"]), set())
    known = learn(syntax)
    parts = {}
    for k, months in PANELS.items():
        parts[k] = panel(events(folder, months), known)[0]
    return {
        "fingerprints": signature(),
        "source": src.SOURCE,
        "url": src.SITE,
        "months": PANELS,
        "registered": dict(Counter(code for _, code in known)),
        "panels": parts,
    }


def validate(doc):
    need(doc["fingerprints"] == signature())
    for part in doc["panels"].values():
        m = part["metrics"]
        q = part["queue"]
        it = part["items"]
        n = m["ordinary"] + m["low"] + m["equal"]
        need(m["rows"] == m["offers"] + m["blank"] + m["missingPrice"])
        need(m["offers"] == n + m["unresolved"] + m["invalid"])
        need(n + m["invalid"] == sum(part["forms"].values()))
        need(
            0 <= m["missedShortForm"] <= m["missed"] <= n
            and m["missedStandard"] <= m["ordinary"]
        )
        need(q["syntax"] <= q["verbatim"] <= q["byItem"] <= m["offers"])
        need(q["syntax"] <= q["flagged"] <= q["byItem"])
        need(it["allMissed"] <= it["halfMissed"] <= it["tenDays"] <= it["ever"])
        need(it["riskMissedDays"] <= m["missed"])


def encoded(folder):
    obj = build(folder)
    validate(obj)
    return (json.dumps(obj, sort_keys=True, indent=2) + "\n").encode()


if __name__ == "__main__":
    if sys.argv[1:] == ["--emit"]:
        sys.stdout.buffer.write(encoded(src.DATA))
    else:
        raw = OUT.read_bytes()
        need(src.digest(raw) == PIN)
        validate(json.loads(raw))
        if len(sys.argv) == 3 and sys.argv[1] == "--raw":
            need(encoded(Path(sys.argv[2])) == raw)
        else:
            need(len(sys.argv) == 1)
        print("OfferCheck queue OK")
