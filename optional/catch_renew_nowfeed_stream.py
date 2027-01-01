"""Foreground EventSource recovery on a local, accelerated replay of captured totals."""

import json
import subprocess
import time
from pathlib import Path

from . import catch_renew_nowfeed_drop as d
from .catch_renew_nowfeed import CAP, HERE, need, plug, qp

JS = Path(__file__).with_suffix(".cjs")
DATA = d.DATA.with_name("catch-renew-nowfeed-stream.json")
ARMS = ("clean", "live", "fast", "slow")


def sample():
    data = d.frozen()
    d.score(data)
    rev = 0
    out = []
    for r, amount in zip(data["trial"], d.prices(), strict=True):
        if r["published"]:
            rev = r["published"]["rev"]
        out.append({"amount": amount, "rev": rev, "note": r["note"]})
    return out


def capture():
    proc = subprocess.run(
        ["node", str(JS)],
        input=qp.encode(sample()),
        stdout=subprocess.PIPE,
        timeout=110,
        check=True,
    )
    return {
        **json.loads(proc.stdout),
        "source": d.PIN,
        "browser_script": plug.sha(JS.read_bytes()),
    }


def keep():
    raw = qp.encode(capture()) + b"\n"
    path = HERE / ("stream-" + str(time.time_ns()) + ".json")
    with path.open("xb") as f:
        f.write(raw)
    print(path.name, plug.sha(raw))


PIN = "1e3872b0adfa6b88447b0e3df47dc4d688f768180ff4a372aec27f176a838a7e"


def frozen():
    raw = DATA.read_bytes()
    need(plug.sha(raw) == PIN)
    return json.loads(raw)


def score(data):
    from bisect import bisect_right
    from collections import Counter

    rows = sample()
    slots = data["slots"]
    need(
        data["source"] == d.PIN and data["browser_script"] == plug.sha(JS.read_bytes())
    )
    need(len(slots) == len(rows))
    for t, slot in enumerate(slots):
        need(slot >= data["origin"] + 480 * t and (not t or slot > slots[t - 1]))

    def slot(at):
        return bisect_right(slots, at) - 1

    notes = {r["rev"]: t for t, r in enumerate(rows) if r["note"]}
    cuts = list(notes.values())[4::5]
    windows = d.m.windows(d.prices())
    stats = {}
    checks = 0
    for field in ("events", "disconnect", "record"):
        need(all(e["name"] in ARMS for e in data[field]))
    for name in ARMS:
        log = [e for e in data["record"] if e["name"] == name]
        events = [e for e in data["events"] if e["name"] == name]
        ids = [int(e["id"]) for e in events]
        gaps = [e for e in data["disconnect"] if e["name"] == name]
        need(ids == sorted(set(ids)) and len(log) == 1 + len(gaps))
        need(log[0]["last"] == "" and not log[0]["pending"] and log[0]["t"] == -1)
        need(len(gaps) == (0 if name == "clean" else len(cuts)))
        resume = []
        for i, r in enumerate(log[1:]):
            t = cuts[i]
            need(slots[t] <= gaps[i]["at"] <= r["at"] and slot(r["at"]) == r["t"])
            received = [int(e["id"]) for e in events if e["at"] <= gaps[i]["at"]]
            need(received and r["last"] == str(received[-1]))
            pending = (
                [k for k, v in notes.items() if received[-1] < k and v <= r["t"]]
                if name in ("fast", "slow")
                else []
            )
            need(r["pending"] == pending)
            resume.append(r["at"] - slots[t])
        expected = [
            k
            for k, t in notes.items()
            if name != "live"
            or not any(c <= t <= q["t"] for c, q in zip(cuts, log[1:], strict=True))
        ]
        need(ids == expected)
        stat = {
            "gaps": len(gaps),
            "retry": resume,
            "messages": len(ids),
            "resent": sum(len(r["pending"]) for r in log),
            "checks": 0,
            "old": [],
            "expired": [],
            "hits": [],
            "late": [],
            "wrong": [],
            "duplicate": [],
            "missing": [],
            "elapsed": [],
        }
        for e, k in zip(events, ids, strict=True):
            t = notes[k]
            note = rows[t]["note"]
            need(e["at"] >= slots[t])
            if not note["amount"] <= CAP < note["previous"]:
                need(e["why"] == "skip" and "value" not in e)
                continue
            stat["checks"] += 1
            checks += 1
            s = slot(e["checked"])
            need(
                e["at"] <= e["checked"]
                and e["head"] == {"rev": rows[s]["rev"], "until": slots[s] + 400}
                and e["total"] == rows[s]["amount"]
            )
            if k != e["head"]["rev"] or e["total"] != note["amount"]:
                need(e["why"] == "old" and "value" not in e)
                stat["old"].append(t)
            elif e["why"] == "expired":
                need(e["checked"] + 1 >= e["head"]["until"] and "value" not in e)
                stat["expired"].append(t)
            elif e["why"] == "missing":
                need("value" not in e)
                stat["missing"].append(t)
            else:
                need(e["why"] == "visible" and e["checked"] <= e["ack"])
                end = next(b for a, b in windows if a == t)
                if e["value"] != rows[t]["amount"]:
                    stat["wrong"].append(t)
                elif e["ack"] >= min(slots[end], slots[t] + 400):
                    stat["late"].append(t)
                elif t in stat["hits"]:
                    stat["duplicate"].append(t)
                else:
                    stat["hits"].append(t)
                    stat["elapsed"].append(e["ack"] - slots[t])
        stats[name] = stat
    need(
        Counter(r["name"] for r in data["requests"])
        == {"quote": checks, "head": checks}
    )
    for r in data["requests"]:
        need(r["t"] == slot(r["at"]))
    return stats


def summary(data):
    return {
        k: [
            v["messages"],
            v["gaps"],
            v["resent"],
            v["checks"],
            len(v["old"]),
            len(v["hits"]),
            len(v["late"]),
            len(v["duplicate"]),
            len(v["wrong"]),
        ]
        for k, v in score(data).items()
    }


if __name__ == "__main__":
    import sys

    need(sys.argv[1:] in ([], ["--live"]))
    print(json.dumps(summary(capture() if sys.argv[1:] else frozen())))
