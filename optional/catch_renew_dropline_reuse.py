"""Additional wall-clock runs, in the order cold (stress), warm, warm, cold."""

import json
import sys
import time
from statistics import median
from unittest.mock import patch

from . import catch_renew_dropline_stress as stress
from . import catch_renew_dropline_warm as warm

trial = stress.trial
need = trial.need
live = trial.live
OUT = stress.OUT.with_name("catch-renew-dropline-reuse.json")
PLAN = live.PLAN.with_name("catch-renew-dropline-reuse-plan.ko.md")
PIN = "3a8f696afca36e014809dfa2a83826fb7e4a1641126f7869e01467427ba5bfcd"


def capture():
    data = {
        "plan": live.digest(PLAN),
        "first": stress.PIN,
        "warmSources": warm.sources(),
        "runs": [],
    }
    for name in ("warm", "warm", "cold"):
        shop = warm.shop if name == "warm" else live.woo.shop
        start = live.stamp()
        with patch.object(live.woo, "shop", shop):
            row = stress.capture()
        record = {
            "worker": name,
            "start": start,
            "end": live.stamp(),
            "observations": row,
        }
        data["runs"].append(record)
        # Keep each independent run even in case a later process fails.
        live.keep(row)
        print(name, "saved", time.monotonic(), file=sys.stderr, flush=True)
    need(data["warmSources"] == warm.sources())
    return data


def keep():
    raw = (
        json.dumps(
            capture(), ensure_ascii=True, sort_keys=True, separators=(",", ":")
        ).encode()
        + b"\n"
    )
    out = live.HERE / ("sequence-" + live.sha256(raw).hexdigest() + ".json")
    with out.open("xb") as f:
        f.write(raw)
    print(out.name, flush=True)


def frozen():
    need(live.digest(OUT) == PIN)
    return json.loads(OUT.read_bytes())


def headroom(raw, delays=(0, 50, 100, 150, 200, 250, 300, 400, 500)):
    """Post hoc. Shift only the final screen check. Keep quotes and edits fixed."""
    fs = raw["frames"]
    entries, _ = trial.episodes(fs, raw["cap"])
    result = {}
    for delay in delays:
        need(type(delay) is int and delay >= 0)
        reached = set()
        for x in raw["checks"]:
            if x["mode"] != "notice" or x["paint"] is None:
                continue
            q = raw["quotes"][x["id"] - 1]
            rev = x["rev"]
            end = min(fs[rev + 1]["begin"], q["end"] + 1000)
            if fs[rev]["end"] <= x["paint"] + delay < end:
                reached.add(entries[rev])
        result[delay] = len(reached)
    return result


def summarize(data):
    need(
        data["plan"] == live.digest(PLAN)
        and data["warmSources"] == warm.sources()
        and data["first"] == stress.PIN
    )
    first = stress.frozen()
    prev = first["frames"][-1]["returned"]
    rows = [("cold", first)]
    for label, run in zip(("warm", "warm", "cold"), data["runs"], strict=True):
        raw = run["observations"]
        need(
            run["worker"] == label
            and prev
            <= run["start"]
            <= raw["frames"][0]["start"]
            < raw["frames"][-1]["returned"]
            <= run["end"]
        )
        rows.append((label, raw))
        prev = run["end"]
    analysis = []
    for name, r in rows:
        summary = stress.report(r)
        checks = [q["returned"] - q["start"] for q in r["quotes"]]
        slack = [
            r["frames"][x["rev"] + 1]["begin"] - x["paint"]
            for x in r["checks"]
            if x["mode"] == "notice" and x["paint"] is not None
        ]
        analysis.append(
            {
                "worker": name,
                "notice_with_extra_ms": headroom(r),
                "cart_ms": [min(checks), median(checks), max(checks)],
                "physical": len(checks),
                "success": [v["hits"] for v in summary["groups"].values()],
                "hits": [summary["summary"]["modes"][k]["hits"] for k in trial.MODES],
                "late": [summary["summary"]["modes"][k]["late"] for k in trial.MODES],
                "notice_ms": summary["summary"]["modes"]["notice"]["median"],
                "remaining_ms": [min(slack), median(slack), max(slack)]
                if slack
                else [],
            }
        )
    return analysis


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--live"]))
    print(json.dumps(summarize(capture() if sys.argv[1:] else frozen())))
