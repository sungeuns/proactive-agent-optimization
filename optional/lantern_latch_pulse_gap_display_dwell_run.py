"""Change only the temporary Woo sale duration and two private display timeouts."""

import sys
import time
from threading import Event
from unittest.mock import patch

from . import lantern_latch_pulse_gap_display_shop_run as lab
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

base, old, rec = lab.base, lab.old, lab.rec
TIMES = {"A": 570, "B": 3500}
CASES = (("one", base.A), ("two", base.AB), ("short", base.A), ("withdraw", base.A))
STEM = "lantern-latch-pulse-gap-display-dwell"
PLAN = f"research/{STEM}-plan.ko.md"
FILE = ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "fbd36e6d49891b3fc46c56503f7f34ccc71fdfd672edb38a800f410a41b942ef"


def php():
    raw = base.PHP.read_bytes()
    pattern = b"? 2000 : 5000"
    need(raw.count(pattern) == 1)
    return raw.replace(pattern, b"? 2000 : 12000")


def sources():
    need(digest((ROOT / PLAN).read_bytes()) == PLAN_SHA)
    return lab.sources() | {
        "temporary_php": digest(php()),
        PLAN: PLAN_SHA,
        "optional/lantern_latch_pulse_gap_display_dwell_run.py": digest(
            (
                ROOT / "optional/lantern_latch_pulse_gap_display_dwell_run.py"
            ).read_bytes()
        ),
    }


def submit(device, screen, logs, request, timeout):
    def emit(items, limit):
        key = old.panel(items)
        need(key in old.PANELS and old.now() < limit)
        ident = screen.send(key, timeout=timeout)
        logs.append({"at": old.now(), "id": ident, "key": key})
        return True

    # Only the caller submits. The sampling thread never reads the gate.
    with patch.object(old.gate, "MARGIN", timeout + 130):
        return old.gate.deliver(device, request, emit, allowed=lambda: True)


def trial(site, workers, screens, index, name, amounts):
    row = {"case": name, "init": {}, "sync": {}, "screens": {}}
    devices = {}
    for j, arm in enumerate(TIMES):
        k = (index + j) % 2
        devices[arm] = site.dir / f"dwell-{index}-{arm}.db", screens[k], k
        row["screens"][arm] = {"screen": k, "notify": [], "samples": []}
    started, done = Event(), Event()
    task = workers.submit(
        old.prior.monitor,
        devices,
        {k: p["samples"] for k, p in row["screens"].items()},
        started,
        done,
    )
    try:
        need(started.wait(2))
        row["initial"] = rec(base.call, site, "edit", "new", *base.H, *base.NORMAL)
        row["initial_carts"] = base.quotes(site, workers)
        opening = lab.live.checked(row["initial"][1], row["initial_carts"])
        for arm, (db, _, _) in devices.items():
            row["init"][arm] = lab.live.register(db, "band_json", *opening)
        extended = site.dir / "extended.php"
        if index == 0:
            extended.write_bytes(php())
        old.until((old.now() // 1000 + 1) * 1000 + 10)
        short = name == "short"
        with patch.object(base, "PHP", base.PHP if short else extended):
            row["final"] = rec(
                base.call,
                site,
                "edit",
                "first" if short else "new",
                *amounts,
                *base.NORMAL,
            )
        row["final_carts"] = base.quotes(site, workers)
        closing = lab.live.checked(row["final"][1], row["final_carts"])
        raw, count = lab.publish([opening, closing])["band_json"]
        row["packet"] = lab.live.body(raw)
        for arm, (db, _, _) in devices.items():
            row["sync"][arm] = {
                tag: rec(lab.receive, db, "band_json", 2, closing[0], raw, count)
                for tag in ("first", "repeat")
            }
        if name == "withdraw":
            row["withdraw"] = {k: rec(lab.p.withdraw, d[0]) for k, d in devices.items()}
        row["carts"] = base.quotes(site, workers)
        deadline = row["final"][1]["until"]
        request = {
            "series": lab.SERIES,
            "through": 2,
            "deadline": deadline,
            "carts": {k: r[1] for k, r in row["carts"].items()},
        }
        for stage in ("first", "retry"):
            for arm, (db, screen, _) in devices.items():
                panel = row["screens"][arm]
                panel[stage] = rec(
                    submit, db, screen, panel["notify"], request, TIMES[arm]
                )
            if stage == "first":
                time.sleep(0.110)
        if short:
            old.until(deadline + 10)
        else:
            old.until(row["final"][1]["at"] + 6010)
            row["later"] = base.quotes(site, workers)
        row["rise"] = rec(
            base.call,
            site,
            "edit",
            "restore" if short else "new",
            *(amounts if short else base.H),
            *base.NORMAL,
        )
        row["rise_carts"] = base.quotes(site, workers)
    finally:
        done.set()
        task.result(timeout=3)
    print(name, [v["first"][1]["status"] for v in row["screens"].values()], flush=True)
    return row


def measure():
    with patch.multiple(
        base, ARMS=tuple(TIMES), CASES=CASES, sources=sources, run_case=trial
    ):
        return base.measure()


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(measure())
    with FILE.open("xb") as stream:
        stream.write(raw)
    print(len(raw), digest(raw))
