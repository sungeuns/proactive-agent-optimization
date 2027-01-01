"""Audit a timed sale through OpenClaw, a direct HTTP control and static Hermes reads."""

import argparse
import hashlib
import itertools
import json
import re
import shutil
import subprocess
from datetime import datetime, timezone
from email.utils import formatdate, parsedate_to_datetime
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1] / "results/boundary-reader.json"
PROFILES = {
    "http": ("http", "http"),
    "default": ("normal", "normal"),
    "off": ("off", "off"),
    "short": ("short", "short"),
    "switchOff": ("normal", "off"),
    "switchShort": ("normal", "short"),
}
BITS = (False, True)
UTC_HINT = re.compile(r" · Next check (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)$")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def ms(instant):
    return int(instant.timestamp() * 1000)


def wake_at(line, wire, sent, received):
    """Recover a hint from visible text or this fixture's direct HTTP response.

    Inputs exclude seller logs, phase, expected schedule, profile and hidden metadata.
    Returns UTC milliseconds, or None when a fresh read cannot be scheduled.
    """
    due = []
    if match := UTC_HINT.search(line):
        due.append(ms(datetime.fromisoformat(match[1])))
    if wire:
        # Only the controlled fixture's exact grammar, not a general-purpose HTTP cache.
        ttl = re.fullmatch(
            r"public, max-age=(\d+), must-revalidate", wire["cache-control"]
        )
        require(ttl and wire["age"].isdecimal(), "unexpected HTTP control")
        date = ms(parsedate_to_datetime(wire["date"]))
        age = max(0, received - date, 1000 * int(wire["age"]) + received - sent)
        due.append(received + 1000 * int(ttl[1]) - age)
    return min(due) if due and min(due) > received else None


def price(sale, phase):
    return 100000 if sale and phase == 1 else 150000


def message(start, hint, sale, phase):
    line = f"SKU Q · Delivered price {price(sale, phase)} KRW · In stock"
    if hint and phase < 2:
        stamp = datetime.fromtimestamp(start / 1000 + 3 * phase, timezone.utc)
        line += stamp.strftime(" · Next check %Y-%m-%dT%H:%M:%SZ")
    return line


def check_origin(start, sample, expected):
    origin = sample["origin"]
    require(origin and origin["price"] == expected, "wrong origin price")
    at = origin["at"]
    require(sample["sent"] <= at <= sample["done"], "origin outside request")
    phase = sample["phase"]
    age = 2 if phase == 0 else 0
    date = (start + at) // 1000 - age
    ttl = start // 1000 + phase * 3 - date if phase < 2 else 30
    headers = {
        "Content-Type": "text/html; charset=utf-8",
        "Age": str(age),
        "Date": formatdate(date, usegmt=True),
        "Cache-Control": f"public, max-age={ttl}, must-revalidate",
    }
    require(headers == origin["headers"], "unexpected seller freshness")
    if sample["mode"] == "http":
        expected_wire = {
            k.lower(): headers[k] for k in ("Age", "Date", "Cache-Control")
        }
        require(sample["wire"] == expected_wire, "wire headers differ")


def audit_case(start, row, counts):
    profile, hint, sale, first = (row[k] for k in ("profile", "hint", "sale", "first"))
    fresh = None
    samples = row["samples"]
    require(len(samples) == 3 - first, "missing probe")
    for phase, sample in enumerate(samples, first):
        initial = phase == first
        mode = PROFILES[profile][int(not initial)]
        sent, done = sample["sent"], sample["done"]
        lo, hi = [(-5100, 0), (200, 3000), (3200, 6000)][phase]
        require(lo <= sent <= done < hi, "wrong sale phase")
        require(sample["phase"] == phase and sample["mode"] == mode, "wrong profile")
        require((mode == "http") == (sample["wire"] is not None), "wire visibility")
        require((mode == "http") == (sample["fetched"] is None), "timestamp visibility")
        cached = sample["cached"]
        require(cached is (sample["origin"] is None), "cache contradicts origin log")
        if cached:
            require(
                fresh and fresh["fetched"] == sample["fetched"], "unknown cache hit"
            )
        else:
            check_origin(start, sample, price(sale, phase))
            if mode != "http":
                require(sent <= sample["fetched"] <= done, "wrong fetch timestamp")
            fresh = sample
        require(
            sample["line"] == message(start, hint, sale, fresh["phase"]), "wrong text"
        )
        if initial:
            target = start + phase * 3000
            due = wake_at(sample["line"], sample["wire"], start + sent, start + done)
            counts["enrolled"] += 1
            if due is not None:
                require(0 <= target - due <= done - sent, "wrong wake time")
                counts["nextCheckKnown"] += 1
            continue
        correct = price(sale, phase) == price(sale, fresh["phase"])
        counts["forcedReads"] += 1
        counts["originReads"] += not cached
        counts["wrongPrice"] += not correct
        counts["missedSale"] += phase == 1 and not correct
        counts["expiredSale"] += phase == 2 and not correct
        counts["cachedUnchangedControl"] += cached and not sale
        counts["firstWakeFreshAndCorrect"] += (
            phase == first + 1 and due is not None and not cached and correct
        )


def check_hermes(data, start):
    pages = data["pages"]
    hermes = data["hermes"]
    expected = {
        f"{h}-{s}-{p}" for h, s, p in itertools.product(range(2), range(2), range(3))
    }
    require(
        len(hermes["rows"]) == 12 and set(pages) == expected, "incomplete HTML panel"
    )
    visible = 0
    for key, row in zip(sorted(pages), hermes["rows"], strict=True):
        hint, sale, phase = map(int, key.split("-"))
        html = pages[key]
        line = message(start, hint, sale, phase)
        require(
            hashlib.sha256(html.encode()).hexdigest() == row["source_sha256"],
            "HTML hash",
        )
        require(f"<p>{line}</p>" in html, "wrong HTML")
        plain = pages[f"0-{sale}-{phase}"]
        require(
            html.replace(line, message(start, False, sale, phase)) == plain,
            "unpaired copy",
        )
        require(line in row["text"].splitlines(), "unexpected Hermes line")
        require(row["text"].count("Next check") == (hint and phase < 2), "extra hint")
        visible += "Next check" in row["text"]
    return {"staticPages": len(pages), "withVisibleNextCheck": visible}


def audit(data):
    start = ms(datetime.fromisoformat(data["start"]))
    require(start % 1000 == 0 and data["openclaw"] == "2026.12.12", "unknown capture")
    keys = data["keys"]
    for layer in ("details", "content"):
        require({"text", "cached"} <= set(keys[layer]), "missing tool fields")
        require(
            ("fetchedAt" in keys[layer]) == (layer == "details"), "wrong time fields"
        )
        blocked = {"cache-control", "cachecontrol", "age", "date", "expires", "headers"}
        require(
            blocked.isdisjoint(k.lower() for k in keys[layer]),
            "unexpected header field",
        )
    scores = {}
    groups = itertools.product(PROFILES, BITS, BITS, (0, 1))
    for index, (row, group) in enumerate(zip(data["cases"], groups, strict=True)):
        require(row["path"] == f"/item-{index}", "non-unique URL")
        require(
            tuple(row[k] for k in ("profile", "hint", "sale", "first")) == group,
            "case order",
        )
        category = group[0] + ("+utc" if group[1] else "")
        if category not in scores:
            scores[category] = dict.fromkeys(
                (
                    "enrolled",
                    "nextCheckKnown",
                    "firstWakeFreshAndCorrect",
                    "forcedReads",
                    "originReads",
                    "wrongPrice",
                    "missedSale",
                    "expiredSale",
                    "cachedUnchangedControl",
                ),
                0,
            )
        audit_case(start, row, scores[category])
    return {"byReader": scores, "hermes": check_hermes(data, start)}


def capture():
    if __package__:
        from . import hermes_times
    else:
        import hermes_times
    script = Path(__file__).with_suffix(".cjs")
    cli = shutil.which("openclaw")
    if not cli:
        raise SystemExit("Missing pinned OpenClaw install")
    data = json.loads(subprocess.check_output(["node", str(script), cli], timeout=70))
    pages = data["pages"]
    data["hermes"] = hermes_times._capture([pages[k] for k in sorted(pages)])
    data["hermes"].update(commit=hermes_times.COMMIT, harness=hermes_times.HARNESS)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--measure",
        action="store_true",
        help="Run isolated tools, compare with saved scores",
    )
    parser.add_argument(
        "--write", action="store_true", help="Save validated live capture"
    )
    args = parser.parse_args()
    data = capture() if args.measure or args.write else json.loads(REPORT.read_text())
    scores = audit(data)
    if args.write:
        REPORT.write_text(
            json.dumps({"scores": scores, **data}, ensure_ascii=False, indent=2) + "\n"
        )
    else:
        require(scores == json.loads(REPORT.read_text())["scores"], "scores differ")
    print(json.dumps(scores, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
