"""Audit the independent X display of the local, unpacked browser extension."""

import base64
import json
import zlib
from itertools import pairwise

from . import catch_renew_doorbell as web
from . import catch_renew_doorbell_extension as ext
from .catch_renew_doorbell_delay import instrument

need, sha = web.need, web.sha
MEASURED = web.ROOT / "results/measured"
PIN = "05fa3e7309f58e948e65b70fc74d21a4537703bf95c960716585e50843960801"
PLAN = "5888764228c48fb43ff25211459d58ae5f6ca3d9b397e6f407abf7aebc9c0321"


def audit(doc, lead=None):
    need(doc["files"] == ext.hashes() and doc["engine"] == "153.0.8010.12")
    raw = {
        name: zlib.decompress(base64.b64decode(s, validate=True))
        for name, s in doc["images"].items()
    }
    need(
        set(raw) == {"blank", "exact", "wrong"}
        and all(len(v) == 620 * 170 * 4 for v in raw.values())
    )
    need(raw["blank"] == bytes(len(raw["blank"])) and len(set(raw.values())) == 3)
    need(doc["keys"] == {sha(v): k for k, v in raw.items()})
    need(doc["cal"] == [[k, sha(raw[k])] for k in ("exact", "wrong", "exact")])
    if lead:
        need(
            doc["lead"] == lead
            and doc["worker"] == sha(instrument(ext.files(), lead)["worker.js"])
        )
        cases = [
            (s, True, h, False)
            for _ in range(3)
            for s in ("clear", "gap")
            for h in (True, False)
        ]
    else:
        cases = [
            (s, b, h, False)
            for s in ("crash", "clear", "queue")
            for h in (True, False)
            for b in ((False, True) if h else (True, False))
        ]
        cases += [(s, True, False, True) for s in ("gap", "steady", "cancel", "stock")]
        cases.append(("idle", True, True, False))
    need(len(doc["samples"]) == len(cases))
    for i, (case, x) in enumerate(zip(cases, doc["samples"], strict=True)):
        scene, backup, html, ui = case
        need(
            x["index"] == i
            and x["scene"] == scene
            and x["backup"] is backup
            and x["html"] is html
            and x["ui"] is ui
        )
        need(x["action"] == ("popup" if ui else "test"))
        start, due = x["open"], x["until"]
        need(
            due - start == 1800
            and start - x["created"]
            == (32500 if scene == "idle" else 2000 if ui else 1420)
        )
        frames = x["frames"]
        need(
            len(frames) == 113
            and all(abs(t - 20 * j) < 80 for j, (t, _) in enumerate(frames))
        )
        need(all(0 < b[0] - a[0] <= 100 for a, b in pairwise(frames)))
        v = web.pixels(frames)
        need(v["wrong"] == 0)
        status = {"stock": "cart", "steady": "quiet", "cancel": "scheduled"}.get(
            scene, "requested"
        )
        need(x["status"] == status)
        if scene != "idle":
            need(
                x["pre"] == "stopped"
                and any(t < start and s == "stopped" for t, s in x["events"])
            )
            if scene != "cancel":
                need(x["newWorker"] is True)
        if scene == "cancel":
            need(x["reason"] == "cancel" and x["closed"] < start and x["fired"] is None)
        else:
            need(start + (380 if scene == "gap" else 0) <= x["fired"] < due)
        if status != "requested":
            need(
                x["request"] is None
                and not x["active"]
                and all(k == "blank" for _, k in frames)
            )
            continue
        need(x["fired"] <= x["request"] < due)
        if scene in {"crash", "queue"}:
            stop = x["interruption"]
            need(x["request"] < stop < start + 800)
            need(
                any(
                    x["request"] <= t <= stop and s == "stopped" for t, s in x["events"]
                )
            )
            if backup:
                need(x["recovered"] is True and x["reason"] == "alarm")
                need(any(t >= stop and s == "running" for t, s in x["events"]))
            else:
                need(x["reason"] is None and x["active"] == 1 and x["closed"] is None)
        else:
            need(x["interruption"] is None)
        if x["closed"] is not None:
            need(
                x["removed"]
                and x["active"] == 0
                and x["reason"] in ("alarm", "timer")
                and x["request"] <= x["closed"]
            )
        if lead:
            busy = (0, 1480, 1280)[i // 4]
            need(x["busy"] == busy)
            if busy:
                a, b, *extra = x["stall"]
                need(start + busy - 2 <= a < start + busy + 80)
                if lead == "slice":
                    spent, chunks = extra
                    need(
                        2000 - busy <= spent <= 2001 - busy
                        and 32 <= chunks <= 46
                        and spent <= b - a + 2
                        and b <= start + 2500
                    )
                else:
                    need(not extra and start + 1999 <= b <= start + 2080)
            else:
                need("stall" not in x)
    return doc


def verified():
    need(
        sha((web.ROOT / "research/catch-renew-doorbell-close-plan.ko.md").read_bytes())
        == PLAN
    )
    raw = (MEASURED / "catch-renew-doorbell-close.json").read_bytes()
    need(sha(raw) == PIN)
    return audit(json.loads(raw))


def summary(doc):
    records = [web.pixels(x["frames"]) for x in doc["samples"]]
    return {
        "trials": len(records),
        "frames": sum(len(x["frames"]) for x in doc["samples"]),
        "timely": sum(v["timely"] for v in records),
        "stale": sum(v["after"] > 0 for v in records),
        "both": sum(v["timely"] and not v["after"] for v in records),
        "unknown": sum(v["unknown"] for v in records),
    }


def stress():
    records = {}
    for plan, pin in [
        ("delay", "95d41c3a66caf2b0ae9d45f4eadd56c4525d1238f1d5b6ab3fc28a4ebf01c600"),
        ("slice", "10615d2f4cca8cc37e014eb66b9b1ca3896b2fc447ce8a2d44f48f132152d562"),
    ]:
        need(
            sha(
                (
                    web.ROOT / f"research/catch-renew-doorbell-{plan}-plan.ko.md"
                ).read_bytes()
            )
            == pin
        )
    for lead, pin in [
        (120, "4853ba809f5374772da46f668581da11ba0bfe3e9014140d6cbadf723181f52a"),
        (420, "f6b59d022fde5f8f22126d1af5081984e9901aba4476593c3cd829e7f2052b5a"),
        ("slice", "b4b026eadec405ef888725fc930423964b7897a44ba6636424b6965cf8fb85a7"),
    ]:
        raw = (MEASURED / f"catch-renew-doorbell-delay-{lead}.json").read_bytes()
        need(sha(raw) == pin)
        records[lead] = audit(json.loads(raw), lead)
    return records


if __name__ == "__main__":
    print(summary(verified()))
    for k, d in stress().items():
        print(k, summary(d))
