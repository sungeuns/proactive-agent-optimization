"""Offline checks of six isolated WooCommerce stores and their sampled displays."""

import argparse
import json
import re
from itertools import chain, combinations, pairwise
from pathlib import Path

from . import catch_renew_reopen as base
from . import catch_renew_reopen_plus_app as receiver
from . import catch_renew_sentry_app as seller

ROOT, need, sha = base.ROOT, base.need, base.sha
OUT = base.OUT.with_name("catch-renew-reopen-retry.json")
PIN = "f8dcea325934f96b9ca848184dc49df6d3e9370ec1a1a31db94d9c1588f52222"
INITIAL = "f1b7ce5c737b6917460f322d3dff5c81b3385c467aa3e0277f497b890afa084c"
FIRST = {"front": (0, 800), "middle": (0, 1650), "back": (0, 2800)}
SECOND = {
    "pair": (800, 3250),
    "spend": (1200, 3250),
    "close": (300, 1650),
    "wide": (300, 3250),
}
MAIN = {
    "early": 150,
    "short": 350,
    "overdue": 1150,
    "later": 2070,
    "tail": 3100,
    "missing": None,
    "silent": 1150,
    "repeat": 1150,
    "revoked": 1150,
}
EXTRA = {"brief": 70, "gap": 1470}
BEST = {"best": (450, 3250)}
ENDS = {"short": 2450, "brief": 1700, "gap": 3100}
VERSIONS = {
    "wordpress": "7.2",
    "woocommerce": "11.4.1",
    "php": "8.5.4",
    "database": "11.8.6",
    "timezone": "Asia/Seoul",
    "db_schema": "11.4.1",
}


def sources():
    names = (
        *seller.FILES,
        "optional/catch_renew_sentry_app.py",
        "optional/catch_renew_reopen_plus_app.py",
        "optional/catch_renew_reopen_retry_live.py",
        "optional/catch_renew_reopen_retry_run.sh",
        "optional/catch_renew_reopen_retry_best_run.sh",
        "optional/catch_renew_reopen_retry_best_live.py",
        "research/catch-renew-reopen-retry-best-plan.ko.md",
        "research/catch-renew-reopen-retry-plan.ko.md",
        "research/catch-renew-reopen-retry-shift-plan.ko.md",
    )
    return {
        **base.sources(),
        **{name: sha((ROOT / name).read_bytes()) for name in names},
    }


def capture(folders):
    trials = []
    for folder in folders:
        raw = (Path(folder) / "trial.json").read_bytes()
        trial = json.loads(raw)
        need(raw == json.dumps(trial).encode())
        for c in trial["cases"]:
            need(c["scene"] in MAIN or c["scene"] in EXTRA)
            need(
                (Path(folder) / (c["scene"] + ".json")).read_bytes()
                == json.dumps(c).encode()
            )
        trials.append(trial)
    return trials


def calibration(templates, n, revision, seen):
    need(len(templates) == n)
    for mapping in templates:
        need(sorted(mapping.values()) == ["blank", "expected", "item", "old", "wrong"])
        for digest, label in mapping.items():
            need(re.fullmatch("[a-f0-9]{64}", digest))
            key = (
                ("expected", revision - 1)
                if label == "old"
                else (label, 0 if label == "blank" else revision)
            )
            need(seen.setdefault(key, digest) == digest)
    need(len(set(seen.values())) == len(seen))


def evidence(c, head, prefix, previous, shift):
    cut, scene = c["cut"], c["scene"]
    end = cut + ENDS.get(scene, 5000)
    delay = (MAIN | EXTRA)[scene]
    fields = {
        "scene",
        "head",
        "templates",
        "steps",
        "lanes",
        "pages",
        "cut",
        "start",
        "stop",
        "truth",
        "final",
    }
    if delay is not None:
        fields.add("published")
        need(cut + delay <= c["published"] < cut + delay + 150)
    if scene == "silent":
        fields.add("miss")
    need(set(c) == fields)
    states = base.path(scene)
    need(c["head"] == head and len(c["steps"]) == len(states))
    rows = []
    for n, ((edit, row), (unit, fee, ok)) in enumerate(
        zip(c["steps"], states, strict=True), 1
    ):
        t = row[1]
        need(type(t) is int and type(edit) is int and previous < edit <= t <= cut - 940)
        previous = t
        deadline = {3: cut, 4: end}.get(n, t + 30000)
        need(row == [head + n, t, unit, fee, ok, deadline] and row[4] is ok)
        # The archive retains the adjusted lab deadlines; the original merchant
        # export retained its own 30s validity for each actual observation.
        prefix += f"PocketLab,CL-101,63122,{head + n},{t},{unit},{fee},{int(ok)},{t + 30000}\n"
        rows.append(row)
    need(c["final"] == prefix)
    if scene == "silent":
        need(previous < c["miss"] <= cut - 940)
    need(
        cut - 940 <= c["start"] < cut and cut + 5000 <= c["stop"] <= c["truth"]["begin"]
    )
    state = (96000, 4001, True) if scene == "silent" else states[-1]
    total = base.cart(c["truth"], state)
    eligible = (
        scene != "revoked"
        and len(rows) == 4
        and total == base.CAP
        and any(ok and u + f > base.CAP for u, f, ok in states[:-1])
    )
    need(eligible == (scene not in ("revoked", "silent", "repeat", "missing")))
    profiles = ("marked",) if shift else ("html", "text", "marked")
    pages = {kind: base.document(rows[:3], kind) for kind in profiles}
    if any("decision" in x for x in c["lanes"]):
        pages["fresh"] = base.document(rows[-1:], "html")
    need(pages == c["pages"])
    return rows, prefix, state, eligible


def checks(c, x, schedule):
    cut, head, scene = c["cut"], c["head"], c["scene"]
    need(x["crash"] == -9 and cut - 940 <= x["defer"] < x["restart"] <= c["start"])
    need(x["boot"] == ("revoked" if scene == "revoked" else "wait"))
    reads = x["reads"]
    if scene == "revoked":
        need(not reads and "mcp" not in x)
        return False
    if schedule is None:
        count = 1 + int("published" in c)
        need(x["mcp"] == [count, count - 1] and len(reads) == count)
        schedule = (0, c.get("published", cut) - cut)
    else:
        need("mcp" not in x)
        need(1 <= len(reads) <= 2)
        if len(reads) == 1:
            need(reads[0][1] == head + 4)
    previous = cut
    for index, (start, rev, finish) in enumerate(reads):
        need(previous <= start <= finish < c["stop"])
        target = cut + schedule[index]
        need(target <= start < target + 250)
        if "published" in c and start >= c["published"]:
            need(rev == head + 4 and index == len(reads) - 1)
        else:
            need(rev == head + 3 and finish <= c.get("published", c["stop"]))
        previous = finish
    return reads[-1][1] == head + 4


def score(c, x, rep, shift, rows, state, eligible):
    scene, cut, mode = c["scene"], c["cut"], x["mode"]
    required = {
        "mode",
        "reads",
        "defer",
        "crash",
        "boot",
        "restart",
        "queue",
        "after",
        "frames",
    }
    schedule = (SECOND | BEST if shift else FIRST).get(mode)
    if schedule is None and scene != "revoked":
        required.add("mcp")
    end = cut + ENDS.get(scene, 5000)
    fresh = checks(c, x, schedule)
    request = ready = False
    if fresh:
        required.update(("decision", "decided"))
        need(x["reads"][-1][2] <= x["decided"] < c["stop"])
        if x["decided"] + 1000 >= end:
            decision = "hold"
        elif mode == "html":
            decision = "incomplete"
        else:
            decision = base.decide({row[0]: row for row in rows})
        need(x["decision"] == decision)
        request = decision == "ask"
    if request:
        required.update(("guest", "quote", "quoted"))
        g = x["guest"]
        need(x["decided"] <= g["begin"] and g["finish"] <= x["quoted"] < c["stop"])
        total = base.cart(g, state)
        ready = total == base.CAP and x["quoted"] + 1000 < end
        need(
            x["quote"] == ("ready" if ready else "skip" if total > base.CAP else "hold")
        )
    frames = x["frames"]
    need(all(ts for _, ts in frames))
    need(
        [name for name, _ in frames]
        == (["blank", "expected", "blank"] if ready else ["blank"])
    )
    stamps = [t for _, times in frames for t in times]
    need(
        all(type(t) is int for t in stamps) and all(a < b for a, b in pairwise(stamps))
    )
    need(
        x["restart"]
        <= stamps[0]
        <= c["start"]
        < cut
        <= c["stop"]
        <= stamps[-1]
        <= c["truth"]["begin"]
    )
    elapsed = None
    visible = 0
    if ready:
        required.update(("claim", "card", "send", "close", "done", "ack"))
        need(x["claim"] == "claimed")
        rev = rows[-1][0]
        need(
            x["card"]
            == {
                "status": "ready",
                "revision": rev,
                "sku": "CL-101",
                "total": base.CAP,
                "currency": "KRW",
                "until": end,
            }
        )
        ts = frames[1][1]
        need(
            x["quoted"]
            <= x["send"]
            <= ts[0]
            < ts[-1]
            <= x["close"]
            <= frames[2][1][0]
            <= x["done"]
            < end
        )
        gap = max(b - a for a, b in pairwise(ts))
        visible = ts[-1] - ts[0]
        if visible >= 1000 and gap <= 150:
            required.update(("proof", "duplicate"))
            need(x["ack"] == "confirmed" and x["duplicate"] == "empty")
            need(x["proof"] == [rev, ts[0], ts[-1], len(ts), gap])
            elapsed = x["done"] - cut
        else:
            need(x["ack"] == "insufficient")
    need(x["queue"] == [0, 0, 0] and x["after"] == "empty" and set(x) == required)
    return {
        "rep": rep,
        "shift": shift,
        "scene": scene,
        "mode": mode,
        "eligible": int(eligible),
        "hit": int(elapsed is not None and eligible),
        "wrong": int(ready and not eligible),
        "insufficient": int(ready and elapsed is None),
        "visible": visible,
        "reads": len(x["reads"]),
        "carts": int(request),
        "samples": len(stamps),
        "ms": elapsed,
    }


def audit(record):
    need(set(record) == {"inputs", "trials", "original", "raw"})
    need(record["inputs"] == sources() and sha(record["original"].encode()) == INITIAL)
    need(len(record["trials"]) == len(record["raw"]) == 6)
    app, server = sha(receiver.package()), sha(seller.package())
    results = []
    seen = {}
    for i, d in enumerate(record["trials"]):
        rep, shift = i % 2, i >= 2
        need(set(d) == {"rep", "app", "server", "versions", "initial", "cases", "end"})
        need(d["rep"] == rep and d["app"] == app and d["server"] == server)
        need(
            d["versions"] == VERSIONS
            and d["initial"] == [1, 1, 0]
            and d["end"] == [0, 0, 0]
        )
        scenes = tuple(MAIN | EXTRA if shift else MAIN)
        modes = (*SECOND, "marked") if shift else (*FIRST, "html", "text", "marked")
        if i >= 4:
            scenes = tuple(
                s for s in scenes if s not in ("repeat", "missing", "revoked")
            )
            modes = ("best", "marked")
        need(tuple(c["scene"] for c in d["cases"]) == scenes[:: (-1 if rep else 1)])
        head, prefix, previous = 0, base.HEADER, 0
        for index, c in enumerate(d["cases"]):
            rows, prefix, state, ok = evidence(c, head, prefix, previous, shift)
            calibration(c["templates"], len(modes), head + 4, seen)
            need(len(c["lanes"]) == len(modes))
            clocks = []
            for j, x in enumerate(c["lanes"]):
                need(x["mode"] == modes[(index + rep * 3 + j) % len(modes)])
                results.append(
                    {**score(c, x, rep, shift, rows, state, ok), "tuned": i >= 4}
                )
                clocks.append([t for _, ts in x["frames"] for t in ts])
            ordered = chain.from_iterable(zip(*clocks, strict=True))
            need(all(a <= b for a, b in pairwise(ordered)))
            head += len(rows)
            previous = c["truth"]["finish"]
        need(record["raw"][i] == base.raw_hashes(d))
    return results


def totals(rows):
    groups = {}
    for row in rows:
        stage = (
            "extra" if row["scene"] in EXTRA else "shift" if row["shift"] else "base"
        )
        if row["tuned"]:
            stage = "tuned"
        result = groups.setdefault(stage, {}).setdefault(row["mode"], {})
        for k in (
            "eligible",
            "hit",
            "wrong",
            "insufficient",
            "reads",
            "carts",
            "samples",
        ):
            result[k] = result.get(k, 0) + row[k]
    return groups


def ceiling(trials, *, extra, attempts):
    """Best common schedule in hindsight, assuming zero cart and processing cost.

    The open end leaves >1s for screen verification. An optimal visit can be
    moved to the last release time among the intervals it hits. No need to
    enumerate every millisecond or assume a particular shopping agent's speed.
    """
    need(attempts in (1, 2, 3))
    windows = [
        (c["published"] - c["cut"], ENDS.get(c["scene"], 5000) - 1000)
        for trial in trials[2:4]
        for c in trial["cases"]
        if c["scene"] in ("early", "short", "overdue", "later", "tail")
        or (extra and c["scene"] in EXTRA)
    ]
    starts = sorted({a for a, _ in windows})
    return max(
        sum(any(a <= t < b for t in visits) for a, b in windows)
        for visits in combinations(starts, attempts)
    )


def verified():
    data = OUT.read_bytes()
    need(sha(data) == PIN)
    return audit(json.loads(data))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--compare",
        nargs=6,
        type=Path,
        metavar=("FIRST", "SECOND", "SHIFT0", "SHIFT1", "BEST0", "BEST1"),
    )
    args = parser.parse_args()
    rows = verified()
    trials = json.loads(OUT.read_bytes())["trials"]
    if args.compare:
        need(capture(args.compare) == trials)
    print(json.dumps(totals(rows), indent=2))
    for extra in (False, True):
        print(
            "Fixed, in hindsight, zero processing cost",
            "all" if extra else "main",
            [ceiling(trials, extra=extra, attempts=n) for n in (1, 2, 3)],
        )


if __name__ == "__main__":
    main()
