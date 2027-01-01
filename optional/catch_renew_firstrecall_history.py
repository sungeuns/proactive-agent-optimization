"""Recompute post-display eligibility, stale exposure and verification calls."""

import argparse
import json
from collections import Counter
from datetime import date
from pathlib import Path

from . import catch_renew_firstcover_history as previous
from . import catch_renew_firstrecall_history_gap as gap
from . import catch_renew_firstrecall_history_replay as replay

src, need = replay.src, replay.need
OUT = src.ROOT / "results/catch-renew-firstrecall-history.json"
GAP_REPORT = OUT.with_name("catch-renew-firstrecall-history-gap.json")
RAW = OUT.parent / "measured" / OUT.name
PIN = "0b5cb22e3ff62c9c2f5f4166fca9e131152476f380b4eb40302e9e623614b98a"


def reconcile(cell, w, ref):
    signals, patterns = cell["signals"], cell["patterns"]
    need(set(cell) == {"patterns", "reasons", "signals"})
    need(
        len(cell["reasons"]) == 4
        and all(type(x) is int and x >= 0 for x in cell["reasons"])
    )
    size = sum(cell["reasons"][1:])
    need(sum(patterns.values()) == size)
    for p, n in patterns.items():
        need(type(n) is int and n > 0)
        need(len(p) == len(signals) and set(p) <= set(src.STATES))
    for j, s in enumerate(signals):
        need(len(s) == 5 and all(type(x) is int and x >= 0 for x in s))
        items, events, due, edges, cheaper = s
        need(0 <= edges <= due <= events <= items <= events * w and events <= size)
        count = sum(
            n
            for p, n in patterns.items()
            if (p[j] == "V") != (j == 0 or p[j - 1] == "V")
        )
        need(count == edges)
        need(cheaper <= sum(n for p, n in patterns.items() if p[j] in "SB"))
    if signals:
        ref["cheaper"] += signals[0][4]
    ref["reasons"].append(cell["reasons"])
    for p, n in patterns.items():
        ref["paths"][p[:2]] += n


def compare(ref, prior):
    p = ref["paths"]
    need(previous.add(ref["reasons"]) == prior["truth"])
    for i, code in enumerate(src.STATES):
        for j, c in enumerate(src.STATES):
            need(p[code + c] == prior["paired"][i][j])
    for k in (1, 2):
        need(sum(n for path, n in p.items() if len(path) < k) == prior["lost"][k - 1])
        expect = prior["next"][str(k)]
        rows = expect["rules"]["base"]["outcomes"]
        if k == 1:
            need(rows["cheaperOver"] == ref["cheaper"])
        states = [
            rows["equal"] + rows["under"],
            rows["budgetOnly"],
            rows["overBudget"],
            expect["sample"]["off"],
            expect["sample"]["unknown"],
        ]
        for code, n in zip(src.STATES, states, strict=True):
            need(
                sum(
                    cnt
                    for path, cnt in p.items()
                    if len(path) >= k and path[k - 1] == code
                )
                == n
            )


def summarize(raw):
    need(raw["sources"] == src.pins())
    old = previous.frozen()[0]["markets"]
    files = src.data.files()
    need(raw["markets"].keys() == old.keys() == files.keys())
    all_windows = replay.Sample()
    widths = {str(w): replay.Sample() for w in src.WIDTHS}
    disjoint = replay.Sample()
    splits = {}
    n = line_count = alerts = cut = 0
    for market, entry in raw["markets"].items():
        times = [date.fromisoformat(r["day"]).toordinal() for r in files[market]]
        reference = old[market]
        need(entry["files"] == reference["files"] == len(times))
        need(entry["lines"] == reference["lines"] and entry["days"] == times)
        need(entry["stores"].keys() == reference["stores"].keys())
        n += len(times)
        line_count += entry["lines"]
        length = times[1] - times[0]
        need(
            length in (1, 2)
            and all(t == times[0] + i * length for i, t in enumerate(times))
        )
        for k, store in entry["stores"].items():
            need(len(store) == len(times) - src.GAP)
            name = f"{market}-{k}"
            subset = replay.Sample()
            baseline = {
                w: {"cheaper": 0, "reasons": [], "paths": Counter()} for w in widths
            }
            for day, series in enumerate(store):
                need(series.keys() == widths.keys())
                left = min(src.FOLLOW, len(store) - day - 1)
                for w, row in series.items():
                    need(len(row["signals"]) == left)
                    reconcile(row, int(w), baseline[w])
                    size = sum(row["reasons"][1:])
                    alerts += size
                    if left < src.FOLLOW:
                        cut += size
                        continue
                    for sample in (subset, all_windows, widths[w]):
                        sample.append(row, length)
                    if day % (src.GAP + src.FOLLOW + 1) == 0:
                        disjoint.append(row, length)
            for w, ref in baseline.items():
                compare(ref, reference["stores"][k][w])
            splits[name] = subset.results()
    report = all_windows.results()
    sizes = {w: sample.results() for w, sample in widths.items()}
    need(
        previous.add(list(splits.values()))
        == report
        == previous.add(list(sizes.values()))
    )
    need(
        n == 119
        and line_count == 4710986
        and alerts == 245472
        and report["alerts"] + cut == alerts
    )
    return {
        "files": n,
        "lines": line_count,
        "alerts": alerts,
        "censored": cut,
        "all": report,
        "duration": all_windows.days(),
        "disjoint": disjoint.results(),
        "byWidth": sizes,
        "byMarket": splits,
        "scope": "Overlapping baskets and mock eligibility calls on seven subsequent historical retail panels. No observations of actual display times or purchases.",
    }


def frozen():
    need(src.sim.SHA(RAW) == PIN)
    return json.loads(RAW.read_bytes())


def check():
    corpus = frozen()
    result = summarize(corpus)
    follow = gap.study(corpus)
    need(follow == json.loads(GAP_REPORT.read_bytes()))
    missing = follow["conditions"]["3-4"]["fallback"]["none"]
    control = result["all"]["policies"]["lostPause"]
    need(missing["lost"] == control["lost"] and missing["outside"] == control["checks"])
    need(
        follow["conditions"]["lag"]["fallback"]["latest"]["lost"]
        == result["all"]["policies"]["resume"]["checks"]
    )
    need(result == json.loads(OUT.read_bytes()))
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--raw", type=Path, metavar="ARCHIVES")
    opt = p.parse_args()
    if opt.raw:
        need(src.capture(opt.raw) == frozen())
    data = check()
    print("FirstRecall", data["files"], data["lines"], data["alerts"], data["censored"])
    print({k: r["checks"] for k, r in data["all"]["policies"].items()})


if __name__ == "__main__":
    main()
