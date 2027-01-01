"""Check cold-start timing, every watch, and process order in eight offline runs."""

import json

from . import lantern_flash_start_run as lab
from .lantern_flash_trial import ROOT, base, canonical, exact, load, need

FILE = ROOT / "results/measured/lantern-flash-start.json"
PIN = "aee6b24973e3235c270e7603e5f300023c867e319bae6bd1f71f5a01a35a38ae"


def read():
    raw = FILE.read_bytes()
    need(base.digest(raw) == PIN)
    data = json.loads(raw)
    exact(canonical(data) == raw, True)
    return data


def compare(data):
    exact(data["sources"], lab.sources())
    original = load(True)
    result = {"separate": [], "shared": []}
    last = 0
    for key, obs in zip(lab.ORDER, data["rounds"], strict=True):
        exact(obs["variant"], getattr(lab, key).__name__)
        exact(obs["version"], lab.separate.versions())
        start = obs["start"]
        end = obs["stop"]
        need(last <= start < obs["opened"] < end)
        last = obs["opened"]
        rows = iter(obs["log"])
        times = {}

        def consume(op, rows=rows, end=end, times=times):
            nonlocal last
            tag, a, payload, b = next(rows)
            exact(tag, op)
            need(last <= a < b < end)
            last = b
            times[op] = times.get(op, 0) + b - a
            return payload

        exact(consume("init"), {"seq": 1, "active": 96})
        exact(consume("pending"), {"seq": 1, "ready": []})
        first = last
        times.clear()
        for row in original["rows"]:
            msg = row["notice"][1]
            if not msg:
                continue
            seq = msg["seq"]
            exact(consume("accept"), {"seq": seq, "status": "stored"})
            ready = consume("pending")
            exact(ready["seq"], seq)

            def targets(rows):
                return [(p["slot"], p["sku"], p["sample_krw"]) for p in rows]

            exact(targets(ready["ready"]), targets(row["host"][1]["ready"]))
            if not ready["ready"]:
                continue
            exact(len({p["use_before_ms"] for p in ready["ready"]}), 1)
            exact(consume("ack"), {"seq": seq, "removed": len(ready["ready"])})
        need(next(rows, None) is None)
        result[key].append(
            [
                round(n / 1e6, 3)
                for n in (
                    first - start,
                    times["accept"] + times["pending"],
                    last - first,
                    end - last,
                    end - start,
                )
            ]
        )
        last = end
    return result


if __name__ == "__main__":
    print(compare(read()))
