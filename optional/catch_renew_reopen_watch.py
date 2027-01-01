"""Reconstruct six renewal strategies from the two offline MCP desktop runs."""

import json
import re
from pathlib import Path

from . import catch_renew_cutoff as prior

ROOT, need, sha, ordered = prior.ROOT, prior.need, prior.sha, prior.ordered
OUT = prior.OUT.with_name("catch-renew-reopen-watch.json")
PIN = "53269ae8bb2e71b9555f60d6ea320a20b2b54d7e9f9e33adf67decbae0c192e2"
RUNS = ("run-L8NcWW64", "run-ELSBNix0")
TRIALS = (
    "72ff9cd8ca37e5643a747bc52cb14827264300572157cd7bd4270d18d169dae6",
    "7b44bf18790d31d1e242241da9acc40f158461b31136863e6c4787d920843bed",
)
TIMES = {
    "front": (0, 800),
    "mid": (0, 1650),
    "back": (0, 3300),
    "two": (1650, 3300),
    "poll": range(0, 5000, 100),
    "listen": (),
}
MODES = tuple(TIMES)
SCENES = {
    "short": (-120, 1500),
    "middle": (1500, 3100),
    "tail": (3100, 4750),
    "long": (-120, 5000),
    "missing": (None, None),
    "higher": (1500, 4750),
    "revoked": (1500, 4750),
}


def sources():
    files = (
        "tools/offerwatch_renew_reopen.py",
        "tools/offerwatch_renew_reopen_watch.py",
        "optional/catch_renew_reopen_watch_live.py",
        "optional/catch_renew_reopen_watch_run.sh",
        "research/catch-renew-reopen-watch-plan.ko.md",
    )
    return {**prior.sources(), **{f: sha((ROOT / f).read_bytes()) for f in files}}


def capture(folders):
    trials = []
    for folder, digest in zip(folders, TRIALS, strict=True):
        raw = (Path(folder) / "trial.json").read_bytes()
        need(sha(raw) == digest)
        d = json.loads(raw)
        for c in d["cases"]:
            need(
                (Path(folder) / (c["scene"] + ".json")).read_bytes()
                == json.dumps(c).encode()
            )
        trials.append(d)
    record = {"inputs": sources(), "main": trials}
    audit(record)
    return record


def opportunity(c):
    scene, cut = c["scene"], c["cut"]
    start, limit = SCENES[scene]
    t = c["initial"][0][1] + 3000
    need(
        c["initial"]
        == [
            [i, t - 4000 + i * 1000, u, 4000, True, t + 20000 if i < 3 else cut]
            for i, u in enumerate((95000, 100000, 96000), 1)
        ]
    )
    ordered([t, cut - 600, c["begin"], cut - 121, cut + 5000, c["end"]])
    need(("revoked" in c) == (scene == "revoked"))
    need(c["updates"] == int(scene not in ("missing", "revoked")))
    if start is None:
        need("new" not in c and "at" not in c)
        return False
    row = c["new"]
    ordered([cut + start, row[1], c["at"], cut + limit - 1])
    need(row == [4, row[1], 96000, 4000 + (scene == "higher"), True, cut + limit])
    if "revoked" in c:
        ordered([cut + 850, c["revoked"], row[1]])
    return (
        "revoked" not in c
        and row[4]
        and row[2] + row[3] <= 100000
        and max(cut, c["at"]) + 1000 < min(row[-1], cut + 5000)
    )


def decision(c, x):
    mode, reads, cut = x["mode"], x["reads"], c["cut"]
    schedule = TIMES[mode]
    if mode == "listen":
        need(len(reads) == c["count"] == 1 + int(c["updates"] and c["at"] > cut))
    else:
        need(len(reads) <= len(schedule))
    last = cut
    for i, (before, revision, after) in enumerate(reads):
        ordered([last, before, after, c.get("revoked", cut + 5000)])
        if schedule:
            need(before >= cut + schedule[i])
        if revision == 4:
            need(i == len(reads) - 1 and "new" in c and before >= c["at"])
            if c["new"][-1] <= before:
                return "hold"
            return "ask" if c["new"][2] + c["new"][3] <= 100000 else "skip"
        need(revision == 3 and ("new" not in c or after <= c["new"][1]))
        last = after
    if schedule and len(reads) == len(schedule):
        return "exhausted"
    if "revoked" in c:
        need(not schedule or cut + schedule[len(reads)] >= c["revoked"])
        return "revoked"
    need(not schedule and "new" not in c)
    return None


def score(c, x, rep):
    expected = opportunity(c)
    cut = c["cut"]
    stop = decision(c, x)
    need(x.get("stop") == stop and x["after"] == "empty")
    frames = x["frames"]
    need(frames and all(ts for _, ts in frames))
    stamps = [t for _, ts in frames for t in ts]
    ordered(stamps)
    need(len(stamps) == len(set(stamps)) and prior.span(stamps)[3] <= 150)
    ordered([cut - 600, stamps[0], c["begin"], cut + 5000, stamps[-1], c["end"]])
    # A single thread reads and then samples. No screen mark can occur
    # inside a body read. A scheduled visit runs on the next pass.
    for i, (before, _, after) in enumerate(x["reads"]):
        need(not any(before < t < after for t in stamps))
        if x["mode"] != "listen":
            due = cut + TIMES[x["mode"]][i]
            need(sum(due <= t < before for t in stamps) <= 1)
    wrong = any(
        label != "blank"
        and (
            label != "expected"
            or not expected
            or ts[0] < max(cut, c["at"])
            or ts[-1] >= c["new"][-1]
        )
        for label, ts in frames
    )
    hit = False
    ms = None
    if stop == "ask":
        need([label for label, ts in frames] == ["blank", "expected", "blank"])
        shown = frames[1][1]
        until = c["new"][-1]
        need(
            x["card"]
            == {
                "status": "ready",
                "revision": 4,
                "sku": "CL-101",
                "currency": "KRW",
                "total": 100000,
                "until": until,
            }
        )
        ordered(
            [
                c["at"],
                x["reads"][-1][-1],
                x["send"],
                shown[0],
                shown[-1],
                x["close"],
                frames[2][1][0],
                x["done"],
                min(until, cut + 5000) - 1,
            ]
        )
        need(x["proof"] == [4, *prior.span(shown)] and x["ack"] == "confirmed")
        hit = bool(expected and not wrong and prior.enough(shown))
        need(hit and not prior.enough(shown[:-1]))
        ms = x["done"] - cut
    else:
        need(len(frames) == 1 and frames[0][0] == "blank")
        need(not {"send", "card", "ack", "close", "done", "proof"}.intersection(x))
    return {
        "rep": rep,
        "mode": x["mode"],
        "scene": c["scene"],
        "expected": expected,
        "hit": hit,
        "wrong": wrong,
        "reads": len(x["reads"]),
        "samples": len(stamps),
        "ms": ms,
    }


def audit(record):
    need(
        set(record) == {"main", "inputs"}
        and record["inputs"] == sources()
        and len(record["main"]) == 2
    )
    app = sha(prior.build.package())
    template = record["main"][0]["templates"][0]
    need(sorted(template.values()) == ["blank", "expected", "item", "old", "wrong"])
    need(all(re.fullmatch("[0-9a-f]{64}", k) for k in template))
    rows = []
    for rep, d in enumerate(record["main"]):
        # Separate desktops ran partly in parallel. Order is local to a run.
        last = 0
        need(sha(json.dumps(d).encode()) == TRIALS[rep])
        need(d["rep"] == rep and d["app"] == app and d["templates"] == [template] * 6)
        need(len(d["cases"]) == 7)
        for j, c in enumerate(d["cases"]):
            need(
                c["scene"] == tuple(SCENES)[:: (-1 if rep else 1)][j]
                and len(c["lanes"]) == 6
            )
            need(last < c["initial"][0][1] + 3000)
            last = c["end"]
            rounds = []
            for i, x in enumerate(c["lanes"]):
                need(x["mode"] == MODES[(j + 3 * rep + i) % 6])
                rows.append(score(c, x, rep))
                rounds.append([t for _, ts in x["frames"] for t in ts])
            ordered([t for scan in zip(*rounds, strict=True) for t in scan])
    return rows


def totals(rows):
    return {
        m: {
            k: sum(r[k] for r in rows if r["mode"] == m)
            for k in ("expected", "hit", "wrong", "reads", "samples")
        }
        for m in MODES
    }


def verified():
    raw = OUT.read_bytes()
    need(sha(raw) == PIN)
    return audit(json.loads(raw))


if __name__ == "__main__":
    print(totals(verified()))
