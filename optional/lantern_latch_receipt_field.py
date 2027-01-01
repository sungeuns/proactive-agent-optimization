"""A receipt-key stress test on pinned daily Amazon Marketplace listing observations.

Keys are scoped to one device, seller, product and private watch.  Refreshes
and immediate repeats are synthetic. No messages or external services.
"""

import argparse
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from itertools import groupby

from tools import lantern_latch_recover as recovery

from . import lantern_peak_panel as prior
from . import lantern_tag_panel as daily
from . import patrol_history as raw

ROOT = raw.ROOT
OUT = ROOT / "results/measured/lantern-latch-receipt-field.json"
PLAN = ROOT / "research/lantern-latch-receipt-field-plan.ko.md"
PLAN_SHA = "4fdddc5d73b8ba190f77bd362c56bc7917884b7d5e7306780fc5f3efacc6d5ee"
PIN = "ddc7ea86c960c204e2634eb120d9b6e7dc061732e9b67d01d4d7b06dcbeefaa5"
MODES = ("refresh", "entry")
STRIDES = (1, 3, 7)
RETRIES = (0, 1, 4)
POLICIES = ("none", "sku", "amount", "revision", "price_run", "prior", "two", "origin")
QUALITY = ("first", "late", "missed", "duplicates", "displays")
COUNTS = (
    "tracks",
    "visits",
    "inactive",
    "started",
    "expired",
    "open_at_visit",
    "still_active",
    "still_changed",
    "merged",
    "merged_same",
    "merged_same_pair",
    "tracks_open",
    "tracks_started",
    "latest_only",
    "only_fee",
)
need = prior.require


def timeline(rows):
    """Enroll on the first valid day. Reject incomplete windows without restarting."""
    if not rows:
        return None
    left = min(rows)
    data = [rows.get(left + i) for i in range(22)]
    if any(v is None or v[2:] != data[0][2:] for v in data):
        return None
    return [v[:2] for v in data]


def recover(values, cap):
    """Use the actual peak reader with anonymous integer totals. No conversion."""
    head = {"series": "Trial", "item": 1, "sku": "Test", "seq": 1}
    doc = None
    # One hypothetical fixed delivery zone. The unit is still USD cents.
    for day, value in enumerate(values):
        seq = day + 1
        current = head | {"seq": seq}
        doc = recovery.resume.advance(
            doc, current | {"totals": [["00000", "99999", value]]}
        )
        if value <= cap:
            yield day, recovery.candidate(doc, head, "00000", cap, current) - 1


def receipt(events, repeats, strategy):
    """Try a fresh process after every accepted request. Only receipts persist."""
    keys, shown = set(), set()
    stats = Counter(dict.fromkeys(QUALITY, 0))
    for _, episode, first, tokens in events:
        key = tokens[strategy]
        for _ in range(repeats + 1):
            if strategy != "none":
                if key in keys:
                    continue
                keys.add(key)
            stats["displays"] += 1
            if episode in shown:
                stats["duplicates"] += 1
            else:
                shown.add(episode)
                stats["first" if first else "late"] += 1
    stats["missed"] = len({r[1] for r in events}) - len(shown)
    return stats


def observe(pairs, stride):
    """A forward full-state oracle grades independently keyed attempts."""
    totals = [a + b for a, b in pairs]
    cap = totals[0] * 95 // 100
    need(len(pairs) >= 2 and (len(pairs) - 1) % stride == 0 and cap > 0)
    truth, eligible = {}, False
    counts = Counter(dict.fromkeys(COUNTS, 0))
    counts.update(tracks=1, visits=(len(pairs) - 1) // stride)
    changed = 0
    for day, value in enumerate(totals):
        if day and value != totals[day - 1]:
            changed = day
        if value <= cap:
            if not eligible:
                episode = day
                counts["started"] += 1
                counts["only_fee"] += int(pairs[day][0] == pairs[day - 1][0])
            truth[day] = episode, changed
        eligible = value <= cap
    counts["tracks_started"] = int(bool(truth))
    recovered = dict(recover(totals, cap)) if truth else {}
    need(recovered == {d: t[0] for d, t in truth.items()})
    events = []
    last_episode = None
    for day in range(stride, len(pairs), stride):
        prev = day - stride
        if day not in truth:
            last_episode = None
            counts["inactive"] += 1
            continue
        episode, change = truth[day]
        first = episode != last_episode
        entered = totals[prev] > cap
        # Two most recent distinct totals with their date bounds.
        recent = change > prev and totals[change - 1] > cap
        if entered:
            prior_key = day
        if entered or recent:
            two_key = day
        if not first:
            counts["still_active"] += 1
            counts["still_changed"] += int(totals[day] != totals[prev])
        else:
            counts["open_at_visit"] += 1
            if entered:
                counts["latest_only"] += 1
            else:
                counts["merged"] += 1
                counts["merged_same"] += int(totals[day] == totals[prev])
                counts["merged_same_pair"] += int(pairs[day] == pairs[prev])
        tokens = {
            "none": None,
            "sku": 0,
            "amount": totals[day],
            "revision": day,
            "price_run": change,
            "prior": prior_key,
            "two": two_key,
            "origin": recovered[day],
        }
        events.append((day, episode, first, tokens))
        last_episode = episode
    counts["tracks_open"] = int(bool(events))
    counts["expired"] = counts["started"] - counts["open_at_visit"]
    return counts, events


def empty():
    return {
        "counts": Counter(dict.fromkeys(COUNTS, 0)),
        "outcomes": {
            mode: {
                str(n): {key: Counter(dict.fromkeys(QUALITY, 0)) for key in POLICIES}
                for n in RETRIES
            }
            for mode in MODES
        },
    }


def record(report, pairs):
    for stride in STRIDES:
        arm = report[str(stride)]
        counts, events = observe(pairs, stride)
        arm["counts"].update(counts)
        if not events:
            continue
        for mode, storms in arm["outcomes"].items():
            attempts = events if mode == "refresh" else [e for e in events if e[2]]
            for repeats, scores in storms.items():
                for key, score in scores.items():
                    score.update(receipt(attempts, int(repeats), key))


def panel(rows, run):
    start, end = map(daily.day_number, raw.WINDOWS[int(run)])
    report = {str(stride): empty() for stride in STRIDES}
    for _, days in daily.products(rows):
        vendors = defaultdict(dict)
        for day, (_, offers, _) in days.items():
            if start <= day <= end:
                for seller, item in offers.items():
                    if not isinstance(item, str):
                        vendors[seller][day] = item
        for vendor in vendors.values():
            pairs = timeline(vendor)
            if pairs:
                record(report, pairs)
    return report


def report():
    need(raw.digest(PLAN) == PLAN_SHA)
    daily_sha = prior.verify()["source"]["daily_sha256"]
    with gzip.open(raw.CACHE, "rb") as f:
        need(hashlib.file_digest(f, "sha256").hexdigest() == daily_sha)
    runs = {}
    with gzip.open(raw.CACHE, "rb") as f:
        lines = (s.rstrip(b"\n").split(b"\t") for s in f)
        for k, rows in groupby(lines, key=lambda r: r[0]):
            if k == b"#":
                continue
            run = k.decode()
            need(run in ("1", "2") and run not in runs)
            runs[run] = panel(rows, run)
    doc = {
        "plan_sha256": PLAN_SHA,
        "daily_sha256": daily_sha,
        "archive_sha256": raw.ZIP_SHA,
        "credit": raw.CREDIT,
        "scope": "Observed USD listing and shipping amounts. Synthetic retries and displays, no customer receipts.",
        "runs": runs,
    }
    check(doc)
    return doc


def check(doc):
    previous = prior.verify()
    need(doc["daily_sha256"] == previous["source"]["daily_sha256"])
    need(doc["plan_sha256"] == raw.digest(PLAN) == PLAN_SHA)
    need(doc["archive_sha256"] == raw.ZIP_SHA and doc["credit"] == raw.CREDIT)
    need(set(doc["runs"]) == {"1", "2"})
    for run, schedules in doc["runs"].items():
        need(set(schedules) == set(map(str, STRIDES)))
        for stride, frame in schedules.items():
            c = frame["counts"]
            need(
                set(c) == set(COUNTS)
                and all(type(v) is int and v >= 0 for v in c.values())
            )
            control = previous["results"][run]["21"]["schedules"][stride]["5"]
            need(all(c[k] == control[k] for k in c if k in control))
            inside = c["visits"] - c["inactive"]
            open_count = c["open_at_visit"]
            need(inside == open_count + c["still_active"])
            need(open_count == c["merged"] + c["latest_only"])
            need(c["merged_same_pair"] <= c["merged_same"] <= c["merged"])
            need(c["still_changed"] <= c["still_active"])
            need(c["only_fee"] <= c["started"] == open_count + c["expired"])
            outcomes = frame["outcomes"]
            need(set(outcomes) == set(MODES))
            for mode, storms in outcomes.items():
                need(set(storms) == set(map(str, RETRIES)))
                eligible_visits = inside if mode == "refresh" else open_count
                for retries, group in storms.items():
                    need(set(group) == set(POLICIES))
                    for policy, v in group.items():
                        need(
                            set(v) == set(QUALITY)
                            and all(type(x) is int and x >= 0 for x in v.values())
                        )
                        need(v["first"] + v["late"] + v["missed"] == open_count)
                        need(v["displays"] == v["first"] + v["late"] + v["duplicates"])
                        if policy != "none":
                            need(
                                v == storms["0"][policy]
                                and v["displays"] <= eligible_visits
                            )
                    need(
                        group["none"]["displays"]
                        == eligible_visits * (1 + int(retries))
                    )
                    need(group["sku"]["first"] == c["tracks_open"])
                    need(group["prior"]["missed"] == c["merged"])
                    need(
                        group["two"]["missed"] == control["missed_by_history"]["total1"]
                    )
                    need(
                        group["origin"]["first"]
                        == group["origin"]["displays"]
                        == open_count
                    )
                    need(group["revision"]["displays"] == eligible_visits)
                    need(group["price_run"]["first"] == open_count)


def read():
    body = OUT.read_bytes()
    need(hashlib.sha256(body).hexdigest() == PIN)
    data = json.loads(body)
    need(body == daily.canonical(data))
    check(data)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    saved = read()
    if args.replay:
        need(saved == report())
    for run, schedules in saved["runs"].items():
        row = schedules["7"]
        print(run, row["counts"], row["outcomes"]["refresh"]["1"])
