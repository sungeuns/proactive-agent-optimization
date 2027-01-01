"""Offline audit of two immutable Chrome + X11 shelf trials. No renderer imports."""

import hashlib
import json
import re
from itertools import pairwise
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "results/measured"
PINS = {
    380: "20767143b59ebd29ed68584f8965d8957a34bd7bcfcb1049822bd12fc332626c",
    560: "86277ac373c0e1bc85f38781a04fbd8d7d775cdabca60a7b7ab07be538524aa0",
}
REPEAT_PINS = {
    380: "2a8f825dc9a2a679a47febb2dcee07e44027b676d23be2a32aa406e3582691f7",
    560: "8976d605eb3b084f24165bdcb675104036b335a15bff969b2104c691cac2b850",
}
PLANS = {
    "plan": "f0834c59fd7ba9b601ae62547ca4cd27fdef64a3b30ba112220cb90413e4474a",
    "probe": "c817176432b9faa9952583c5273bc6b0d7c6161c5ed875184017a2493386e72d",
}
LIMITS = {
    "price": 5,
    "single": 1,
    "three": 3,
    "five": 5,
    "short3": 3,
    "short5": 5,
    "peek": 5,
}
VERSIONS = {
    "wordpress": "7.2",
    "woocommerce": "11.4.1",
    "php": "8.5.4",
    "database": "11.8.6",
    "timezone": "Asia/Seoul",
    "db_schema": "11.4.1",
}


def require(value):
    if not value:
        raise ValueError("Inconsistent shelf evidence")


def exact(left, right):
    require(json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True))


def integer(x):
    return type(x) is int


def digest(x):
    require(type(x) is str and re.fullmatch("[0-9a-f]{64}", x))
    return x


def pinned(path, expected):
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == expected)
    return raw


def receipt(mode, chosen, totals):
    """Construct the title and message from seller observations, never from event text."""
    lines = [f"{k} {totals[k]}원" for k in chosen]
    if mode == "peek":
        return ["배송 포함 · 모의 재할인", f"{lines[0]} 외 {len(lines) - 1}개"]
    if mode in ("short3", "short5"):
        parts = [f"{k.removeprefix('WX-')}/{totals[k]}" for k in chosen]
        split = 1 if mode == "short3" else 2
        return ["WX 배송포함₩ " + " ".join(parts[:split]), " ".join(parts[split:])]
    return [f"배송 포함 단품 {len(lines)}개", " · ".join(lines)]


def catalog(case, phase, since):
    """Establish eligibility from the observed 120,000 KRW interlude, never a new start date."""
    due, stamp, ready = [case[k] for k in ("due", "stamp", "ready")]
    rows = list(
        zip(
            *(case[k] for k in ("previous", "observed", "current", "normal")),
            strict=True,
        )
    )
    require(len(rows) == 8 and all(integer(t) for t in (due, stamp, ready)))
    end = rows[0][2][4]
    require(
        integer(end)
        and 0 < min(since) <= max(since) < stamp < ready < due - 300 < due < end
    )
    # The fixture sets end = time() + 12 seconds during the sale rewrite.
    # Bound that unknown integer-second stamp by the scheduled rewrite and the
    # independently recorded completion of the follow-up read.
    require(
        end % 1000 == 0 and (due - 1800) // 1000 <= end // 1000 - 12 <= ready // 1000
    )
    eligible = []
    totals = {}
    restored = []
    unchanged = []
    for i, (previous, observed, current, after) in enumerate(rows):
        sku = f"WX-{101 + i}"
        unit = 95000 - 100 * i
        require(all(integer(t) for t in [previous[3], previous[4], current[3]]))
        require(
            0 < previous[3] < min(since)
            and previous[4] > end
            and stamp < current[3] <= ready
        )
        exact(previous, [sku, unit, True, previous[3], previous[4]])
        exact(current, [sku, unit, True, current[3], end])
        if observed[2] is False:
            exact(observed, [sku, 120000, False, 0, 0])
            eligible.append(sku)
        else:
            exact(observed, previous)
        # Post-deadline checks can fall within the same WooCommerce clock second.
        # Do not silently equate an advertised end timestamp with restoration.
        if after[1] == 120000:
            exact(after, [sku, 120000, False, current[3], end])
            restored.append(sku)
        else:
            exact(after, [sku, unit, after[2], current[3], end])
            require(type(after[2]) is bool)
            if after[2]:
                unchanged.append(sku)
        totals[sku] = unit + 4000
        require(totals[sku] <= 100000)
    exact(eligible, [f"WX-{n}" for n in range(101 + 2 * phase, 106 + 2 * phase)])
    return {
        "eligible": eligible,
        "totals": totals,
        "end": end,
        "restored": restored,
        "still_flagged": unchanged,
    }


def display(proof, chosen, due, end, shown):
    """Score the complete time series. Inconclusive observations retain their denominator."""
    blank = digest(proof["blank"])
    expected = digest(proof["expected"])
    require(blank != expected)
    sku_changed, price_changed = [], []
    for sku, pair in zip(chosen, proof["altered"], strict=True):
        a, b = map(digest, pair)
        require(a != blank and b != blank)
        if a != expected:
            sku_changed.append(sku)
        if b != expected:
            price_changed.append(sku)
    sensitive = [x for x in chosen if x in sku_changed and x in price_changed]
    times = []
    matches = []
    blank_times = []
    unknown = 0
    prev = None
    for value, points in proof["frames"]:
        require(digest(value) != prev and points and all(map(integer, points)))
        prev = value
        times.extend(points)
        if value == expected:
            matches.append(points)
        elif value == blank:
            blank_times.extend(points)
        else:
            unknown += len(points)
    gaps = [b - a for a, b in pairwise(times)]
    require(all(g > 0 for g in gaps))
    gap = max(gaps, default=0)
    limit = end - due
    reasons = []
    if not times or times[0] >= 0 or times[-1] < limit:
        reasons.append("incomplete")
    if gap > 150:
        reasons.append("gap")
    if len(matches) != 1:
        reasons.append("fragmented" if matches else "absent")
    first = matches[0][0] if matches else None
    last = matches[-1][-1] if matches else None
    # Never add disjoint durations together. Count only ticks strictly before expiry.
    spans = []
    for run in matches:
        ontime = [t for t in run if 0 <= t < limit]
        spans.append(ontime[-1] - ontime[0] if ontime else 0)
    duration = max(spans, default=0)
    if duration < 1000:
        reasons.append("short")
    if first is not None and first < shown - due:
        reasons.append("premature")
    gone = next((t for t in blank_times if last is not None and t > last), None)
    if (
        gone is None
        or gone >= limit
        or any(v != blank and ts[-1] >= limit for v, ts in proof["frames"])
    ):
        reasons.append("expiry")
    return {
        "frames": len(times),
        "unknown": unknown,
        "matches": sum(map(len, matches)),
        "segments": len(matches),
        "max_gap_ms": gap,
        "duration_ms": duration,
        "first_ms": first,
        "last_ms": last,
        "blank_ms": gone,
        "margin_ms": None if gone is None else limit - gone,
        "sku_changed": sku_changed,
        "price_changed": price_changed,
        "both": sensitive,
        "reasons": reasons,
        "visible": sensitive if not reasons else [],
    }


def audit_mode(doc, mode, phase, catalog):
    case = doc["cases"][phase]
    due, end = case["due"], catalog["end"]
    totals, eligible = catalog["totals"], catalog["eligible"]
    choices = totals if mode == "price" else eligible
    chosen = sorted(choices, key=totals.get)[: LIMITS[mode]]
    reads = doc["reads"][mode]
    n = 1 + len(chosen)
    exact(len(reads), n * 2)
    transaction = reads[phase * n : (phase + 1) * n]
    first = transaction[0][1]
    exact(transaction[0], ["read", first, phase])
    require(integer(first) and due <= first < end)
    checked, removed = doc["records"][mode][phase * 2 + 1 : phase * 2 + 3]
    event = checked[2]["event"]
    exact(len(event["items"]), len(chosen))
    done = first
    items = []
    for sku, row in zip(chosen, transaction[1:], strict=True):
        start, finish = row[1:3]
        require(integer(start) and integer(finish) and done <= start < finish < end)
        exact(
            row,
            [
                "quote",
                start,
                finish,
                sku,
                200,
                [totals[sku] - 4000, 4000, totals[sku], True],
            ],
        )
        # The browser creates the quote between the previous server completion
        # and this request's arrival. Its lifetime is min(created + 10 s, sale end).
        deadline = event["items"][len(items)][2]
        require(integer(deadline) and finish < deadline)
        require(min(done + 10000, end) <= deadline <= min(start + 10000, end))
        items.append([sku, totals[sku], deadline])
        done = finish
    earliest = min(row[2] for row in items)
    wake, shown, accepted, clear, deleted, checked_at, cleared_at = times = (
        event["time"],
        event["shown"],
        event["accepted"],
        event["clear"],
        removed[2]["time"],
        checked[1],
        removed[1],
    )
    require(all(map(integer, times)) and type(event["newWorker"]) is bool)
    require(
        due <= wake < due + 10000
        and wake <= first
        and done <= shown <= accepted <= checked_at < clear <= deleted <= cleared_at
    )
    require(shown + 2500 < earliest and clear == min(shown + 4000, earliest - 500))
    exact(
        checked,
        [
            "checked",
            checked_at,
            {
                "phase": phase,
                "event": {
                    "time": wake,
                    "due": due,
                    "newWorker": event["newWorker"],
                    "state": "registered",
                    "items": items,
                    "shown": shown,
                    "accepted": accepted,
                    "clear": clear,
                },
            },
        ],
    )
    exact(
        removed,
        ["removed", cleared_at, {"phase": phase, "time": deleted, "removed": True}],
    )
    proof = case["visual"][mode]
    exact(proof["text"], receipt(mode, chosen, totals))
    pixels = display(proof, chosen, due, end, shown)
    visible = pixels["visible"]
    hits = [x for x in visible if x in eligible]
    return {
        "phase": phase,
        "target": eligible,
        "quoted": chosen,
        "hits": hits,
        "missed": [x for x in eligible if x not in hits],
        "outside": [x for x in visible if x not in eligible],
        "inside": [x for x in chosen if x in eligible],
        "new_worker": event["newWorker"],
        "wake_ms": wake - due,
        "read_ms": first - due,
        "first_quote_ms": transaction[1][1] - due,
        "last_reply_ms": done - due,
        "quote_window_ms": done - transaction[1][1],
        "shown_ms": shown - due,
        "accepted_ms": accepted - due,
        "clear_ms": clear - due,
        "removed_ms": deleted - due,
        "end_ms": end - due,
        "earliest_quote_end_ms": earliest - due,
        "quotes_expiring_before_sale": sum(item[2] < end for item in items),
        "accepted_to_first_ms": None
        if pixels["first_ms"] is None
        else pixels["first_ms"] - (accepted - due),
        "first_to_deadline_ms": None
        if pixels["first_ms"] is None
        else (end - due) - pixels["first_ms"],
        "scheduled_clear_to_blank_ms": None
        if pixels["blank_ms"] is None
        else pixels["blank_ms"] - (clear - due),
        "pixels": pixels,
    }


def by_mode(pair):
    def count(key):
        return sum(len(r[key]) for r in pair)

    def changed(key):
        return sum(len(r["pixels"][key]) for r in pair)

    return {
        "opportunities": count("target"),
        "non_targets": sum(8 - len(r["target"]) for r in pair),
        "checks": count("quoted"),
        "registered_hit": count("inside"),
        "registered_outside": count("quoted") - count("inside"),
        "sku_changed": changed("sku_changed"),
        "price_changed": changed("price_changed"),
        "both": changed("both"),
        "visible": changed("visible"),
        "unconfirmed": count("quoted") - changed("visible"),
        "hit": count("hits"),
        "outside": count("outside"),
        "miss": count("missed"),
        "not_selected": count("target") - count("inside"),
        "selected_unconfirmed": count("inside") - count("hits"),
        "all": sum(not r["missed"] and not r["outside"] for r in pair),
        "workers_different_from_install": sum(r["new_worker"] for r in pair),
        "phases": pair,
    }


def bounds(values):
    available = [x for x in values if x is not None]
    return [min(available), max(available)] if available else [None, None]


def validate(doc, width=None):
    if width is None:
        width = doc["width"]
    require(width in PINS)
    exact(doc["width"], width)
    exact(doc["chrome"], "Google Chrome for Testing 153.0.8010.12")
    exact(doc["versions"], VERSIONS)
    exact([doc["before"], doc["after"], doc["sessions"]], [0, 0, 0])
    exact(len(doc["cases"]), 2)
    times = [c["due"] for c in doc["cases"]]
    exact(times[1] - times[0], 18000)
    for table in (doc["reads"], doc["records"], *(c["visual"] for c in doc["cases"])):
        exact(sorted(table), sorted(LIMITS))
    enrolled = []
    for logs in doc["records"].values():
        exact(len(logs), 5)
        _, at, job = logs[0]
        since = job["since"]
        require(integer(since) and integer(at) and 0 < since <= at <= times[0] - 35000)
        exact(logs[0], ["armed", at, {"since": since, "times": times}])
        enrolled.append(since)
    products = [catalog(c, i, enrolled) for i, c in enumerate(doc["cases"])]
    require(products[0]["end"] < doc["cases"][1]["stamp"])
    modes = {
        name: by_mode(
            [audit_mode(doc, name, i, facts) for i, facts in enumerate(products)]
        )
        for name in LIMITS
    }
    calls = sum(m["checks"] for m in modes.values())
    exact(
        [doc["php"], doc["callbacks"], doc["codes"]],
        [calls, 3 * calls, [[200, 200, 201]] * calls],
    )
    runs = [r for m in modes.values() for r in m["phases"]]
    tracks = [r["pixels"] for r in runs]
    return {
        "width": width,
        "by_mode": modes,
        "rounds": len(products),
        "catalog_opportunities": sum(len(p["eligible"]) for p in products),
        "catalog_controls": sum(8 - len(p["eligible"]) for p in products),
        "restored_after_expiry": sum(len(p["restored"]) for p in products),
        "sale_flag_after_expiry": sum(len(p["still_flagged"]) for p in products),
        "public_reads": len(runs),
        "quote_http": calls,
        "php": doc["php"],
        "callbacks": doc["callbacks"],
        "sessions": doc["sessions"],
        "orders": doc["after"],
        "registrations": len(runs),
        "sale_ends_after_start_window": sum(
            p["end"] > due + 10000 for p, due in zip(products, times, strict=True)
        ),
        "quotes_expiring_before_sale": sum(
            r["quotes_expiring_before_sale"] for r in runs
        ),
        "different_from_install_by_round": [
            sum(r["new_worker"] for r in runs if r["phase"] == i) for i in range(2)
        ],
        "all_frames": sum(v["frames"] for v in tracks),
        "unknown_frames": sum(v["unknown"] for v in tracks),
        "matched_frames": sum(v["matches"] for v in tracks),
        "confirmed_windows": sum(not v["reasons"] for v in tracks),
        "max_gap_ms": max(v["max_gap_ms"] for v in tracks),
        "timing_ms": {
            k: bounds([r[k + "_ms"] for r in runs])
            for k in (
                "wake",
                "read",
                "first_quote",
                "last_reply",
                "earliest_quote_end",
                "quote_window",
                "accepted_to_first",
                "first_to_deadline",
                "scheduled_clear_to_blank",
                "shown",
                "accepted",
                "clear",
                "removed",
                "end",
            )
        }
        | {
            k: bounds([v[k + "_ms"] for v in tracks])
            for k in ("first", "last", "duration", "blank", "margin")
        },
    }


def _recordings(pins, suffix):
    for key, pin in PLANS.items():
        pinned(ROOT / f"research/catch-renew-shelf-{key}.ko.md", pin)
    return {
        str(width): validate(
            json.loads(pinned(DATA / f"catch-renew-shelf-{suffix}{width}.json", pin)),
            width,
        )
        for width, pin in pins.items()
    }


def verify():
    return _recordings(PINS, "")


def verify_repeat():
    return _recordings(REPEAT_PINS, "repeat-")


def raw_frames(folder, doc):
    """Cross-check optional local raw XWD pixels without bundling screen files."""
    counts = {"matching": 0, "other": 0, "absent": 0}
    for phase, case in enumerate(doc["cases"]):
        for mode, proof in case["visual"].items():
            path = folder / f"{phase}-{mode}.raw"
            if not path.exists():
                counts["absent"] += 1
                continue
            pixels = path.read_bytes()
            require(len(pixels) == 620 * 170 * 4)
            same = hashlib.sha256(pixels).hexdigest() == proof["expected"]
            counts["matching" if same else "other"] += 1
    return counts


if __name__ == "__main__":
    for cohort, trials in (("primary", verify()), ("repeat", verify_repeat())):
        for result in trials.values():
            compact = {
                mode: {k: v for k, v in row.items() if k != "phases"}
                for mode, row in result["by_mode"].items()
            }
            print(json.dumps(result | {"cohort": cohort, "by_mode": compact}))
