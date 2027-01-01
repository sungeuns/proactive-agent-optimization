"""Harmonized paired retail panels. Count only current episodes founded on observations."""

import argparse
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import lantern_latch_pulse_gap_window_overlap_run as client

from . import lantern_latch_pulse_gap_window_overlap_run_data as data
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

STEM = "lantern-latch-pulse-gap-window-overlap-run"
FILE = ROOT / "results/measured" / (STEM + ".json")
PLAN = ROOT / "research" / (STEM + "-plan.ko.md")
PLAN_SHA = "1ba0f95d3de5ad13c03b424de2ed299149576cc565d9d094418f4ba2cfe2ae42"
YEARS = (2014, 2015)
DELAYS = (1, 2, 3)
POLICIES = ("opening", "waiting")
CASES = ("history", "gap", "waiting", "common", "none")
MODES = ("html", "json", "run")
METHODS = {
    f"{mode}_{policy}": (mode, policy == "waiting")
    for policy in POLICIES
    for mode in MODES
}
HIGH = str.maketrans("HL-", "100")
LOW = str.maketrans("HL-", "010")
ORIGIN = 1_700_000_000


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    data.second.read()
    return {
        "plan": PLAN_SHA,
        "archive": data.source.SHA,
        "source": data.source.SOURCE,
        "credit": data.data.previous.CREDIT["credit"],
        "changes": "Simulated endpoint and short price histories, 2014 and 2015. Anonymous counts only. No dispatch, carts or orders.",
        "units": {str(y): digest(data.unit(y)) for y in YEARS},
        "code": {
            Path(p).name: digest(Path(p).read_bytes())
            for p in (data.__file__, client.__file__, __file__)
        },
    }


def score(row, delay):
    """Bit t denotes a review at the visit, regardless of when the price fell."""
    high = int(row[::-1].translate(HIGH), 2)
    low = int(row[::-1].translate(LOW), 2)
    observed = high | low
    opportunities = low & (high << 1) & ~3
    visits = sum(1 << t for t in range(1, len(row), delay))
    # A drop can be reviewed at the first visit while it remains current.
    current = opportunities
    for _ in range(delay - 1):
        current = opportunities | (low & (current << 1))
    current &= visits
    # An initially unknown price cannot start a crossing, even if backfilled.
    active = visits & low & (observed << delay) & ~3
    endpoint = active & (high << delay)
    history = active & current
    opened = bool(observed & 2)
    waiting = bool(observed & visits)
    result = {}
    for arm, (mode, wait) in METHODS.items():
        enrolled = waiting if wait else opened
        reviews = (history if mode == "run" else endpoint) if enrolled else 0
        result[arm] = (enrolled, reviews, reviews & current)
    return opportunities, current, result


def audit_path(row, delay, expected):
    """Issue two price levels and read through the actual on-disk decision engine."""
    setup = {"series": "Shop", "sku": "ITEM", "cap": 100, "stop": ORIGIN + 168 * 3600}
    opened = set()
    totals = Counter()
    with TemporaryDirectory() as tmp:
        folder = Path(tmp).resolve()
        for t in range(1, len(row), delay):
            at = ORIGIN + t * 3600
            tables = [
                (
                    ORIGIN + h * 3600,
                    {} if row[h] == "-" else {"ITEM": 101 if row[h] == "H" else 99},
                )
                for h in range(max(0, t - 7), t + 1)
            ]
            public = {mode: client.publish(mode, "Shop", tables) for mode in MODES}
            for arm, (mode, wait) in METHODS.items():
                path = folder / (arm + ".db")
                user = setup | {"mode": mode, "wait": wait}
                raw = public[mode]
                result = (
                    client.handle(path, "init", at, at, raw, user)
                    if t == 1
                    else client.handle(path, "sync", at, at, raw)
                )
                if result["status"] == "started":
                    need(arm not in opened)
                    opened.add(arm)
                needle = bool(expected[arm][1] & (1 << t))
                need((result["status"] == "review") == needle)
                if needle:
                    h = t - delay
                    if mode == "run":
                        h = t - 1
                        while row[h] == "L":
                            h -= 1
                    need(t - delay <= h < t and row[h] == "H")
                    exact(
                        result,
                        client.view(
                            "review", over_at=ORIGIN + h * 3600, observed=at, total=99
                        ),
                    )
                repeat = client.handle(path, "sync", at, at, raw)
                exact(
                    repeat,
                    client.view("missed" if result["status"] == "missed" else "replay"),
                )
                totals["visits"] += 1
                totals["reviews"] += int(needle)
    exact(sorted(opened), sorted(k for k, v in expected.items() if v[0]))
    return totals


def classes(events, arms):
    _, asked, basic = arms["html_waiting"]
    rich = arms["run_waiting"][2]
    if rich & ~basic:
        yield "history"
    if asked & ~basic:
        yield "gap"
    if rich & ~arms["run_opening"][2]:
        yield "waiting"
    if basic & arms["html_opening"][2]:
        yield "common"
    if not events:
        yield "none"


def aggregate(shops, delay, verify=True):
    totals = Counter()
    methods = {k: Counter() for k in METHODS}
    chosen = Counter(dict.fromkeys(CASES, 0))
    checks = Counter()
    for shop in shops:
        success = set()
        for row in shop:
            events, current, arms = score(row, delay)
            totals["target"] += events.bit_count()
            totals["reachable"] += current.bit_count()
            for arm, (enrolled, reviews, valid) in arms.items():
                m = methods[arm]
                m["enrolled"] += int(enrolled)
                m["reviews"] += reviews.bit_count()
                m["valid"] += valid.bit_count()
                m["unproven"] += (reviews & ~valid).bit_count()
                if valid:
                    success.add(arm)
            for label in classes(events, arms):
                if chosen[label] < 3:
                    chosen[label] += 1
                    if verify:
                        checks.update(audit_path(row, delay, arms))
            for policy in POLICIES:
                basic = arms["html_" + policy][2]
                need(not basic & ~arms["run_" + policy][2])
                need(arms["html_" + policy] == arms["json_" + policy])
        for arm, counts in methods.items():
            counts["sellers"] += int(arm in success)
    ho, hw, ro, rw = (
        methods[name]["valid"]
        for name in ("html_opening", "html_waiting", "run_opening", "run_waiting")
    )
    return {
        "totals": totals,
        "methods": methods,
        "examples": chosen,
        "checks": checks,
        "effects": {
            "seller_opening": ro - ho,
            "seller_waiting": rw - hw,
            "wait_current": hw - ho,
            "wait_history": rw - ro,
            "interaction": rw - ro - hw + ho,
        },
    }


def collect():
    provenance = sources()
    panels = {}
    for year in YEARS:
        meta, shops = data.load(year)
        print(year, meta, flush=True)
        panel = panels[str(year)] = {"meta": meta, "delays": {}}
        for delay in DELAYS:
            row = aggregate(shops, delay)
            panel["delays"][str(delay)] = row
            print(
                year,
                delay,
                row["totals"],
                row["methods"]["html_waiting"],
                row["methods"]["run_waiting"],
                row["effects"],
                flush=True,
            )
    exact(provenance, sources())
    return {"sources": provenance, "panels": panels}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", required=True, action="store_true")
    cli.parse_args()
    need(FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(collect())
    with FILE.open("xb") as out:
        out.write(raw)
    print(digest(raw))
