"""Post-hoc price vs quantity meaning, with first credit anywhere in the live spell."""

import json
import sys
from collections import Counter

from . import catch_renew_dailywatch as study
from .catch_renew_dailywatch_prices import SITE, SOURCE, encode, load, need

OUT = study.OUT.with_name("catch-renew-dailywatch-deals.json")


def spells(days, strict):
    window = []
    for cell in days:
        if cell:
            a, b, t, u = cell
            if t is not None and u == 0 and not (strict and t and t <= a):
                window.append((a, b, (t or 2 * a) + b))
                continue
        if window:
            yield window
            window = []
    if window:
        yield window


def marks(values, cap, p, history):
    return {
        i
        for i in range(p, len(values), p)
        if values[i] <= cap
        and (max(values[i - p : i]) if history else values[i - p]) > cap
    }


def tally(run, cap, p, history):
    unit = [2 * a + b for a, b, _ in run]
    real = [v for _, _, v in run]
    labels = [None] * len(real)
    n = fixed = masked = 0
    active = None
    for i, total in enumerate(real):
        if total > cap:
            active = None
        elif i and real[i - 1] > cap:
            active = i
            n += 1
            fixed += run[i][:2] == run[i - 1][:2]
            masked += unit[i] > cap
        labels[i] = active
    broad = marks(unit, cap, p, history)
    exact = marks(real, cap, p, history)
    complete = {labels[i] for i in exact}
    need(None not in complete and len(complete) == len(exact))
    valid = [labels[i] for i in broad if labels[i] is not None]
    credited = set(valid)
    return {
        "days": len(run),
        "opportunities": n,
        "sameBoth": fixed,
        "hiddenAtStart": masked,
        "exact": len(exact),
        "unit": len(credited),
        "outside": len(broad) - len(valid),
        "duplicate": len(valid) - len(credited),
        "late": sum(k > labels[k] for k in broad if labels[k] is not None),
        "both": len(complete & credited),
        "onlyExact": len(complete - credited),
        "onlyUnit": len(credited - complete),
        "neverCheapAtUnit": len(
            set(labels) - {None} - {labels[i] for i, v in enumerate(unit) if v <= cap}
        ),
    }


def report():
    base = json.loads(study.OUT.read_bytes())
    cohorts = load()["cohorts"]
    all_rows = {}
    for strict in [False, True]:
        for p, hist in [(1, False), (7, False), (7, True)]:
            name = (
                ("strict" if strict else "main")
                + str(p)
                + ("history" if hist else "endpoints")
            )
            total = Counter()
            years = {}
            for group in cohorts:
                y = str(group["meta"]["year"])
                stats = Counter()
                for _, ref, _, days in group["pairs"]:
                    for run in spells(days, strict):
                        stats.update(tally(run, ref * 95 // 100, p, hist))
                if not strict:
                    ref = base["year"][y]["cases"]["deals"]
                    need(
                        stats["days"] == ref["days"]
                        and stats["opportunities"] == ref["opportunities"]
                    )
                    if p == 7:
                        need(stats["exact"] == ref["history" if hist else "plain"])
                if p == 1:
                    need(
                        stats["onlyExact"] == stats["neverCheapAtUnit"]
                        and stats["exact"] == stats["opportunities"]
                    )
                total.update(stats)
                years[y] = dict(stats)
            all_rows[name] = {"year": years, "all": dict(total)}
    return {"source": SOURCE, "url": SITE, "scenarios": all_rows}


if __name__ == "__main__":
    results = report()
    raw = encode(results)
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
    for k, v in results["scenarios"].items():
        print(k, v["all"])
