"""One pre-authorized re-selection and a late-only control under the same shop changes."""

import argparse
import json
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tools.sale_times import require, unique

from . import lantern as lt

ROOT = lt.ROOT
OUT = ROOT / "results/measured/lantern-retry.json"
PIN = "3a3096fee56bb4dbf27a3c31ddef974016147fcacd14d584633f2ebaabcbbc01"
CASES = {
    "stable": ("both", "both", None),
    "reopen": ("last", "both", None),
    "remove": ("both", "deny", None),
    "oneOnly": ("last", "both", None),
    "spent": ("cap", "spent", None),
    "twice": ("last", "both", "deny"),
    "before": ("last", "both", None),
    "after": ("last", "both", None),
}


def sources():
    return lt.sources() | {
        p: lt.fold.digest(ROOT / p)
        for p in (
            "tools/lantern_retry.cjs",
            "research/lantern-retry-plan.ko.md",
            "results/measured/lantern.json",
        )
    }


def decide(params):
    p = subprocess.run(
        ["node", "tools/lantern_retry.cjs"],
        cwd=ROOT,
        input=json.dumps(params),
        capture_output=True,
        text=True,
        check=True,
        timeout=6,
    )
    return json.loads(p.stdout, object_pairs_hook=unique)


def measure():
    with (
        lt.shop() as (ask, cfg, items),
        lt.fold.observer(recheck_rank=True) as (browser, send, get),
        ThreadPoolExecutor(max_workers=4) as pool,
        tempfile.TemporaryDirectory() as temp,
    ):
        db = Path(temp) / "watch.sqlite"
        out = {"sources": sources(), "chromium": browser, "trials": []}

        def cart(item):
            return lt.rc.project(lt.a.b.guest(ask, item["id"]), item["sku"])

        for name, (original, second, third) in CASES.items():
            print(name, flush=True)
            ask("roster_change", stage=original)
            begin = lt.rk.ms()
            end = begin + 4500
            send({"op": "start", "end": end})
            require(get()["ok"])
            g = lt.grant(items, int(time.time()) + 10)
            late_grant = lt.grant(items, g["end"])
            first = lt.read(ask, cfg)
            choice = lt.worker("select", grant=g, first=first)
            receipt = lt.quote(ask, cfg, g, first, choice, "anonymous")
            watches = {
                "first": first,
                "grant": g,
                "receipt": receipt,
                "permission": name != "oneOnly",
                "spent": 1,
            }
            lt.rk.save(db, watches)
            ask("roster_change", stage=second)
            watches = lt.rk.read(db)
            if name == "before":
                watches["grant"]["authorized"] = late_grant["authorized"] = False
                lt.rk.save(db, watches)
            fresh = {"reads": 1, "carts": 1}
            late = {"reads": 0, "carts": 0}
            modes = {"fresh": fresh, "late": late}
            result = {}
            if watches["grant"]["authorized"]:
                mid = lt.read(ask, cfg)
                fresh["reads"] += 1
                late["reads"] += 1
                nxt = decide({**watches, "last": mid})
                delayed = lt.worker("select", grant=late_grant, first=mid)
                pending = {}
                if nxt["state"] == "matched":
                    result["fresh"] = nxt
                if nxt["state"] == "verify":
                    watches["spent"] += 1
                    lt.rk.save(db, watches)
                    require(lt.rk.read(db)["spent"] == 2)
                    pending["fresh"] = (g, lt.quote(ask, cfg, g, mid, nxt, "anonymous"))
                    fresh["carts"] += 1
                if delayed["state"] == "verify":
                    pending["late"] = (
                        late_grant,
                        lt.quote(ask, cfg, late_grant, mid, delayed, "anonymous"),
                    )
                    late["carts"] += 1
                if third:
                    ask("roster_change", stage=third)
                if name == "after":
                    g["authorized"] = late_grant["authorized"] = False
                    watches["grant"] = g
                    lt.rk.save(db, watches)
                if pending and lt.rk.read(db)["grant"]["authorized"]:
                    final = lt.read(ask, cfg)
                    for k, (grant, paid) in pending.items():
                        modes[k]["reads"] += 1
                        v = lt.worker(
                            "final", grant=grant, first=mid, receipt=paid, last=final
                        )["match"]
                        if v["state"] == "matched":
                            result[k] = v
            entries = {
                k: {"sku": v["sku"], "total": v["total"]} for k, v in result.items()
            }
            require(
                lt.rk.ms() < end - 700
                and all(v["until"] * 1000 >= end for v in result.values())
            )
            send({"op": "show", "entries": entries})
            require(get()["ok"])
            written = lt.rk.ms() - begin
            send({"op": "finish"})
            reference = (
                list(pool.map(cart, items)) if name not in ("before", "after") else []
            )
            measured = get()
            require(measured["late"] == 0)
            for k, m in modes.items():
                w = next((x for x in measured["writes"] if x["mode"] == k), None)
                m["shown"] = [int(w["sku"][-3:]), w["total"]] if w else None
                m["visible"] = measured["visible"][k]
            out["trials"].append(
                {
                    "name": name,
                    "modes": modes,
                    "delay": written,
                    "truth": lt.fact(reference),
                    "reference": reference,
                }
            )
            print(modes, flush=True)
        out.update(ask("lantern", op="orders"))
        return out


def check(d):
    require(d["sources"] == sources() and d["orders"] == 0 and d["chromium"])
    expected = lt.rn.load()["states"]
    require([t["name"] for t in d["trials"]] == list(CASES))
    stats = {"fresh": [0, 0, 0], "late": [0, 0, 0]}
    for t in d["trials"]:
        n = t["name"]
        ref = (
            []
            if n in ("before", "after")
            else expected[CASES[n][2] or CASES[n][1]]["carts"]
        )
        require(
            t["reference"] == ref
            and t["truth"] == lt.fact(ref)
            and 0 < t["delay"] < 3800
        )
        require(set(t["modes"]) == set(stats))
        for k, m in t["modes"].items():
            if k == "fresh":
                carts = 1 + int(n in ("reopen", "remove", "twice", "after"))
                reads = carts + int(n not in ("before", "after"))
            else:
                carts = int(n not in ("spent", "before"))
                reads = carts + int(n not in ("before", "after"))
            show = (
                t["truth"] if n != "twice" and (k == "late" or n != "oneOnly") else None
            )
            require(m["reads"] == reads and m["carts"] == carts and m["shown"] == show)
            require(
                500 <= m["visible"] <= 4600 - t["delay"] if show else m["visible"] == 0
            )
            stats[k][0] += int(bool(show))
            stats[k][1] += reads
            stats[k][2] += carts
    require(stats == {"fresh": [3, 18, 12], "late": [4, 12, 6]})
    return stats


def load():
    require(lt.fold.digest(OUT) == PIN)
    d = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(d)
    return d


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    print(check(measure() if args.measure else load()))
