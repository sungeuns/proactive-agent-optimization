"""How much paired item and fee history survives a single reconnect?"""

import argparse
import json

from . import catch_renew_firstagain_history_source as source

need = source.need
ROOT = source.ROOT
RAW = ROOT / "results/measured/catch-renew-firstagain-history.json"
OUT = ROOT / "results/catch-renew-firstagain-history.json"
ONLINE = RAW.with_name("catch-renew-firstagain-history-online.json")
ONLINE_PIN = "41913e2d5504f49062cd70781dc10454bf9a16b9c07306c9dd31cbb1c039e41d"
PIN = "80771e3a7c46c1829d7e6a29a839078ff73e321a6473534a6f1d84f74d55c841"
CAPS = (1, 2, 4, 8, 16)
KINDS = ("snapshot", "change", "peak")
OFFSETS = (-5, -1, 0, 1, 5)


def tally(rows, horizon, offset):
    # Distances are counts of rows needed including the current observation.
    # A zero distance means that no return to the target was observed.
    result = {
        "windows": 0,
        "inside": 0,
        "live": 0,
        "continuous": 0,
        "closed": 0,
        "neverReturned": 0,
        "feeOnly": 0,
        "todayFee": {"right": 0, "false": 0, "miss": 0},
        "unpaired": {"right": 0, "false": 0, "miss": 0},
        "methods": {
            k: {str(c): {"right": 0, "rows": 0} for c in (*CAPS, "all")} for k in KINDS
        },
    }
    previous = None
    for row in rows:
        need(
            len(row) == len(source.FIELDS)
            and all(type(x) is int and x >= 0 for x in row)
        )
        need(previous is None or previous < row[:-1])
        previous = row[:-1]
        gap, state, age, edit, peak, edits, peaks, guess, fee, n = row
        need(n > 0 and state in range(4))
        if offset < 0:
            need(horizon // 2 <= gap < horizon)
        else:
            need(gap == horizon)
        result["windows"] += n
        result[("continuous", "live", "neverReturned", "closed")[state]] += n
        if state >= 2:
            need(not any(row[2:-1]))
            continue
        result["inside"] += n
        need(1 <= peaks <= edits <= gap and 0 <= guess <= 3)
        if state == 1:
            need(
                2 <= peak <= edit <= age <= gap
                and peak <= peaks
                and edit <= edits
                and guess & 2
            )
            need(fee in (0, 1))
        else:
            need(not (age or edit or peak or fee))
        result["feeOnly"] += n * fee
        for key, mask in (("todayFee", 1), ("unpaired", 2)):
            r = result[key]
            r["right"] += n * int(bool(guess & mask) and state == 1)
            r["false"] += n * int(bool(guess & mask) and state == 0)
            r["miss"] += n * int(not (guess & mask) and state == 1)
        for kind, distance, available in zip(
            KINDS, (age, edit, peak), (gap, edits, peaks), strict=True
        ):
            for cap in (*CAPS, "all"):
                limit = available if cap == "all" else min(cap, available)
                counts = result["methods"][kind][str(cap)]
                counts["right"] += n * int(0 < distance <= limit)
                counts["rows"] += n * limit
    need(result["inside"] == result["live"] + result["continuous"])
    need(
        result["windows"]
        == result["inside"] + result["closed"] + result["neverReturned"]
    )
    methods = result["methods"]
    for kind in KINDS:
        need(methods[kind]["all"]["right"] == result["live"])
        need(methods[kind]["1"] == {"right": 0, "rows": result["inside"]})
    for cap in (*CAPS, "all"):
        a, b, c = (methods[k][str(cap)] for k in KINDS)
        need(a["right"] <= b["right"] <= c["right"] <= result["live"])
        need(a["rows"] >= b["rows"] >= c["rows"] >= result["inside"])
    return result


def summarize(data):
    need(data == source.metadata() | {"files": data["files"]})
    need(set(data["files"]) == {"1", "2"})
    ref = source.hour.load()["files"]
    output = {"input": PIN, "panels": {}}
    for key, entry in data["files"].items():
        need(set(entry) == {"source", "sizes", "tables"})
        need(entry["source"] == ref[key]["source"])
        need(set(entry["sizes"]) == set(entry["tables"]) == {"14", "24"})
        panel = output["panels"][key] = {}
        for h in ("24", "14"):
            sizes = entry["sizes"][h]
            need(set(sizes) == set(source.SIZES))
            need(all(type(n) is int and n >= 0 for n in sizes.values()))
            need(
                sizes["anchors"]
                == sum(sizes[k] for k in ("missing", "invalid", "changed", "complete"))
            )
            need(sizes["complete"] >= sizes["first1"] >= sizes["first5"])
            if h == "24":
                prior = ref[key]["paper"]["counts"]
                need(all(sizes[k] == prior[k] for k in source.SIZES[:5]))
            scores = panel[h] = {"sizes": sizes}
            tables = entry["tables"][h]
            need(set(tables) == set(map(str, OFFSETS)))
            for t, rows in tables.items():
                scores[t] = s = tally(rows, int(h), int(t))
                need(s["windows"] <= sizes["complete"])
                if int(t) >= 0:
                    need(s["windows"] == sizes["complete"])
                else:
                    need(s["inside"] <= sizes["first" + str(-int(t))])
            need(scores["-5"]["windows"] <= scores["-1"]["windows"])
    return output


def encode(report):
    return (json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n").encode()


def validate_extension(report, data):
    need(set(data) == {"plan", "reducer", "files"})
    need(
        data["plan"] == source.hour.digest(source.SUPPLEMENT)
        and data["reducer"] == source.hour.digest(source.ONLINE)
    )
    need(set(data["files"]) == {"1", "2"})
    for key, panels in data["files"].items():
        need(set(panels) == {"24", "14"})
        for horizon, tables in panels.items():
            need(set(tables) == set(map(str, OFFSETS)))
            for offset, records in tables.items():
                standard = report["panels"][key][horizon][offset]
                need(set(records) == {"A", "B", "C"})
                for name, r in records.items():
                    need(
                        set(r) == set(source.ONLINE_FIELDS)
                        and all(type(v) is int and v >= 0 for v in r.values())
                    )
                    need(
                        r["inside"] == standard["inside"]
                        and r["live"] == standard["live"]
                    )
                    need(
                        r["foundEvicted"]
                        <= r["liveEvicted"]
                        <= r["evicted"]
                        <= r["inside"]
                    )
                    need(r["inside"] <= r["rows"] <= 8 * r["inside"])
                    need(
                        r["found"] <= r["live"]
                        and r["found"] - r["foundEvicted"]
                        == r["live"] - r["liveEvicted"]
                    )
                    need(r["falseIfNoCursor"] <= standard["continuous"])
                    if name == "A":
                        need(r["found"] <= standard["methods"]["peak"]["8"]["right"])
                need(len({r["evicted"] for r in records.values()}) == 1)
                need(len({r["liveEvicted"] for r in records.values()}) == 1)


def check(rebuild=False):
    need(source.hour.digest(RAW) == PIN and source.hour.digest(ONLINE) == ONLINE_PIN)
    data = json.loads(RAW.read_bytes(), object_pairs_hook=source.hour.unique)
    extension = json.loads(ONLINE.read_bytes(), object_pairs_hook=source.hour.unique)
    if rebuild:
        need((data, extension) == source.rebuild())
    report = summarize(data)
    validate_extension(report, extension)
    need(OUT.read_bytes() == encode(report))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rebuild", action="store_true")
    output = check(parser.parse_args().rebuild)
    for k, p in output["panels"].items():
        for h, q in p.items():
            r = q["-5"]
            m = r["methods"]
            print(
                k,
                h,
                "first notifications",
                r["windows"],
                "returns",
                r["live"],
                "with 8 rows",
                *[m[method]["8"]["right"] for method in KINDS],
            )
