"""Compare 8 original records with up to 15 historical totals plus one live row."""

import argparse
import json

from . import catch_renew_firstagain_history as history
from . import catch_renew_firstagain_pairs_source as capture

source = capture.source
need = source.need
OUT = source.ROOT / "results/catch-renew-firstagain-pairs.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "166073709a178844c1a8a69046c5f335f0996196703d0004b1dc713d6bc486b7"


def audit(n, old, t, horizon, record):
    # Replacing pairs by their sum cannot affect raw eligibility or count
    # distinctions between a high and later low total.
    need(
        {k: v for k, v in n.items() if k != "methods"}
        == {k: v for k, v in old.items() if k != "methods"}
    )
    a = n["methods"]
    b = old["methods"]
    for k in ("snapshot", "peak"):
        need(a[k] == b[k])
    for size, stats in a["change"].items():
        need(stats["right"] >= b["change"][size]["right"])
        need(stats["rows"] <= b["change"][size]["rows"])
    need(set(record) == {"A", "B", "C"})
    for policy, r in record.items():
        need(set(r) == set(source.ONLINE_FIELDS))
        need(all(type(v) is int and v >= 0 for v in r.values()))
        need(r["inside"] == n["inside"] and r["live"] == n["live"])
        need(r["foundEvicted"] <= r["liveEvicted"] <= r["evicted"] <= r["inside"])
        need(r["inside"] <= r["rows"] <= 16 * r["inside"])
        need(
            r["found"] <= r["live"]
            and r["found"] - r["foundEvicted"] == r["live"] - r["liveEvicted"]
        )
        need(r["falseIfNoCursor"] <= n["continuous"])
        if policy == "A":
            need(r["found"] <= a["peak"]["16"]["right"])
        if int(horizon) < 16:
            need(r["evicted"] == 0 and r["found"] == r["live"])
        if int(t) >= 0:
            need(r["falseIfNoCursor"] == 0)
    need(len({r["evicted"] for r in record.values()}) == 1)
    need(len({r["liveEvicted"] for r in record.values()}) == 1)


def summarize(data):
    result = history.check()
    before = json.loads(history.RAW.read_bytes())
    earlier = json.loads(history.ONLINE.read_bytes())["files"]
    need(
        data == capture.metadata() | {"files": data["files"], "online": data["online"]}
    )
    need(set(data["files"]) == set(data["online"]) == {"1", "2"})
    report = {
        "input": PIN,
        "original": history.PIN,
        "priorOnline": history.ONLINE_PIN,
        "integers": [8 * 5, 15 * 2 + 5],
        "panels": {},
    }
    for year, d in data["files"].items():
        ref = before["files"][year]
        need(d["source"] == ref["source"] and d["sizes"] == ref["sizes"])
        need(set(d["tables"]) == set(data["online"][year]) == {"24", "14"})
        p = report["panels"][year] = {}
        for h, t in d["tables"].items():
            panel = p[h] = {}
            need(
                set(t) == set(data["online"][year][h]) == set(map(str, history.OFFSETS))
            )
            for offset, rows in t.items():
                old = result["panels"][year][h][offset]
                small = history.tally(rows, int(h), int(offset))
                memory = data["online"][year][h][offset]
                audit(small, old, offset, h, memory)
                a, b = small["methods"], old["methods"]
                x = {
                    "live": old["live"],
                    "windows": old["windows"],
                    "inside": old["inside"],
                }
                for label, k in [
                    ("recent", "snapshot"),
                    ("equalTotals", "change"),
                    ("higher", "peak"),
                ]:
                    x[label] = {s: a[k][s] for s in ["8", "16", "all"]}
                x["equalPairs"] = {s: b["change"][s] for s in ["8", "16", "all"]}
                x["online"] = {
                    m: {
                        "8": earlier[year][h][offset][m]["found"],
                        "16": v["found"],
                        "evicted": v["liveEvicted"],
                    }
                    for m, v in memory.items()
                }
                panel[offset] = x
    return report


def check(rebuild=False):
    need(source.hour.digest(RAW) == PIN)
    data = json.loads(RAW.read_bytes(), object_pairs_hook=source.hour.unique)
    if rebuild:
        need(capture.rebuild() == data)
    report = summarize(data)
    need(history.encode(report) == OUT.read_bytes())
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rebuild", action="store_true")
    out = check(parser.parse_args().rebuild)
    for key, d in out["panels"].items():
        for horizon, t in d.items():
            row = t["-5"]
            print(
                key,
                horizon,
                "eligible",
                row["live"],
                "16 rows",
                *(row[k]["16"]["right"] for k in ("recent", "equalTotals", "higher")),
                "online",
                *(r["16"] for r in row["online"].values()),
            )
