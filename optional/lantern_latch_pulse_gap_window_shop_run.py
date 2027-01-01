"""Paired private display attempts with a preannounced public price window."""

import sys
import time
from threading import Event
from unittest.mock import patch

from tools import lantern_latch_pulse_gap_window as window

from . import lantern_latch_pulse_gap_display_dwell_run as lab
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

base, old, rec = lab.base, lab.old, lab.rec
source = lab.lab
ARMS = ("A", "B")
CASES = (("long", 5200), ("short", 1900), ("hold", 1000), ("breach", 5200))
STEM = "lantern-latch-pulse-gap-window-shop"
FILE = ROOT / "results/measured" / f"{STEM}.json"
PLAN = f"research/{STEM}-plan.ko.md"
PLAN_SHA = "38712b5fa40c1c47866bf26a45800ed6165054d0d7ed20e133d21558631f5623"


def sources():
    need(digest((ROOT / PLAN).read_bytes()) == PLAN_SHA)
    return lab.sources() | {
        PLAN: PLAN_SHA,
        **{
            p: digest((ROOT / p).read_bytes())
            for p in (
                "optional/lantern_latch_pulse_gap_window_shop_run.py",
                "tools/lantern_latch_pulse_gap_window.py",
            )
        },
    }


def seller(site, desired, until, override, requested):
    """The only rise writer has no access to either agent's intent or receipt."""
    old.until(desired)
    at = old.now()
    requested.set()
    if not override:
        old.until(until)
    rise = rec(base.call, site, "edit", "new", *base.H, *base.NORMAL)
    return at, rise


def trial(site, workers, screens, index, name, period):
    row = {"case": name, "init": {}, "sync": {}, "screens": {}}
    devices = {}
    for j, arm in enumerate(ARMS):
        k = (index + j) % 2
        devices[arm] = site.dir / f"window-{index}-{arm}.db", screens[k], k
        row["screens"][arm] = {"screen": k, "notify": [], "samples": []}
    started, done, requested = Event(), Event(), Event()
    task = workers.submit(
        old.prior.monitor,
        devices,
        {k: v["samples"] for k, v in row["screens"].items()},
        started,
        done,
    )
    try:
        need(started.wait(2))
        row["initial"] = rec(base.call, site, "edit", "new", *base.H, *base.NORMAL)
        row["initial_carts"] = base.quotes(site, workers)
        first = source.live.checked(row["initial"][1], row["initial_carts"])
        for arm, (db, _, _) in devices.items():
            row["init"][arm] = source.live.register(db, "band_json", *first)
        extended = site.dir / "extended.php"
        if not index:
            extended.write_bytes(lab.php())
        old.until((old.now() // 1000 + 1) * 1000 + 10)
        with patch.object(base, "PHP", extended):
            row["final"] = rec(base.call, site, "edit", "new", *base.A, *base.NORMAL)
        final = row["final"][1]
        floor = final["at"] + period
        terms = source.p.encode({"sale_end_ms": final["until"], "firm_until_ms": floor})
        row["terms"] = [old.now(), source.p.parse(terms)]
        future = workers.submit(
            seller, site, final["at"] + 1100, floor, name == "breach", requested
        )
        row["final_carts"] = base.quotes(site, workers)
        closing = source.live.checked(final, row["final_carts"])
        raw, count = source.publish([first, closing])["band_json"]
        row["packet"] = source.live.body(raw)
        public = {}
        for arm, (db, _, _) in devices.items():
            public[arm] = source.p.parse(terms)
            row["sync"][arm] = {
                tag: rec(source.receive, db, "band_json", 2, closing[0], raw, count)
                for tag in ("first", "repeat")
            }
        row["carts"] = base.quotes(site, workers)
        row["choices"] = []
        for stage in ("first", "retry"):
            for arm, (db, screen, _) in devices.items():
                panel = row["screens"][arm]
                end, firm = public[arm]["sale_end_ms"], public[arm]["firm_until_ms"]
                request = {
                    "series": source.SERIES,
                    "through": 2,
                    "deadline": end if arm == "A" else min(end, firm),
                    "carts": {k: v[1] for k, v in row["carts"].items()},
                }
                now = old.now()
                ms = 3500 if arm == "A" else window.choose(now, end, firm)
                row["choices"].append([arm, now, ms])
                if ms:
                    panel[stage] = rec(
                        lab.submit, db, screen, panel["notify"], request, ms
                    )
                else:
                    panel[stage] = [
                        now,
                        {"through": 2, "status": "hold", "cards": []},
                        old.now(),
                    ]
            if stage == "first":
                time.sleep(0.110)
        if name in ("long", "short"):
            need(requested.wait(3))
            row["held_carts"] = base.quotes(site, workers)
        row["requested"], row["rise"] = future.result(timeout=10)
        row["rise_carts"] = base.quotes(site, workers)
        old.until(max(p["first"][2] for p in row["screens"].values()) + 4000)
    finally:
        done.set()
        task.result(timeout=3)
    print(
        name,
        row["rise"][0] - row["requested"],
        [c[2] for c in row["choices"]],
        flush=True,
    )
    return row


def measure():
    with patch.multiple(base, ARMS=ARMS, CASES=CASES, sources=sources, run_case=trial):
        return base.measure()


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(measure())
    with FILE.open("xb") as stream:
        stream.write(raw)
    print(len(raw), digest(raw))
