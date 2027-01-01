"""Generate the standalone paired guest-cart timing and resource exercise."""

import argparse
import base64
import hashlib
import json

from optional import beacon_check, beacon_review_check
from optional import swift_check as audit
from tools import swift_kit as kit

ROOT = kit.ROOT
RESULT = ROOT / "results/swift.json"
BEACON = ROOT / "results/beacon.json"
REVIEW = ROOT / "results/beacon-follow.json"
PAGE = ROOT / "docs/swift.ko.html"
MODES = ("html", "api", "htmlbatch", "batch")
CHECKS = ("push", "html", "product", "text", "both")
REVIEWS = ("push", "both", "direct", "select", "combined")
COSTS = ("http", "carts", "bytes", "sql", "cpu_us", "callbacks")


def require(condition):
    if not condition:
        raise ValueError("Recheck the paired Swift measurements and archive")


def validate(data, archive):
    """Confirm the four arms share a denominator and reconcile all displayed costs."""
    require(data["kit"] == hashlib.sha256(archive).hexdigest())
    cases = data["cases"]
    require(cases and set(data["totals"]) == set(MODES))
    require(sum(row["eligible"] for row in cases.values()) == data["eligible"])
    for row in cases.values():
        require(set(row["methods"]) == set(MODES))
        if row["eligible"]:
            require(type(row["release_ms"]) is int and type(row["deadline_ms"]) is int)
        for m in row["methods"].values():
            require(type(m["hit"]) is bool and (row["eligible"] or not m["hit"]))
            require(all(type(m[k]) is int and m[k] >= 0 for k in COSTS))
            require(m["hit"] == (m["first_ms"] is not None))
            if m["hit"]:
                require(
                    m["checked_ms"] <= row["deadline_ms"] and m["visible_ms"] >= 3000
                )
    for mode in MODES:
        for k in ("hit", *COSTS):
            require(
                sum(row["methods"][mode][k] for row in cases.values())
                == data["totals"][mode][k]
            )


def validate_beacon(data, *, original=None):
    """Keep post-cart trials independent from the initial timing comparison."""
    cases = data["cases"]
    require(cases and {r["valid"] for r in cases.values()} == {True, False})
    require(sum(r["valid"] for r in cases.values()) == data["eligible"])
    modes = CHECKS if original is None else REVIEWS
    require(set(data["totals"]) == set(modes))
    if original is not None:
        require(cases.keys() == original["cases"].keys())
    for name, row in cases.items():
        if original is not None:
            require(
                all(
                    row[k] == original["cases"][name][k]
                    for k in ("phase", "change", "push", "outage", "valid")
                )
            )
        require(row["phase"] in ("before", "during"))
        require(
            row["change"]
            in ("none", "price", "reset", "shipping", "same", "back", "stop", "stock")
        )
        require(all(type(row[k]) is bool for k in ("push", "outage", "valid")))
        require(set(row["methods"]) == set(modes))
        for mode, m in row["methods"].items():
            require(all(type(m[k]) is bool for k in ("shown", "hit", "stale_seen")))
            require(
                all(
                    type(m[k]) is int and m[k] >= 0
                    for k in ("valid_ms", "stale_ms", "gap_ms", "http", "bytes")
                )
            )
            require(m["hit"] == (row["valid"] and m["valid_ms"] >= 3000))
            require(m["shown"] or not (m["valid_ms"] or m["stale_ms"]))
            require(not m["stale_ms"] or m["stale_seen"])
            require(not m["stale_seen"] or (m["shown"] and not row["valid"]))
            if m["unknown_ms"]:
                require(len(m["unknown_ms"]) == 1 and m["shown"] and not row["valid"])
                t = m["unknown_ms"][0]
                require(type(t) is int)
                if t >= row["changed_ms"]:
                    require(m["stale_seen"] and m["stale_ms"] > 0)
            if original is not None:
                require(
                    type(m.get("probes")) is int
                    and 0 <= m["probes"] <= min(8, m["http"])
                )
                if mode in ("push", "both"):
                    require(m["probes"] == 0)
                if mode == "direct":
                    require(m["probes"] == m["http"])
    metrics = ("hit", "stale_seen", "stale_ms", "http", "bytes")
    if original is not None:
        metrics += ("probes",)
    for mode in modes:
        for key in metrics:
            require(
                sum(r["methods"][mode][key] for r in cases.values())
                == data["totals"][mode][key]
            )


def render():
    data = json.loads(RESULT.read_bytes())
    require(data == audit.report())
    archive = kit.package()
    validate(data, archive)
    followup = json.loads(BEACON.read_bytes())
    require(followup == beacon_check.report())
    validate_beacon(followup)
    review = json.loads(REVIEW.read_bytes())
    require(review == beacon_review_check.report())
    validate_beacon(review, original=followup)
    page = (ROOT / "tools/swift.html").read_text()
    parts = {
        "@SWIFT_CSS@": (ROOT / "tools/swift.css").read_text(),
        "@SWIFT_JS@": (ROOT / "tools/swift_ui.js").read_text(),
        "@SWIFT_DATA@": json.dumps(
            data, separators=(",", ":"), allow_nan=False
        ).replace("<", "\\u003c"),
        "@SWIFT_BEACON@": json.dumps(
            followup, separators=(",", ":"), allow_nan=False
        ).replace("<", "\\u003c"),
        "@SWIFT_REVIEW@": json.dumps(
            review, separators=(",", ":"), allow_nan=False
        ).replace("<", "\\u003c"),
        "@SWIFT_ZIP@": base64.b64encode(archive).decode(),
    }
    for key, text in parts.items():
        require(
            page.count(key) == 1
            and "</script" not in text.lower()
            and "</style" not in text.lower()
        )
        page = page.replace(key, text)
    return page


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    result = render()
    if cli.parse_args().check:
        if not PAGE.is_file() or PAGE.read_text() != result:
            cli.exit(1, "Rebuild with python3 -B -m tools.swift_page\n")
    else:
        require(PAGE.resolve() == PAGE)
        PAGE.write_text(result)
    print(PAGE)
