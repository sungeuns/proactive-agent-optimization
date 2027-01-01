"""Stress the strong hourly result on a fixed calendar with independent phases."""

import argparse
import json

from . import surprise_history as h

REPORT = h.REPORT.with_name("surprise-history-phases.json")


def compare(data):
    src, days = h.read("2024-06")
    h.require(src == data["source"]["2024-06"])
    panel = [h.intervals(w, 1)[1] for day in days for w in day]
    total = src["days"] * src["enrolled_products"]
    out = {}
    for period in (86400, 21600, 3600, 900):
        for phase in range(0, period, period // 12):
            obs = [0, 0, 0, 0]
            for spans in panel:
                t = h.fixed(spans, period, phase)
                h.add(obs, spans, t, h.polls(period, phase, t))
            obs[3] += (total - len(panel)) * h.polls(period, phase, h.DAY)
            out.setdefault(str(period), []).append([phase, *obs])
    return out


def verify(rows, data):
    h.require(set(rows) == {"86400", "21600", "3600", "900"})
    trial = data["findings"]["2024-06_1"]
    for code, values in rows.items():
        k = int(code)
        h.require([r[0] for r in values] == list(range(0, k, k // 12)))
        for phase, quick, first, day, queries in values:
            h.require(0 <= quick <= first <= day <= trial["summary"]["eligible"])
            h.require(day <= queries <= trial["summary"]["watches"] * (h.DAY // k))
            if phase == data["phases"]["1"].get(code):
                h.require(
                    [quick, first, day, queries]
                    == trial["policies"]["every_" + code][:4]
                )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    full = h.verify(json.loads(h.REPORT.read_bytes()))
    if args.measure:
        new = compare(full)
        verify(new, full)
        if REPORT.exists():
            h.require(json.loads(REPORT.read_bytes()) == new)
        else:
            with REPORT.open("x") as stream:
                json.dump(new, stream, indent=2)
                stream.write("\n")
    verify(json.loads(REPORT.read_bytes()), full)
