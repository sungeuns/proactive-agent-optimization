"""Paired screen audit. Reconstruct eligibility independently of the admission helper."""

import json
import re
from pathlib import Path

from . import catch_renew_fanout as fan

earlier, need, sha, ROOT = fan.earlier, fan.need, fan.sha, fan.ROOT
PIN = "3457ff7c7e351695ae5544e11ecbf67a3c19ebb9d077a98d3eb2752f85f083f1"
OUT = fan.OUT.with_name("catch-renew-promise.json")
KEY = ["PocketLab", "CL-101", "63122"]
SCENES = ("steady", "short", "honored", "missing", "breach", "unchanged")


def sources():
    names = (
        "tools/offerwatch_renew_promise.py",
        "research/catch-renew-promise-plan.ko.md",
        "optional/catch_renew_promise_run.sh",
        "optional/catch_renew_promise_live.py",
    )
    return {**fan.sources(), **{n: sha((ROOT / n).read_bytes()) for n in names}}


def capture(folders):
    (folder,) = folders
    data = json.loads((Path(folder) / "trial.json").read_bytes())
    for scene, c in zip(SCENES, data["cases"], strict=True):
        need(c == json.loads((Path(folder) / (scene + ".json")).read_bytes()))
    return {"inputs": sources(), "main": data}


def total(cart, up=False):
    return earlier.cart(cart, [96000, 4000 + up, 4000, 0], 0)


def audit(record):
    need(record["inputs"] == sources())
    return check(record["main"], SCENES)


def check(d, scenes, timing=None):
    need(
        d["versions"]["woocommerce"] == "11.4.1"
        and d["app"] == sha(earlier.plan.package())
    )
    need(d["initial"] == [1, 1, 0] and d["end"] == [0, 0, 0])
    results = []
    head = 0
    prefix = ""
    need(len(d["cases"]) == len(scenes))
    for i, c in enumerate(d["cases"]):
        scene = scenes[i]
        short = scene in ("short", "unchanged")
        early = scene in ("short", "breach")
        delayed = scene == "honored"
        changed = early or scene == "later"
        rev = head + 3
        need(
            c["head"] == head and c["scene"] == scene and c["latest"].startswith(prefix)
        )
        prefix = c["latest"]
        key, rows = earlier.agent.w.parse(prefix)
        need(key == KEY and len(rows) == rev + changed + delayed)
        need(len(c["edits"]) == len(rows) - head)
        for n, (row, (stamp, counts)) in enumerate(
            zip(rows[head:], c["edits"], strict=True), head + 1
        ):
            need(
                row[0] == n
                and row[1] >= stamp
                and row[5] == row[1] + 30000
                and counts == [1, 1, 0]
            )
        need(
            [r[2:5] for r in rows[head:rev]]
            == [[95000, 4000, True], [100000, 4000, True], [96000, 4000, True]]
        )
        if changed or delayed:
            need(rows[-1][2:5] == [96000, 4001, True])
        row = rows[rev - 1]
        head = len(rows)
        issued, start, end = c["issued"], c["begin"], c["end"]
        through = issued + (250 if short else 2200)
        expected = (
            None
            if scene in ("missing", "later")
            else {
                "scope": KEY,
                "revision": rev,
                "unit": 96000,
                "fee": 4000,
                "issued": issued,
                "through": through,
            }
        )
        need(c["offer"] == expected)
        need(
            total(c["cart"]) == 100000
            and row[1]
            <= start
            <= c["cart"]["begin"]
            <= c["cart"]["finish"]
            <= issued
            <= c["dispatch"]
            <= end
            < row[5]
        )
        need(
            ("independent" in c) == (early and timing is None)
            and ("raised" in c) == delayed
        )
        if short:
            need(through <= c["dispatch"])
        if timing:
            timing.check_timing(c, scene, rows, early, through)
        elif early:
            g = c["independent"]
            need(
                issued
                <= c["edits"][-1][0]
                <= rows[-1][1]
                <= g["begin"]
                <= g["finish"]
                <= c["dispatch"]
            )
            need((rows[-1][1] < through) == (scene == "breach"))
            need(total(g, True) == 100001)
        truth = total(c["post"], changed)
        need(end <= c["post"]["begin"] and truth == 100000 + changed)
        if delayed:
            need(
                c["post"]["finish"]
                <= through
                <= c["edits"][-1][0]
                <= rows[-1][1]
                <= c["raised"]["begin"]
            )
            need(total(c["raised"], True) == 100001)
        need(len(c["templates"]) == len(c["lanes"]) == 8)
        for j, x in enumerate(c["lanes"]):
            screen = c["templates"][j]
            need(
                sorted(screen.values()) == ["blank", "expected", "item", "old", "wrong"]
                and all(re.fullmatch("[a-f0-9]{64}", k) for k in screen)
            )
            if timing:
                extra, allowed, gated = timing.select(i, j, c, x, through, expected)
                received = c["dispatch"]
                fields = {"mode", "frames", "checked", "quote", "after"}
                pending = "empty" if x["quote"] == "skip" else "ready"
            else:
                gated = bool((i + j) % 2)
                need(
                    x["guarded"] is gated
                    and c["dispatch"] <= x["at"] <= x["frames"][0][1][0]
                )
                allowed = not gated or (
                    expected is not None and through - x["at"] >= 1800
                )
                received = x["at"]
                fields = {"at", "guarded", "frames", "after"}
                pending = "ready"
                extra = {"guarded": gated}
            spans, _, unknown, bad, n = earlier.frames(
                {**x, "received": received}, start, end
            )
            need(not bad and not unknown)
            if not allowed:
                need(not n and x["after"] == pending and set(x) == fields)
            else:
                need(
                    x["card"]
                    == {
                        "revision": rev,
                        "total": 100000,
                        "sku": KEY[1],
                        "currency": "KRW",
                        "until": row[5],
                        "status": "ready",
                    }
                )
                need(
                    x["after"] == "empty"
                    and x["ack"] == "confirmed"
                    and n == len(spans) == 1
                )
                first, last, count, gap, version = x["evidence"]
                need(version == rev and spans == [[first, last, count, gap]])
                need(
                    x["frames"][0][1][0]
                    <= x["send"]
                    <= first
                    < last
                    <= x["close"]
                    <= x["frames"][-1][1][-1]
                    <= x["done"]
                    <= end
                    < start + 8000
                )
                if gated:
                    need(x["close"] < through)
            results.append(
                {
                    "scene": scene,
                    **extra,
                    "correct": int(allowed and truth == 100000),
                    "stale": int(allowed and truth != 100000),
                    "skipped": int(not allowed and truth == 100000),
                    "avoided": int(not allowed and truth != 100000),
                }
            )
    return results


def verified():
    data = OUT.read_bytes()
    need(sha(data) == PIN)
    return audit(json.loads(data))


def summary(rows):
    return {
        name: {
            k: sum(r[k] for r in rows if r["guarded"] == flag)
            for k in ("correct", "stale", "skipped", "avoided")
        }
        for flag, name in enumerate(("base", "guarded"))
    }


if __name__ == "__main__":
    print(summary(verified()))
