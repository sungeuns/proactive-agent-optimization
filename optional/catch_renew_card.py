"""Independent, offline HTML replay and sampled-screen adjudication for the 2×2 trial."""

import json
import re
from unittest.mock import patch
from xml.etree import ElementTree

from . import catch_renew_shelf as shelf

require, exact = shelf.require, shelf.exact
MODES = ("plain", "linked", "past", "both")
PINS = {
    380: "a2059b75093761f69aef97f863ccab1e6fe25dd711861e09c404c287dc1c78d9",
    560: "4dc17707c4694a9df78558baba059de860560e669b03e77bc7dd0a360388eb11",
}
PLAN = shelf.ROOT / "research/catch-renew-card-plan.ko.md"
PLAN_PIN = "5f4b37fa66b0f0500ee3ebd716fcab8853f78d5f17f91aaaf509b4f6d08f2c37"
SHELF_PIN = "961003a30fa5fe153aa63aea108dc75f00483467cddaa46efdb7bd9b07dafba5"
HEADER = "<!doctype html><meta charset=utf-8><title>OfferWatch</title>"


def number(token):
    require(re.fullmatch("0|[1-9][0-9]{0,15}", token))
    n = int(token)
    require(n <= 2**53 - 1)
    return n


def unique(pairs):
    result = dict(pairs)
    require(len(pairs) == len(result))
    return result


def check_linked(node, row):
    sku, unit, end, stamp, regular = row
    exact(node.attrib, {"type": "application/ld+json"})
    require(node.tag == "script" and not len(node) and node.text and not node.tail)
    linked = json.loads(node.text, object_pairs_hook=unique)
    fields = [("End", end)]
    if stamp is not None:
        fields.extend([("Observed", stamp), ("Regular", regular)])
    expected = {
        "@context": "https://schema.org",
        "@type": "Product",
        "sku": sku,
        "offers": {"@type": "Offer", "price": unit, "priceCurrency": "KRW"},
        "additionalProperty": [
            {"@type": "PropertyValue", "name": k, "value": v} for k, v in fields
        ],
    }
    exact(linked, expected)


def page(raw):
    """Only the lab's eight XML-compatible article fragments. No JS or URL loading."""
    require(isinstance(raw, str) and raw.isascii() and 0 < len(raw) < 16384)
    header, *lines = raw.split("\n")
    exact(header, HEADER)
    exact(len(lines), 8)
    rows = []
    kinds = []
    for i, line in enumerate(lines):
        require(not any(x in line for x in ("<!", "<?", "&")))
        try:
            tree = ElementTree.fromstring(f"<card>{line}</card>")
        except ElementTree.ParseError as error:
            raise ValueError("Malformed card") from error
        require(not tree.text and len(tree) in (1, 2))
        card = tree[0]
        require(
            card.tag == "article"
            and not card.attrib
            and not card.text
            and not card.tail
        )
        require(len(card) in (3, 4))
        exact([tag.tag for tag in card], ["h2"] + ["p"] * (len(card) - 1))
        require(
            all(
                not len(tag) and not tag.attrib and tag.text and not tag.tail
                for tag in card
            )
        )
        sku = card[0].text
        exact(sku, f"WX-{101 + i}")
        value, currency = card[1].text.split(" ")
        label, expiry = card[2].text.split(" ")
        exact([currency, label], ["KRW", "End"])
        unit, end = number(value), number(expiry)
        require(0 < unit < 10**11 and end > 0)
        stamp = regular = None
        if len(card) == 4:
            label, at, price = card[3].text.split(" ")
            exact(label, "Regular")
            stamp, regular = number(at), number(price)
            require(
                (stamp == regular == 0) or (0 < stamp < end and unit < regular < 10**11)
            )
        row = [sku, unit, end, stamp, regular]
        if len(tree) == 2:
            check_linked(tree[1], row)
        kinds.append(MODES[2 * (stamp is not None) + (len(tree) == 2)])
        rows.append(row)
    exact(kinds, [kinds[0]] * 8)
    return kinds[0], rows


def replay(raw, mode, case, since, arrival):
    """Derive the agent's ranking from page bytes and reconcile each field with Woo reads."""
    kind, rows = page(raw)
    exact(kind, mode)
    candidates = []
    for row, current, observation in zip(
        rows, case["current"], case["observed"], strict=True
    ):
        sku, unit, end, stamp, regular = row
        exact(row[:3], [current[0], current[1], current[4]])
        exact(observation[0], sku)
        require(since < arrival < end)
        if stamp is not None:
            expected = [0, 0] if observation[2] else [case["stamp"], observation[1]]
            exact([stamp, regular], expected)
            if not (since < stamp <= arrival and unit < regular):
                continue
        if unit <= 100000:
            candidates.append((unit, sku))
    return [sku for _, sku in sorted(candidates)[:5]]


def checks(doc, mode, products):
    """Adapt only the recorded read envelope and the fixed compact title/body."""
    alias = "price" if mode in ("plain", "linked") else "short5"
    source = doc["reads"][mode]
    logs = doc["records"][mode]
    exact(len(source), 12)
    reads = []
    selections = []
    sizes = []
    for phase, case in enumerate(doc["cases"]):
        chunk = source[phase * 6 : phase * 6 + 6]
        label, arrival, index, raw = chunk[0]
        exact([label, index], ["read", phase])
        require(shelf.integer(arrival))
        selected = replay(raw, mode, case, logs[0][2]["since"], arrival)
        exact(selected, [row[3] for row in chunk[1:]])
        selections.append(selected)
        sizes.append(len(raw.encode("utf-8")))
        reads.extend([chunk[0][:3], *chunk[1:]])
    adapted = {
        "reads": {alias: reads},
        "records": {alias: logs},
        "cases": [
            {"due": c["due"], "visual": {alias: c["visual"][mode]}}
            for c in doc["cases"]
        ],
    }
    # All four profiles render the same compact five-item design, including the
    # current-only baseline. Keep the original timing, totals and pixel scorer.
    render = shelf.receipt

    def compact(_, chosen, totals):
        return render("short5", chosen, totals)

    with patch.object(shelf, "receipt", compact):
        runs = [
            shelf.audit_mode(adapted, alias, i, info) for i, info in enumerate(products)
        ]
    for run, selected, size in zip(runs, selections, sizes, strict=True):
        exact(run["quoted"], selected)
        run["html_bytes"] = size
    return shelf.by_mode(runs) | {"html_bytes": sum(sizes)}


def contrasts(scores):
    fields = (
        "hit",
        "outside",
        "miss",
        "all",
        "unconfirmed",
        "checks",
        "html_bytes",
        "registered_hit",
        "registered_outside",
    )
    return {
        f"{a}_minus_{b}": {f: scores[a][f] - scores[b][f] for f in fields}
        for a, b in (
            ("linked", "plain"),
            ("both", "past"),
            ("past", "plain"),
            ("both", "linked"),
        )
    }


def validate(doc, width=None):
    if width is None:
        width = doc["width"]
    require(width in PINS)
    exact(doc["width"], width)
    exact(doc["versions"], shelf.VERSIONS)
    exact(doc["chrome"], "Google Chrome for Testing 153.0.8010.12")
    exact([doc["before"], doc["after"], doc["sessions"]], [0, 0, 0])
    cases = doc["cases"]
    exact(len(cases), 2)
    for group in [doc["records"], doc["reads"], *(c["visual"] for c in cases)]:
        exact(sorted(group), sorted(MODES))
    times = [c["due"] for c in cases]
    exact(times[1] - times[0], 18000)
    enrolled = []
    for logs in doc["records"].values():
        exact(len(logs), 5)
        label, at, job = logs[0]
        since = job["since"]
        require(
            shelf.integer(at)
            and shelf.integer(since)
            and 0 < since <= at <= times[0] - 35000
        )
        exact([label, job], ["armed", {"times": times, "since": since}])
        enrolled.append(since)
    products = [shelf.catalog(c, i, enrolled) for i, c in enumerate(cases)]
    require(products[0]["end"] < cases[1]["stamp"])
    scores = {m: checks(doc, m, products) for m in MODES}
    calls = sum(m["checks"] for m in scores.values())
    exact(
        [doc["php"], doc["callbacks"], doc["codes"]],
        [calls, 3 * calls, [[200, 200, 201]] * calls],
    )
    runs = [r for m in scores.values() for r in m["phases"]]
    pixels = [r["pixels"] for r in runs]
    return {
        "width": width,
        "by_mode": scores,
        "contrasts": contrasts(scores),
        "same_reference_by_pair": {
            f"{left}_and_{right}": [
                all(
                    c["visual"][left][key] == c["visual"][right][key]
                    for key in ("text", "expected", "altered", "blank")
                )
                for c in cases
            ]
            for left, right in (("plain", "linked"), ("past", "both"))
        },
        "catalog_opportunities": sum(len(p["eligible"]) for p in products),
        "catalog_controls": sum(8 - len(p["eligible"]) for p in products),
        "sale_flag_after_expiry": sum(len(p["still_flagged"]) for p in products),
        "restored_after_expiry": sum(len(p["restored"]) for p in products),
        "public_reads": len(runs),
        "quote_http": calls,
        "php": doc["php"],
        "callbacks": doc["callbacks"],
        "sessions": doc["sessions"],
        "orders": doc["after"],
        "quotes_expiring_before_sale": sum(
            r["quotes_expiring_before_sale"] for r in runs
        ),
        "different_from_install_by_round": [
            sum(r["new_worker"] for r in runs if r["phase"] == i) for i in range(2)
        ],
        "all_frames": sum(v["frames"] for v in pixels),
        "matched_frames": sum(v["matches"] for v in pixels),
        "unknown_frames": sum(v["unknown"] for v in pixels),
        "confirmed_windows": sum(not v["reasons"] for v in pixels),
        "max_gap_ms": max(v["max_gap_ms"] for v in pixels),
        "timing_ms": {
            k: shelf.bounds([r[k + "_ms"] for r in runs])
            for k in (
                "wake",
                "read",
                "last_reply",
                "accepted",
                "removed",
                "end",
                "earliest_quote_end",
            )
        }
        | {
            k: shelf.bounds([p[k + "_ms"] for p in pixels])
            for k in ("first", "last", "duration", "blank", "margin")
        },
    }


def verify():
    shelf.pinned(PLAN, PLAN_PIN)
    shelf.pinned(
        shelf.ROOT / "research/catch-renew-shelf-plan.ko.md", shelf.PLANS["plan"]
    )
    shelf.pinned(shelf.ROOT / "optional/catch_renew_shelf.py", SHELF_PIN)
    return {
        str(width): validate(
            json.loads(
                shelf.pinned(shelf.DATA / f"catch-renew-card-{width}.json", pin)
            ),
            width,
        )
        for width, pin in PINS.items()
    }


if __name__ == "__main__":
    for result in verify().values():
        compact = {
            mode: {k: v for k, v in row.items() if k != "phases"}
            for mode, row in result["by_mode"].items()
        }
        print(json.dumps(result | {"by_mode": compact}))
