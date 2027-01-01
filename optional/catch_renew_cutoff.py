"""Offline reconstruction of the five-lane cutoff study from the final three runs."""

import json
import re
from itertools import pairwise
from pathlib import Path

from . import catch_renew_runner as prior
from . import catch_renew_sentry_app as build

ROOT, need, sha = prior.ROOT, prior.need, prior.sha
OUT = prior.OUT.with_name("catch-renew-cutoff.json")
PIN = "0fc66f88545989e103bc8b4effe77726eab4b0405e3e713686d76cd88e4af248"
RUNS = ("run-sNTQqxwT", "run-L3pQHe9a", "run-MdwGedx8")
TRIALS = (
    "240c19c5169a0a3eade05d5d6a10ac2c91a703cfa11e864e216fc2e3e6aac9dc",
    "7c7fceb97f2df70144b08271ca6c0bc26114c559892baa2f7cd56a7f194612f4",
    "e0c1957e140ecb3f5f908f76d79be63b7bdb84dacce47fabe795503653a7ab6b",
)
MODES = ("subscription", "read", "cutoff", "quick", "both")
SCENES = ("steady", "queued", "brief", "enough", "unscheduled", "premature", "extended")
# Offset of replacement and advertised expiry, relative to the planned opening.
TIMING = (
    (None, None),
    (0, None),
    (380, 380),
    (1320, 1320),
    (380, None),
    (380, 1320),
    (None, 380),
)


def sources():
    files = (
        *build.FILES,
        "optional/catch_renew_cutoff_live.py",
        "optional/catch_renew_cutoff_run.sh",
        "optional/catch_renew_sentry_app.py",
        "optional/catch_renew_sentry_live.py",
        "optional/catch_renew_fanout_live.py",
        "optional/catch_renew_runner_live.py",
        "optional/catch_renew_runner_cases.py",
        "optional/catch_renew_show_live.py",
        "optional/catch_renew_delivery_kit.py",
        "optional/catch_renew_inbox_kit.py",
        "optional/native_display.py",
        "research/catch-renew-cutoff-plan.ko.md",
    )
    return {f: sha((ROOT / f).read_bytes()) for f in files}


def capture(folders):
    trials = []
    for folder, digest in zip(folders, TRIALS, strict=True):
        raw = (Path(folder) / "trial.json").read_bytes()
        need(sha(raw) == digest)
        d = json.loads(raw)
        for case in d["cases"]:
            path = Path(folder) / (case["scene"] + ".json")
            need(path.read_bytes() == json.dumps(case).encode())
        trials.append(d)
    record = {"inputs": sources(), "main": trials}
    audit(record)
    return record


def ordered(values):
    need(all(type(v) is int for v in values))
    need(all(a <= b for a, b in pairwise(values)))


def prices(c, x, offset, planned):
    t = c["target"]
    initial = x["initial"]
    observed = initial[1]
    need(initial == [3, observed, 96000, 4000, True, observed + 24000])
    need(
        x["card"]
        == {
            "status": "ready",
            "sku": "CL-101",
            "currency": "KRW",
            "total": 100000,
            "revision": 3,
            "until": initial[5],
        }
    )
    posted = x["before"][1]
    ordered([observed + 1000, x["frames"][0][1][0], t - 220, posted, t])
    cutoff = planned if x["mode"] in ("cutoff", "both") else None
    expires = t + cutoff if cutoff else posted + 30000
    need(x["before"] == [4, posted, 96000, 4000, True, expires])
    need(x["limit"] == min(expires, initial[-1]))
    if offset is None:
        need("after" not in x and "at" not in x)
    else:
        changed = x["after"][1]
        ordered([t + offset, changed, x["at"], x["end"]])
        need(x["after"] == [5, changed, 96000, 4001, True, changed + 30000])
        need(x["at"] <= x["check"] if offset == 0 else x["opened"] < changed)
    return cutoff


def span(samples):
    if not samples:
        return []
    gap = max((b - a for a, b in pairwise(samples)), default=0)
    return [samples[0], samples[-1], len(samples), gap]


def enough(samples):
    return bool(
        samples and samples[-1] - samples[0] >= 1000 and span(samples)[3] <= 150
    )


def score(c, x, part, i):
    """Distinguish sampled old prices from unobserved time until the first blank."""
    t, mode = c["target"], x["mode"]
    offset, planned = TIMING[i]
    cutoff = prices(c, x, offset, planned)
    check, opened, closed, end = [x[k] for k in ("check", "opened", "closed", "end")]
    ordered([t, check, x["passed"], c["open"], opened, t + 1560, end])
    ordered([check, x["close"], closed, end])
    need(x["queued"] == [1, 0, 1] and x["empty"] == [0, 0, 0] and x["inbox"] == "empty")
    early = closed <= x["passed"]
    need(early or opened <= x["close"])
    need(x["paused"] == [1, 0, int(not early)])
    short = x["limit"] - check < 1160
    # The exact comparison lies between check and passed. These runs never
    # straddled 1,160 ms. Only the subscription lane can miss a queued edit.
    need(short == (x["limit"] - x["passed"] < 1160))
    if offset != 0 or mode != "subscription":
        need(early == (short or offset == 0))
    need(x["reads"] == 3 + int(mode != "subscription" and not early))
    fs = x["frames"]
    labels = [label for label, _ in fs]
    need(labels == (["blank"] if early else ["blank", "expected", "blank"]))
    times = [v for _, ts in fs for v in ts]
    need(all(ts for _, ts in fs) and all(a < b for a, b in pairwise(times)))
    ordered([opened, *times[1:], end])
    stamps = [] if early else fs[1][1]
    blank = times[1] if early else fs[-1][1][0]
    need(closed <= blank and times[-1] >= t + 1560)
    # No sample timestamp is within a replacement's recorded start/end interval.
    if offset is not None:
        need(all(not x["after"][1] <= s <= x["at"] for s in times))
    boundary = x.get("at", end)
    stale = [v for v in stamps if v >= boundary]
    before = [v for v in stamps if v < boundary]
    full = enough(before)
    window = max(0, min(boundary, t + 1560) - opened)
    possible = window >= 1000
    need(not full or possible)
    ack = x["result"] == "confirmed"
    if ack:
        need(full and not stale and x["evidence"] == [*span(stamps), 3])
        ordered([stamps[-1], x["close"], closed, blank, x["done"], end])
        need(x["done"] < x["limit"] and (offset is None or x["done"] < boundary))
        if mode in ("quick", "both"):
            need(not enough(stamps[:-1]))
        elif cutoff:
            need(x["limit"] - 110 <= x["close"] < x["limit"])
        else:
            need(x["close"] >= t + 1560)
    else:
        need("done" not in x and "evidence" not in x)
        if short:
            need(x["result"] == "too-short" and early)
        else:
            need(
                x["result"] == "terms" and offset is not None and boundary <= x["close"]
            )
    signals = x["notifications"]
    if offset == 0 and mode != "subscription":
        need(signals in (1, 2))
    else:
        need(signals == 1 + int(x["result"] == "terms"))
    hit = (
        possible and full and ack and not stale and (offset is None or blank < boundary)
    )
    return {
        "part": part,
        "scene": c["scene"],
        "mode": mode,
        "expected": int(possible),
        "window": window,
        "full": int(full),
        "ack": int(ack),
        "hit": int(hit),
        "wrong": int(bool(stale)),
        "wrong_samples": len(stale),
        "straddle": int(
            offset is not None and bool(before) and not stale and blank >= boundary
        ),
        "short": int(short),
        "shown": int(bool(stamps)),
        "change": x["at"] - t if offset is not None else None,
        "notice": cutoff,
        "first": stamps[0] - t if stamps else None,
        "close": x["close"] - t,
        "blank": blank - t,
        "last": stale[-1] - boundary if stale else None,
        "reads": x["reads"],
        "notifications": signals,
        "count": len(times),
    }


def audit(record):
    need(set(record) == {"inputs", "main"})
    need(record["inputs"] == sources() and len(record["main"]) == 3)
    for d, digest in zip(record["main"], TRIALS, strict=True):
        need(sha(json.dumps(d).encode()) == digest)
    app = sha(build.package())
    template = record["main"][0]["templates"][0]
    need(sorted(template.values()) == ["blank", "expected", "item", "old", "wrong"])
    need(all(re.fullmatch("[0-9a-f]{64}", k) for k in template))
    rows = []
    previous = 0
    for part, d in enumerate(record["main"]):
        need(d["part"] == part and d["app"] == app and d["templates"] == [template] * 5)
        need(len(d["cases"]) == 7)
        for j, c in enumerate(d["cases"]):
            i = (j + 2 * part) % 7
            lanes = c["lanes"]
            need(c["scene"] == SCENES[i] and len(lanes) == 5)
            need(previous < lanes[0]["initial"][1] + 1000)
            previous = lanes[-1]["end"]
            for a, b in pairwise(lanes):
                need(a["passed"] <= b["check"] and a["opened"] <= b["opened"])
                need(a["before"][1] <= b["before"][1] and a["end"] <= b["end"])
                if "at" in a:
                    need(a["at"] <= b["after"][1])
            rounds = []
            for slot, x in enumerate(lanes):
                need(x["mode"] == MODES[(slot + 7 * part + i) % 5])
                rows.append(score(c, x, part, i))
                rounds.append([t for _, ts in x["frames"] for t in ts])
            ordered([t for scan in zip(*rounds, strict=True) for t in scan])
    return rows


def totals(rows):
    fields = (
        "expected",
        "full",
        "ack",
        "hit",
        "wrong",
        "wrong_samples",
        "straddle",
        "short",
        "shown",
        "reads",
        "notifications",
        "count",
    )
    return {
        mode: {k: sum(r[k] for r in rows if r["mode"] == mode) for k in fields}
        for mode in MODES
    }


def verified():
    raw = OUT.read_bytes()
    need(sha(raw) == PIN)
    return audit(json.loads(raw))


if __name__ == "__main__":
    print(totals(verified()))
