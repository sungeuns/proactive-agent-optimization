"""Reconcile SQL statement counts, opening costs and cancellation of a due job."""

import json
from pathlib import Path

from . import catch_renew_reopen_idle as old

ROOT, need, sha, encode = old.ROOT, old.need, old.sha, old.encode
OUT = old.OUT.with_name("catch-renew-reopen-version.json")
TRIAL = "854d18e4ad915568c98c698a6e5fae908ad9872cf62f7310f04579a5010cc49d"
PIN = "486060f76b32ce2de8529e0e9e219607a6a82ebfb665e93e2dcda60dfcd81673"


def inputs():
    files = (
        "examples/renew-reopen/wait_changed.py",
        "research/catch-renew-reopen-version-plan.ko.md",
        "optional/catch_renew_reopen_version_live.py",
        "optional/catch_renew_reopen_version_run.sh",
    )
    return {
        **{n: v for n, v in old.sources().items() if "idle" not in n},
        **{n: sha((ROOT / n).read_bytes()) for n in files},
    }


def capture(folder):
    raw = (Path(folder) / "trial.json").read_bytes()
    need(sha(raw) == TRIAL)
    trial = json.loads(raw)
    for i, c in enumerate(trial["cases"]):
        need(encode(c) == (Path(folder) / f"{i}.json").read_bytes())
    return {"inputs": inputs(), "main": trial}


def analyze(d):
    need(d["app"] == sha(old.build.package()))
    scenes = old.SCENES + old.SCENES[::-1]
    last = 0
    rows = []
    for i, (c, s) in enumerate(zip(d["cases"], scenes, strict=True)):
        t = c["cut"] - 930
        need(c["scene"] == s and t > last)
        need(
            c["rows"]
            == [
                [
                    j,
                    t - 4000 + 1000 * j,
                    n,
                    4000,
                    True,
                    c["cut"] if j == 3 else t + 20000,
                ]
                for j, n in enumerate([95000, 100000, 96000], 1)
            ]
        )
        order = old.MODES[i % 4 :] + old.MODES[: i % 4]
        need(
            tuple(c["results"]) == order
            and tuple(c["events"]) == (() if s == "quiet" else order)
        )
        prev = c["cut"]
        for m, x in c["results"].items():
            # Both blocking strategies receive a dedicated wake-up in this study.
            verify_mode = "wake" if m == "wait" else m
            a = {
                "scene": s,
                "cut": c["cut"],
                "events": {verify_mode: c["events"].get(m, {})},
            }
            prev, ref, expected, woken = old.event_at(a, verify_mode, prev)
            active = int(expected in ("ask", "skip"))
            need((x["reads"], x["updates"]) == (1 + active, active))
            need(x["status"] == expected and x["inbox"] == "empty")
            need(
                all(type(x[k]) is int for k in ("opens", "sql", "cpu", "begin", "end"))
            )
            duration = x["end"] - x["begin"]
            need(
                0 < x["cpu"] <= (duration + 1) * 1000000
                and c["cut"] <= x["begin"] < ref <= x["end"]
            )
            if expected != "closed":
                need(x["end"] < c["cut"] + 5000)
            if woken:
                need(c["events"][m]["wake"] <= x["end"])
            if m == "wake":
                need(
                    x["opens"]
                    == {"closed": 4, "ask": 7, "skip": 7, "revoked": 5}[expected]
                )
                checks = x["sql"] - 4 * (x["opens"] - 1) - 2 - active
                need(0 < checks <= duration // 85 + 2)
            else:
                need(x["sql"] == 4 * x["opens"] + active)
                original = {k: v for k, v in x.items() if k != "sql"}
                old.observation(
                    {**c, "results": {m: original}}, i, m, ref, expected, woken
                )
            last = max(last, x["end"], prev)
            rows.append(
                {"mode": m, "scene": s, "rep": i // 6, "latency": x["end"] - ref, **x}
            )
    return rows


def totals(rows):
    return {
        m: {
            k: sum(x[k] for x in rows if x["mode"] == m)
            for k in ("opens", "cpu", "sql", "reads", "updates")
        }
        for m in old.MODES
    }


def verified():
    blob = OUT.read_bytes()
    need(sha(blob) == PIN)
    data = json.loads(blob)
    need(inputs() == data["inputs"] and sha(encode(data["main"])) == TRIAL)
    return analyze(data["main"])


if __name__ == "__main__":
    print(totals(verified()))
