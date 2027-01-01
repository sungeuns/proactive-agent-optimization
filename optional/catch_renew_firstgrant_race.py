"""Reconcile overlapped attempts and terminal effects from independent processes."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_firstgrant_race_live as live

need = live.need
OUT = live.ROOT / "results/catch-renew-firstgrant-race.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "813bc4d6db7ec92598a97c78707eabd5df71c3fada1bd1b0e5ba963f40f8ce1a"


def verify(info, counts, amount, a, b):
    need(info["counts"] == counts and info["at"] < info["until"])
    need((info["budgetLeft"], info["leftA"], info["leftB"]) == (amount, a, b))


def summarize(data):
    need(data["sources"] == live.sources())
    expected = [
        (i, name) for i in range(8) for name in ("funds", "units", "both", "same")
    ]
    tally = Counter()
    by = {}
    for (i, mode), r in zip(expected, data["rounds"], strict=True):
        need((i, mode) == (r["round"], r["mode"]))
        n = 3 if mode == "both" else 1
        spend = 5000 * n
        cap = 5000 if mode == "funds" else 15000 if mode == "both" else 60000
        quantity = 1 if mode == "units" else 3 if mode == "both" else 12
        rejected = {} if mode == "same" else {"denied": 12 - n}
        for key in ("initial", "again", "take", "use"):
            values = r[key]
            need(len(values) == 12 and all(0 <= a < b for a, b, _ in values))
            need(max(a for a, _, _ in values) < min(b for _, b, _ in values))
            tally.update(waves=1, attempts=12)
            if key in ("take", "use"):
                need(
                    all(
                        v[0] == ("taken" if key == "take" else "used")
                        and type(v[1]) is bool
                        for _, _, v in values
                    )
                )
                for g in range(n):
                    need(sum(v[1] for _, _, v in values[g::n]) == 1)
            else:
                need(all(v in ("held", "denied") for _, _, v in values))
                need(
                    sum(v == "held" for _, _, v in values)
                    == (12 if mode == "same" else n)
                )
        need([v[2] for v in r["initial"]] == [v[2] for v in r["again"]])
        for field, state in (("report", "held"), ("final", "used")):
            verify(
                r[field], rejected | {state: n}, cap - spend, quantity - n, quantity - n
            )
        need(r["report"]["at"] <= r["final"]["at"])
        ms = (
            max(x[1] for x in r["initial"]) - min(x[0] for x in r["initial"])
        ) // 1000000
        by.setdefault(mode, []).append(ms)
        tally.update(rounds=1, held=n, taken=n, used=n)
    for phase, record in zip(
        ["before"] * 4 + ["after"] * 4, data["killed"], strict=True
    ):
        need(phase == record["phase"] and record["exit"] == -9)
        if phase == "before":
            verify(record["before"], {}, 5000, 1, 1)
        else:
            verify(record["before"], {"held": 1}, 0, 0, 0)
        verify(record["retry"], {"held": 1}, 0, 0, 0)
        tally.update(crashes=1, recovered=1)
    return {
        "total": tally,
        "waveMs": by,
        "scope": "Synthetic local database. One live worker group per wave. No WooCommerce sale or remote delivery.",
    }


def frozen():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def check():
    result = summarize(frozen())
    need(result == json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print(json.dumps(check()))
