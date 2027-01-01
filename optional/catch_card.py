"""Verify three in-app delivery policies from frozen cart evidence and sampled pixels."""

import json
import re
from collections import Counter

from tools.sale_times import unique

from . import catch_card_run as run
from . import catch_preview as prior
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

FILE = run.FILE
PIN = "f043a50f87bbdb2c3ec384d57534186e5466036ca769ab0f826b7dd0bc9196df"
FORMS = ("html", "json", "table", "run")
POLICIES = ("before", "after", "surface")
ARMS = tuple(f"{p}_{f}" for f in FORMS for p in POLICIES)
CASES = {
    "direct": "direct",
    "hidden": "hidden",
    "before_send": "final_crash",
    "hidden_before": "hidden_crash",
    "no_ack": "no_ack",
    "hidden_no_ack": "hidden_no_ack",
    "owner_before": "direct",
    "owner_after": "direct",
    "equal": "equal",
    "shipping": "shipping",
    "withdrawn": "withdrawn",
    "late": "late",
}
CONTROLS = {"equal", "shipping", "withdrawn", "late"}
DEADLINE = 5000
MAX_GAP = 120


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return doc


def requests(source):
    """Recover the offer from the original shop. No presenter or inbox calls."""
    tables = []
    for step in source["steps"]:
        observed = step["edit"][1]["at"] // 1000
        board = {sku: item[1]["total"] for sku, item in step["carts"].items()}
        tables.append((observed, board))
        prior.publications(step["visit"]["public"][1], tables)
    final = source["steps"][-1]["visit"]
    observed = tables[-1][0]
    epoch = observed * 1000
    sale = epoch + 12000
    quote = final["carts"][prior.SKU][1] | {
        "at": epoch + 120,
        "end": epoch + 160,
        "until": sale,
    }
    return [
        {
            "series": "Coast",
            "sku": prior.SKU,
            "cap": prior.CAP,
            "observed": observed,
            "sale": sale,
            "firm": epoch + DEADLINE,
            "consent": final["consent"],
            "ticket": prior.review(tables, "late_" + form),
            "quote": quote,
        }
        for form in FORMS
    ]


def coverage(samples):
    """Bound both possible acquisition edges. Never fill a missing frame."""
    need(samples and samples[0][1] == samples[-1][1] == "0" * len(ARMS))
    need(samples[-1][0] >= DEADLINE)
    previous = None
    gap = 0
    for start, pixels, end in samples:
        need(type(start) is type(end) is int and 0 <= start <= end)
        need(
            type(pixels) is str
            and len(pixels) == len(ARMS)
            and set(pixels) <= set("012?")
        )
        gap = max(gap, end - start)
        if previous:
            left, right = previous
            need(right <= start)
            gap = max(gap, start - left, end - right)
        previous = start, end
    need(gap <= MAX_GAP)
    return gap


def screen(samples, index):
    """A rise from one to two cards also counts as a repeat without a blank."""
    count = last = ms = unknown = peak = 0
    rises = []
    first = begin = cleared = None
    for start, pixels, end in samples:
        label = pixels[index]
        if label == "?":
            unknown += 1
            begin = None
            continue
        current = int(label)
        peak = max(peak, current)
        rises.extend([end] * max(0, current - last))
        count += max(0, current - last)
        if current:
            if first is None:
                first = end
            if begin is None:
                begin = end
            ms = max(ms, start - begin)
        else:
            if last:
                cleared = end
            begin = None
        last = current
    return {
        "cards": count,
        "unknown": unknown,
        "peak": peak,
        "rises": rises,
        "first": first,
        "ms": ms,
        "cleared": cleared,
        "single": count == 1 and unknown == 0 and ms >= 3000 and cleared < DEADLINE,
    }


def decision(packet, now):
    """All cart fields and ticket prices have already been checked against the shop."""
    if packet["ticket"] is None:
        return "empty"
    if packet["consent"] is False:
        return "withdrawn"
    if packet["quote"]["total"] != packet["ticket"]["total"]:
        return "cart"
    if now >= 120 + 1600:
        return "stale"
    if DEADLINE - now <= 3630:
        return "late"
    return "ready"


def review(row, *, mounted=False):
    """Replay independent sender consumption, renderer marking and response delivery."""
    name = row["name"]
    owner = name in ("owner_before", "owner_after")
    if name in ("before_send", "hidden_before"):
        first_code = 71
    elif name in ("no_ack", "hidden_no_ack") or owner:
        first_code = 72
    else:
        first_code = 0
    first, second = row["attempts"]
    need(row["frames"][0][2] <= first["start"])
    need(second["start"] >= max(first["end"], first["at"] + 260))
    need(second["end"] <= row["frames"][-1][0])
    if owner:
        need(
            type(row["reset"]) is int
            and first["end"] <= row["reset"] <= second["start"]
            and row["reset"] < first["at"] + 3000
        )
    else:
        exact(row["reset"], None)
    removed = set()
    marked = set()
    shown = {arm: [] for arm in ARMS}
    for attempt, code in ((first, first_code), (second, 0)):
        exact(
            sorted(attempt),
            ["at", "code", "end", "offers", "outcomes", "ready", "remaining", "start"],
        )
        t = [attempt[k] for k in ("start", "ready", "at", "end")]
        need(all(type(v) is int for v in t) and t == sorted(t))
        need(t[0] >= (1500 if name == "late" else 200))
        exact(attempt["code"], code)
        offers, outcomes, remaining = [], [], []
        for i, arm in enumerate(ARMS):
            policy = POLICIES[i % len(POLICIES)]
            packet = row["requests"][i // len(POLICIES)]
            status = "empty" if arm in removed else decision(packet, attempt["ready"])
            offers.append(status)
            result = "skipped"
            if status == "ready":
                if policy == "before":
                    removed.add(arm)
                if code != 71:
                    at_host = decision(packet, attempt["at"])
                    # The page stores a single timestamp just before iterating
                    # over its twelve cells. Accept a boundary refusal only if
                    # the next millisecond could have caused precisely that.
                    next_ms = min(attempt["at"] + 1, attempt["end"])
                    next_status = decision(packet, next_ms)
                    actual = attempt["outcomes"][i]
                    if actual == next_status and next_status in ("stale", "late"):
                        result = next_status
                    elif at_host != "ready":
                        result = at_host
                    elif arm in marked:
                        result = "duplicate"
                    else:
                        # With one DOM swap the first build error leaves no
                        # installed receipt. A successful first paint always does.
                        interrupted = name == "owner_before" and attempt is first
                        if policy == "surface" and not (mounted and interrupted):
                            marked.add(arm)
                        if interrupted:
                            result = "interrupted"
                        else:
                            result = "shown"
                            shown[arm].append(attempt["at"])
                    if not code and result in ("duplicate", "shown"):
                        removed.add(arm)
            outcomes.append(result)
            if status == "withdrawn":
                remaining.append("withdrawn")
            elif arm in removed or packet["ticket"] is None:
                remaining.append("empty")
            else:
                remaining.append("review")
        exact(attempt["offers"], offers)
        exact(attempt["outcomes"], outcomes)
        exact(attempt["remaining"], None if code else remaining)
    return shown


def ledger(row, source, methods, *, mounted=False):
    exact(sorted(row), ["attempts", "frames", "name", "requests", "reset", "source"])
    name = row["name"]
    exact(row["source"], source["case"])
    exact(row["requests"], requests(source))
    gap = coverage(row["frames"])
    shown = review(row, mounted=mounted)
    eligible = name not in CONTROLS
    results = {}
    for i, arm in enumerate(ARMS):
        pixel = screen(row["frames"], i)
        paints = shown[arm]
        # Do not reinterpret a successful callback as visible pixels. In the
        # absence of unknown pixels, require one observed rise per submission.
        if not pixel["unknown"]:
            exact(pixel["cards"], len(paints))
            for stamp, rise in zip(paints, pixel["rises"], strict=True):
                need(stamp <= rise)
            if len(paints) == 2:
                exact(pixel["peak"], 1 if name == "owner_after" else 2)
        if not paints:
            exact(pixel["cards"], 0)
        results[arm] = pixel | {
            "eligible": eligible,
            "timely": eligible and pixel["single"],
        }
        stats = methods[arm]
        stats["eligible"] += eligible
        stats["timely"] += results[arm]["timely"]
        stats["shown"] += pixel["cards"]
        stats["painted"] += len(paints)
        stats["duplicates"] += max(0, pixel["cards"] - 1)
        stats["unknown"] += pixel["unknown"]
        stats["unwanted"] += not eligible and pixel["cards"] > 0
        stats["short"] += 0 < pixel["cards"] and pixel["ms"] < 3000
        stats["late"] += pixel["cleared"] is not None and pixel["cleared"] >= DEADLINE
        stats["gap_ms"] = max(stats["gap_ms"], gap)
        stats["frames"] += len(row["frames"])
    return results


def grade(doc, signatures=None, *, mounted=False):
    exact(run.ARMS, ARMS)
    exact(list(run.CASES.items()), list(CASES.items()))
    exact(sorted(doc), ["rows", "sources", "templates", "version"])
    exact(doc["sources"], run.sources() if signatures is None else signatures)
    need(
        type(doc["version"]) is str and re.fullmatch(r"\d+(?:\.\d+){3}", doc["version"])
    )
    exact(len(doc["templates"]), len(ARMS))
    for templates in doc["templates"]:
        need(type(templates) is list and len(templates) == len(set(templates)) == 3)
        need(all(re.fullmatch(r"[0-9a-f]{64}", it) for it in templates))
    trial = prior.read()
    prior.grade(trial)
    source = {r["case"]: r for r in trial["cases"]}
    methods = {arm: Counter() for arm in ARMS}
    cases = {}
    for row, (name, upstream) in zip(doc["rows"], CASES.items(), strict=True):
        exact(row["name"], name)
        cases[name] = ledger(row, source[upstream], methods, mounted=mounted)
    return {"methods": methods, "cases": cases}


if __name__ == "__main__":
    report = grade(read())
    for method, stat in report["methods"].items():
        print(method, dict(stat))
