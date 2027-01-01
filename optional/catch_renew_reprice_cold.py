"""Recheck paired display observations without starting any desktop services."""

import json
import re
import sys
from collections import Counter
from hashlib import sha256
from statistics import median

from . import catch_renew_reprice_cold_live as lab

RAW = lab.ROOT / "results/measured/catch-renew-reprice-cold-raw.json"
OUT = RAW.with_name("catch-renew-reprice-cold.json")
PIN = "0d14a37d1c93aacfb645890b4ebf6ea048c4e32a73b2070ed3949762f1ec5711"
MS = 10**6


def need(ok):
    if not ok:
        raise ValueError("Inconsistent cold display evidence")


def read():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    contents = json.loads(raw)
    # Keep the actual measurement code. The current launcher uses the same two
    # dictionaries written as literals after a formatter pass.
    live = "optional/catch_renew_reprice_cold_live.py"
    snapshot = json.loads(
        RAW.with_name("catch-renew-reprice-cold-source.json").read_bytes()
    )
    need(list(snapshot) == [live])
    sources = lab.sources()
    need(
        sources[live]
        == "48ec1240a3bf06cfdb697e1bee5c0fea17d299ba0a80e364073547dbcc0dcef9"
    )
    sources[live] = sha256(snapshot[live].encode()).hexdigest()
    need(contents["sources"] == sources)
    templates = json.loads(
        RAW.with_name("catch-renew-reprice-first.json").read_bytes()
    )["shop"]["templates"]
    need(templates[lab.BLANK] == "blank" and templates[lab.TARGET] == "RP-01")
    return contents["data"]


def display(frames, call):
    _, sent, _, _, _ = call
    begin = previous = last = duration = 0
    first = clear = None
    episodes = 0
    unknown = False
    need(len(frames) == 170)
    for i, (at, mark, done) in enumerate(frames):
        need(type(at) is type(done) is int and max(last, i * 25 * MS) <= at <= done)
        need(
            (type(mark) is int and mark in (0, 1))
            or (
                isinstance(mark, str)
                and re.fullmatch("[a-f0-9]{64}", mark)
                and mark not in (lab.TARGET, lab.BLANK)
            )
        )
        unknown |= (
            isinstance(mark, str) or at - previous > 150 * MS or done - at > 150 * MS
        )
        if mark == 1:
            need(at >= sent and call[3] is not None)
            if not begin:
                begin = at
                episodes += 1
            if first is None:
                first = at
            duration = max(duration, at - begin)
        else:
            if begin and mark == 0:
                clear = done
            begin = 0
        previous = at
        last = done
    if unknown:
        status = "unknown"
    elif not episodes:
        status = "absent"
    elif episodes > 1:
        status = "duplicate"
    elif clear is None or clear >= 4000 * MS:
        status = "late"
    elif duration < 1000 * MS:
        status = "short"
    else:
        status = "shown"
    return {
        "outcome": status,
        "visibleMs": duration // MS,
        "renderMs": (first - sent) // MS if first is not None else None,
        "clearedMs": clear // MS if clear is not None else None,
    }


def recap(rows):
    visible = [
        row["renderMs"]
        for row in rows
        if row["renderMs"] is not None and row["outcome"] != "unknown"
    ]
    return {
        "n": len(rows),
        "outcomes": dict(Counter(r["outcome"] for r in rows)),
        "measured": len(visible),
        "medianRenderMs": median(visible) if visible else None,
    }


def audit(data):
    need(
        data["blank"] == lab.BLANK
        and data["target"] == lab.TARGET
        and len(data["runs"]) == 16
    )
    records = []
    last = 0
    for idx, run in enumerate(data["runs"]):
        batch, repeat = divmod(idx, 2)
        delay = (300, 1100)[batch % 2]
        need(run["start"] > last and run["delay"] == delay)
        need(len(run["calls"]) == 4 and all(len(frame) == 4 for frame in run["frames"]))
        for lane, call in enumerate(run["calls"]):
            dynamic, sent, timeout, ref, done = call
            need(dynamic is bool((batch // 2 + lane + repeat) % 2))
            need(
                type(sent) is type(timeout) is type(done) is int
                and delay * MS <= sent <= done
            )
            expected = (3680 * MS - sent) // MS if dynamic else 1190
            need(timeout == expected)
            need((type(ref) is int and ref > 0) if expected > 0 else ref is None)
            frames = [f[lane] for f in run["frames"]]
            records.append(
                {
                    "device": batch * 4 + lane,
                    "trial": "second" if repeat else "first",
                    "delayMs": delay,
                    "method": "remaining" if dynamic else "fixed",
                    "sentMs": sent // MS,
                    "timeoutMs": timeout,
                    **display(frames, call),
                }
            )
            last = max(last, run["start"] + max(done, frames[-1][2]))
    groups = {}
    for trial in ("first", "second"):
        groups[trial] = {}
        for method in ("fixed", "remaining"):
            rows = [r for r in records if r["trial"] == trial and r["method"] == method]
            groups[trial][method] = {
                **recap(rows),
                "delays": {
                    str(d): recap([r for r in rows if r["delayMs"] == d])
                    for d in (300, 1100)
                },
            }
    return {"source": PIN, "groups": groups, "rows": records}


def main():
    result = audit(read())
    raw = (json.dumps(result, indent=2) + "\n").encode()
    if sys.argv[1:] == ["--write"]:
        OUT.write_bytes(raw)
    need(OUT.read_bytes() == raw)
    print(
        "cold display",
        {
            k: {m: v["outcomes"] for m, v in g.items()}
            for k, g in result["groups"].items()
        },
    )


if __name__ == "__main__":
    main()
