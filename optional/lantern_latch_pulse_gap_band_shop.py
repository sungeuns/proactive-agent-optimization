"""Replay a pinned six-second Woo guest trace via the offline Band zipapp."""

import argparse
import json
import subprocess
import sys
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_band_kit as kit
from . import lantern_latch_pulse_gap_hook as hook
from .lantern_latch_pulse_gap_fit_host import canonical, runtime
from .lantern_latch_pulse_http import digest

STEM = "lantern-latch-pulse-gap-band-shop"
FILE = kit.ROOT / f"results/measured/{STEM}.json"
PLAN = kit.ROOT / f"research/{STEM}-plan.ko.md"
PLAN_SHA = "dff2c3f44bc76efe01344652ad6ea1bca2500a50442d455ef18ca741c1089fb7"
PIN = "01d61b9952358a8e9b63ae1020998bb6d8cc121380b9c3e22323c05ff5efcb66"
START = int(datetime.fromisoformat("2025-01-06T00:00:00+09:00").timestamp())
WEEK = 7 * 86400
CAP = 100000
DELAYS = (0, 1, 2, 600)
NAMES = ("first", "after_price_restore", "after_fee_restore")


def seconds(at):
    """Preserve the original Korean time of day, with no time dilation."""
    return (at // 1000 + 9 * 3600) % 86400


def inputs():
    steps, counts = hook.observed(hook.read())
    require(hook.live.CAPS == dict.fromkeys(hook.SKUS, CAP))
    times = [seconds(s["at"]) for s in steps]
    require(times == list(range(2269, 2276)))
    require(steps[-1]["at"] - steps[0]["at"] == 6000)
    # The truth is computed only from guest carts, including both fee edits.
    truth = {}
    for i, sku in enumerate(hook.SKUS):
        totals = [s["totals"][sku] for s in steps]
        for j in range(1, len(steps)):
            if totals[j - 1] > CAP >= totals[j]:
                end = next(
                    (times[k] for k in range(j + 1, len(steps)) if totals[k] > CAP),
                    None,
                )
                truth[times[j], i] = end
    require(len(truth) == 6)
    journals = {
        "endpoints": hook.journal("latest", steps),
        "product_only": hook.journal("callback", steps),
        "full": hook.journal("fee_check", steps),
    }
    # Read the current API whenever the trace actually recorded it.
    sampled = [steps[0], *(s for s in steps if s["latest"])]
    journals["api_snapshots"] = [
        row for a, b in pairwise(sampled) for row in hook.journal("latest", [a, b])
    ]
    journals["band"] = journals["full"]
    files = {
        "start.csv": hook.snapshot(steps[0] | {"at": START * 1000}),
        "end.csv": hook.snapshot(steps[-1] | {"at": (START + WEEK) * 1000}),
        "caps.json": canonical(hook.live.CAPS),
        "outside.json": canonical(dict.fromkeys(hook.SKUS, 98000)),
    }
    return files, journals, truth, times[-1], dict(counts)


def table(rows):
    """Round-trip only these generated numeric cells. No external HTML input."""
    markup = (
        "<table>"
        + "".join(
            "<tr>" + "".join(f"<td>{x}</td>" for x in row) + "</tr>" for row in rows
        )
        + "</table>"
    )
    parsed = [[int(td.text) for td in tr] for tr in ElementTree.fromstring(markup)]
    require(parsed == rows)
    return parsed, {
        "json_rows": len(canonical(rows).rstrip()),
        "html_rows": len(markup.encode()),
    }


def score(truth, signals, reads, until, delay):
    """Match any current catalog check, separately from the triggering entry."""
    received = [t for t in reads if t <= until]
    verified = {
        (start, i)
        for (start, i), end in truth.items()
        if any(start <= visit and (end is None or visit < end) for visit in received)
    }
    expired = sum(
        end is not None and t + delay >= end
        for (t, i), end in truth.items()
        if (t, i) in signals
    )
    unknown = sum(
        end is None and t + delay > until
        for (t, i), end in truth.items()
        if (t, i) in signals
    )
    return {
        "extra_checks": len(reads),
        "checks_in_trace": len(received),
        "found_in_trace": len(verified),
        "ended_missed": sum(
            end is not None and key not in verified for key, end in truth.items()
        ),
        "open_unverified": sum(
            end is None and key not in verified for key, end in truth.items()
        ),
        "expired_triggers": expired,
        "unknown_triggers": unknown,
    }


def run(binary):
    files, journals, truth, until, counters = inputs()
    calls = 0

    def invoke(*args):
        nonlocal calls
        calls += 1
        proc = subprocess.run(
            [sys.executable, "-I", "-S", "-B", kit.NAME, *args],
            cwd=folder,
            env={},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=10,
            check=True,
        )
        require(not proc.stderr)
        return json.loads(proc.stdout, object_pairs_hook=unique)

    def review(envelope):
        (folder / "public.json").write_bytes(canonical(envelope))
        args = ("review", "start.csv", "public.json")
        rows = envelope["doc"]["rows"]
        signals = {(t, i) for t, i, b, a in rows if b > CAP >= a}
        require(signals <= truth.keys())
        ticks = sorted({t for t, _ in signals})
        require(len(ticks) == len({t for t, *_ in rows}))
        labels = dict(zip(sorted({t for t, _ in truth}), NAMES, strict=True))
        by_entry = {
            label: sum(when == t for when, _ in signals) for t, label in labels.items()
        }
        data = {
            "public_rows": len(rows),
            "bundles": len(ticks),
            "matching_starts": len(signals),
            "missing_starts": len(truth) - len(signals),
            "by_entry": by_entry,
            "delay": {},
        }
        for delay in DELAYS:
            result = invoke(*args, "caps.json", "--delay", str(delay))
            require(
                result["status"] == "review"
                and not any(
                    result[k] for k in ("scheduled", "sent", "may_display", "skipped")
                )
            )
            require(
                result["publications"] == len(ticks)
                and result["requests"] == len(ticks) + 1
            )
            require(result["read_seconds"] == [*(t + delay for t in ticks), WEEK])
            data["delay"][str(delay)] = score(
                truth, signals, result["read_seconds"][:-1], until, delay
            )
        return data

    with TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / kit.NAME).write_bytes(binary)
        for name, raw in files.items():
            (folder / name).write_bytes(raw)
        arms = {}
        # Keep the band disclosure for the out-of-range and HTML controls.
        band = None
        for name, journal in journals.items():
            log = hook.live.log(
                [((START + seconds(at)) * 1000, k, b, a) for at, k, b, a in journal]
            )
            (folder / "log.csv").write_bytes(log)
            low, high = ("1", "3") if name == "band" else ("0", "99")
            envelope = invoke(
                "publish",
                str(len(journal)),
                "start.csv",
                "log.csv",
                "end.csv",
                "--min-pct",
                low,
                "--max-pct",
                high,
            )
            arms[name] = {"journal_rows": len(journal), **review(envelope)}
            if name == "band":
                band = envelope
        require(band is not None)
        (folder / "public.json").write_bytes(canonical(band))
        outside = invoke(
            "review", "start.csv", "public.json", "outside.json", "--brief"
        )
        require(
            outside
            == {
                "status": "needs_full_feed",
                "scheduled": False,
                "sent": False,
                "may_display": False,
            }
        )
        parsed, sizes = table(band["doc"]["rows"])
        band["doc"]["rows"] = parsed
        arms["html"] = {"journal_rows": len(journals["band"]), **review(band)}
        require(arms["html"] == arms["band"] == arms["full"])
    return {
        "sources": {
            "plan": digest(PLAN.read_bytes()),
            "hook": hook.PIN,
            "runtime": runtime(binary),
        },
        "observed": counters,
        "observed_seconds": 6,
        "episodes": len(truth),
        "open_at_last": sum(end is None for end in truth.values()),
        "synthetic_week": True,
        "command_count": calls,
        "arms": arms,
        "bytes": sizes,
        "outside": outside["status"],
        "sent": False,
        "scheduled": False,
        "may_display": False,
    }


def check(doc):
    require(digest(PLAN.read_bytes()) == PLAN_SHA)
    require(
        doc["sources"]
        == {"plan": PLAN_SHA, "runtime": runtime(kit.build()), "hook": hook.PIN}
    )
    _, journals, truth, until, counters = inputs()
    require(
        doc["synthetic_week"] is True
        and doc["observed_seconds"] == 6
        and doc["open_at_last"] == 2
    )
    # Reconstruct the matching times from the saved Woo data without launching the CLI.
    for name, journal in journals.items():
        matched = {
            (seconds(at), hook.SKUS.index(sku))
            for at, sku, b, a in journal
            if b > CAP >= a
        }
        arm = doc["arms"][name]
        times = sorted({t for t, _ in matched})
        require(arm["journal_rows"] == len(journal) and arm["bundles"] == len(times))
        require(arm["matching_starts"] == arm["public_rows"] == len(matched))
        require(arm["missing_starts"] == len(truth) - len(matched))
        for delay in DELAYS:
            expected = score(truth, matched, [t + delay for t in times], until, delay)
            require(canonical(arm["delay"][str(delay)]) == canonical(expected))
    require(doc["observed"] == counters and doc["episodes"] == len(truth))
    require(doc["arms"]["band"] == doc["arms"]["full"] == doc["arms"]["html"])
    require(doc["outside"] == "needs_full_feed" and doc["command_count"] == 30)
    require(all(doc[key] is False for key in ("may_display", "sent", "scheduled")))
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(raw == canonical(doc) and digest(raw) == PIN)
    return check(doc)


def measure():
    require(digest(PLAN.read_bytes()) == PLAN_SHA)
    return check(run(kit.build()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--measure", action="store_true")
    modes.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure:
        data = canonical(measure())
        with FILE.open("xb") as stream:
            stream.write(data)
        print(digest(data))
    else:
        doc = read()
        if args.replay:
            require(canonical(measure()) == canonical(doc))
        print(
            doc["command_count"],
            "isolated Python calls",
            doc["episodes"],
            "observed entries",
        )
