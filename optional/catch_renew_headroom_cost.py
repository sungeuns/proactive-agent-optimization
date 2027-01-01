"""Post-experiment replay. Vary watch sets, quote limits and public response costs."""

import gzip
import json
from collections import Counter
from math import comb

from . import catch_renew_headroom as lab

w, need = lab.w, lab.need
OUT = lab.FILE.with_name("catch-renew-headroom-cost.json")
PLAN = lab.ROOT / "research/catch-renew-headroom-cost-plan.ko.md"
PLAN_SHA = "ff6c146659df48938210751395c47f4cbb0f945e40378c7a8f359dc812a208b3"
PIN = "bb4ab5ca3f52fe504eb2d1026d0376948dcbdd536afec8cd3e3da2d6d1a4a6cc"


def access(cases):
    # Distribution of attempts for every non-empty watch set sorted by final total.
    output = {}
    for name, rows in (
        ("single", cases[:16]),
        ("mixed", cases[16:21]),
        ("race", cases[21:25]),
        ("all", cases[:25]),
    ):
        sizes = {}
        for width in range(1, 17):
            hist = [0] * 17
            for c in rows:
                good = [r[5][-1] == 201 for r in reversed(c["verify"])]
                need(len(good) == 16)
                bad = 0
                for rank, ok in enumerate(good):
                    if not ok:
                        bad += 1
                        continue
                    # If the cheapest possible product is at rank+1, select only
                    # held products before it. Remaining higher prices are free choices.
                    for before in range(min(width - 1, bad) + 1):
                        hist[1 + before] += comb(bad, before) * comb(
                            15 - rank, width - 1 - before
                        )
                hist[0] += comb(bad, width)
            need(sum(hist) == len(rows) * comb(16, width))
            total = sum(hist[1:])
            frontier = []
            for cap in range(1, 17):
                attempts = hist[0] * min(cap, width) + sum(
                    min(i, cap) * h for i, h in enumerate(hist)
                )
                frontier.append([sum(hist[1 : cap + 1]), attempts])
            sizes[str(width)] = {
                "opportunities": total,
                "count": sum(hist),
                "ranks": hist,
                "limits": frontier,
            }
        output[name] = sizes
    return output


def enriched(snapshot):
    body = w.pack([{**r[9], w.PROP: r[5]} for r in snapshot[3]])
    parsed = json.loads(body)
    keys = [r["sku"] for r in parsed if r[w.PROP] is True]
    need(keys == [r[0] for r in snapshot[3] if r[5]])
    for r in parsed:
        del r[w.PROP]
    need(w.pack(parsed) == w.publish(snapshot, "api"))
    return body


def totals(cases):
    metrics = {}
    for c in cases[:25]:
        raw = {m: w.publish(c["first"], m) for m in w.LANES}
        changed = enriched(c["first"]) != enriched(c["second"])
        for m in w.LANES:
            paths = {m: [raw[m]]}
            if m == "refresh":
                paths[m].append(w.publish(c["second"], m))
                early, late = enriched(c["first"]), enriched(c["second"])
                paths["api_twice"] = [early, late]
                paths["api_last"] = [late]
                paths["api_cached"] = [early, late] if changed else [early]
            if m == "property":
                paths["api_first"] = [enriched(c["first"])]
            for arm, bodies in paths.items():
                out = metrics.setdefault(arm, Counter())
                trace = c["traces"][m]
                out.update(
                    {
                        "success": int(m in c["frames"]),
                        "requests": len(trace),
                        "public_reads": 1 + int(m == "refresh"),
                        "public_bodies": len(bodies),
                        "cart_bytes": sum(sum(t[6]) for t in trace),
                    }
                )
                if arm == "api_last":
                    out["public_reads"] -= 1
                for body in bodies:
                    data = body.encode("ascii")
                    compressed = gzip.compress(data, compresslevel=9, mtime=0)
                    need(gzip.decompress(compressed) == data)
                    out.update({"raw": len(data), "gzip": len(compressed)})
    for out in metrics.values():
        out["partial"] = out["cart_bytes"] + out["gzip"]
    return metrics


def replay():
    need(lab.sha(PLAN.read_bytes()) == PLAN_SHA)
    d = lab.read()
    verified = lab.audit(d)
    cases = d["main"]["cases"]
    values = access(cases)
    totals_by_arm = totals(cases)
    need(
        values["all"]["16"]["limits"][-1]
        == [totals_by_arm["walk"]["success"], totals_by_arm["walk"]["requests"]]
    )
    need(all(t[-2:] == [0, 0] for t in lab.summary(verified).values()))
    return {
        "plan": PLAN_SHA,
        "input": lab.PIN,
        "budgets": values,
        "size": totals_by_arm,
    }


def verify():
    raw = OUT.read_bytes()
    need(lab.sha(raw) == PIN)
    data = json.loads(raw)
    need(data == replay())
    return data


if __name__ == "__main__":
    data = verify()
    for k, v in data["size"].items():
        print(k, v["partial"], v["gzip"])
