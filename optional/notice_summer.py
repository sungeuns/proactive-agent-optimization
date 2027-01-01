"""Freeze the original lookup and repeat the disclosure comparison in three unused months."""

import argparse
import json
from calendar import monthrange
from concurrent.futures import ProcessPoolExecutor

from optional import notice_history as h
from optional.url_history import PINS

FILE = h.RESULT.with_name("notice-summer.json")
PERIODS = ("2026-06", "2026-07", "2026-08")


def replay(month):
    days = monthrange(*map(int, month.split("-")))[1]
    missing = []

    def stream():
        for day, book in enumerate(h.lab.daily(month, PINS[month], days), 1):
            if not book:
                missing.append(day)
            yield book

    data = h.replay(stream(), h.lookup(), 1)
    return {**data, "sha256": PINS[month], "empty_days": missing}


def summary(raw, group, kind):
    c = h.combined(raw, kind, group)
    pub = sum(raw[k]["events"]["items"] for k in group)
    shop, high = [h.score(c, x) for x in ("shop", "higher")]
    return {
        "n": c["n"],
        "unknown": c["unknown"],
        "valid": c["valid"],
        "lost": [shop["lost"], high["lost"]],
        "raw": [shop["raw"], high["raw"]],
        "batch": [shop["sent"], high["sent"]],
        "cost": [
            [h.volume(c, pub, 16, x, common) for x in ("shop", "higher")]
            for common in [0, 1]
        ],
    }


def packet(data):
    h.require(set(data) == set(PERIODS))
    for k in PERIODS:
        h.require(data[k]["sha256"] == PINS[k])
        for kind in ("triple5", "triple10"):
            c = data[k]["panels"][kind]["all"]
            h.require(c["n"] == c["valid"] + c["unknown"] + c["wrong"])
            h.require(h.score(c, "higher")["wrong_left"] == 0)
    return {
        "months": data,
        "scores": {
            k: {
                kind: summary(data, PERIODS if k == "all" else [k], kind)
                for kind in ("triple10", "triple5")
            }
            for k in (*PERIODS, "all")
        },
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        with ProcessPoolExecutor(max_workers=2) as pool:
            doc = packet(dict(zip(PERIODS, pool.map(replay, PERIODS), strict=True)))
        FILE.write_text(json.dumps(doc, separators=(",", ":")) + "\n")
    else:
        doc = json.loads(FILE.read_bytes())
        h.require(doc == packet(doc["months"]))
    for k, groups in doc["scores"].items():
        for kind, d in groups.items():
            print(
                k,
                kind,
                d["n"],
                d["unknown"],
                [
                    round(a / b, 3)
                    for a, b in (d["lost"], d["raw"], d["batch"], *d["cost"])
                ],
            )
