"""Check FirstFleet's one-shot coverage, shared requests and cache turnover."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

from . import catch_renew_firstfleet_history_gap as gap
from . import catch_renew_firstfleet_history_source as source

wire = source.wire
ROOT = wire.d.ROOT
RAW = ROOT / "results/measured/catch-renew-firstfleet-history.json"
OUT = ROOT / "results/catch-renew-firstfleet-history.json"
PLAN = ROOT / "research/catch-renew-firstfleet-history-plan.ko.md"
EXTRA = ROOT / "research/catch-renew-firstfleet-history-delta-plan.ko.md"
PLAN_PIN = "6697a1f60ce36f248a05b113126ce8c4448982b8ab4a7ec3397715affbeffb74"
EXTRA_PIN = "6286e9e01ee99f35f3ae723c616f24bf8cc22d23bcf1fd63f06c2d9b567801a7"
GAP_PLAN = ROOT / "research/catch-renew-firstfleet-history-gap-plan.ko.md"
GAP = RAW.with_name("catch-renew-firstfleet-history-gap.json")
GAP_PLAN_PIN = "a2386d5a358e1c4fffd9ebc0e8768843f3d406ae9dace82f7a19c1bd6494af10"
GAP_PIN = "00ab2f9e6d725ae2f86409afbd2f06171a7b6cb5bcc69d101de0bdf66d580dd0"
RAW_PIN = "65854eab0f1bed1e039387670b8f88911153b036cc17d9197e7065d61604b48f"
OWNERS = ("1", "10", "100")
DELAYS = ("", "5", "15", "30")


def need(ok):
    if not ok:
        raise ValueError("invalid FirstFleet history")


def digest(file):
    return sha256(file.read_bytes()).hexdigest()


def check_row(row, owners, ticks, catalog):
    need(set(row) == set(source.METRICS))
    need(all(type(n) is int and n >= 0 for n in row.values()))
    pages = catalog["pages"]
    need(row["ticks"] == ticks and row["heads"] == ticks * owners)
    need(
        row["heads"]
        <= row["batches"]
        <= row["groups"]
        <= row["items"]
        <= row["watches"]
    )
    need(row["peak"] <= row["watches"] <= ticks * row["peak"])
    need(row["items"] <= row["groupRows"] <= 100 * row["groups"])
    need(row["items"] <= 100 * row["batches"] < row["items"] + 100 * row["heads"])
    need(row["indexRows"] == pages * row["heads"] >= row["groups"])
    need(row["cold"] <= pages * owners and row["unrelated"] <= row["refreshed"])
    reads = row["cold"] + row["refreshed"]
    need(reads <= row["groups"] and reads <= row["wanted"] <= row["items"])
    need(row["wanted"] <= row["sent"] <= min(100 * reads, row["groupRows"]))
    need(0 <= reads - row["checks"] <= pages * owners)
    need(row["gone"] <= row["checks"])
    need(row["deltaCold"] == owners)
    need(row["deltaPages"] >= row["heads"] + owners * (pages - 1))
    need(row["deltaWanted"] <= row["deltaRows"] <= row["deltaPages"] * 100)
    need(row["deltaRows"] >= catalog["products"] * owners)
    n, w = row["items"], row["watches"]
    for threshold in (10, 100, 256):
        a, b = row[f"items{threshold}"], row[f"watches{threshold}"]
        need(a <= n and b <= w and threshold * a <= b)
        need(n - a <= w - b <= (threshold - 1) * (n - a))
        n, w = a, b


def verify(data):
    previous = wire.frozen()
    base = wire.d.frozen()
    c = data["catalog"]
    need(
        c["products"] == previous["products"]
        and c["pages"] == (c["products"] + 99) // 100
    )
    need(c["registrations"] == base["work"]["watches"])
    need(0 < c["newVersions"] <= c["revisions"] == previous["kinds"]["P"])
    delta = data["delta"]
    peaks = [delta[f"peak{x}"] for x in (1, 2, 4, 8)]
    need(0 <= delta["initial"] < c["revisions"] and peaks == sorted(peaks))
    need(0 < peaks[0] and peaks[-1] <= c["revisions"] - delta["initial"])
    for split in source.SPLITS:
        current = data[split]
        hits = current["hits"]
        need(hits["offers"] == base["groups"][split]["opportunities"])
        a = b = hits["offers"]
        for lag in DELAYS:
            need(0 <= hits["short" + lag] <= hits["long" + lag] <= b)
            need(hits["short" + lag] <= a)
            a, b = hits["short" + lag], hits["long" + lag]
        ctrl = current["continuous"]["1"]
        ticks = previous["pressure"]["ticks"] - (30 * 288 if split == "other" else 0)
        check_row(ctrl, 1, ticks, c)
        for method in ("short", "long"):
            rows = current[method]
            need(set(rows) == set(OWNERS))
            if split == "all":
                need(hits[method] == previous["hits"]["poll" + method.title()])
            for key in OWNERS:
                r = rows[key]
                check_row(r, int(key), ticks, c)
                need(r["watches"] == rows["1"]["watches"] <= ctrl["watches"])
                need(r["items"] <= current["short"][key]["items"])
                need(r["watches"] <= current["short"][key]["watches"])
                for name in ("deltaPages", "deltaRows"):
                    need(r[name] == int(key) * ctrl[name])
                if split == "other":
                    need(all(v <= data["all"][method][key][k] for k, v in r.items()))
            for name in ("items", "groups", "batches"):
                counts = [rows[k][name] for k in OWNERS]
                need(counts == sorted(counts))
    ctrl = data["all"]["continuous"]["1"]
    need(ctrl["items"] == previous["pressure"]["reads"])
    need(ctrl["batches"] == previous["pressure"]["requests"])
    need(ctrl["deltaRows"] - c["products"] + delta["initial"] <= c["revisions"])
    return data


def comparison(row):
    index = row["heads"] + row["cold"] + row["refreshed"]
    always_new = row["heads"] + row["groups"]
    snapshot = row["indexRows"]
    batch = row["batches"]
    delta = row["deltaPages"]
    return {
        "perItemFactor": round(row["watches"] / row["items"], 4),
        "indexedRequests": index,
        "batchOverIndexed": round(batch / index, 4),
        "batchOverDelta": round(batch / delta, 4),
        "unrelatedPct": round(100 * row["unrelated"] / row["refreshed"], 4),
        "outsideFixed": row["groupRows"] - row["items"],
        "outsideIndexed": row["sent"] - row["wanted"],
        "outsideDelta": row["deltaRows"] - row["deltaWanted"],
        # Replacement of a random fraction of scheduled requests at operator-tick level.
        "extraInvalidationBreakEvenPct": round(
            100 * max(0, batch - index) / (always_new - index), 4
        ),
        "deltaResyncBreakEvenPct": round(100 * (batch - delta) / (snapshot - delta), 4),
    }


def verify_gap(data, extra):
    c = data["catalog"]
    baseline = data["all"]["continuous"]["1"]
    need(extra["source"] == wire.PIN and c["pages"] == gap.PAGES)
    need(extra["initial"] == data["delta"]["initial"])
    need(extra["initial"] + extra["rows"] + extra["tail"] == c["revisions"])
    need(extra["p50p95p99max"][-1] == data["delta"]["peak1"])
    need(extra["rows"] + c["products"] == baseline["deltaRows"])
    pages = extra["pages"]
    need(sum(pages.values()) == baseline["ticks"] - 1)
    need(
        sum(int(k) * v for k, v in pages.items()) + c["pages"] == baseline["deltaPages"]
    )
    need(extra["schedules"] == len(gap.STARTS))
    for label in ("short", "long"):
        need(
            extra["captures"][label] == [data["all"]["hits"][label + d] for d in DELAYS]
        )
    for missing in gap.RUNS:
        stats = extra["outages"][str(missing)]
        for low, high, total in stats.values():
            need(0 <= low * extra["schedules"] <= total <= high * extra["schedules"])
        if missing < gap.DEPTH:
            need(stats["requests"][:2] == [baseline["deltaPages"]] * 2)
            for label in ("short", "long"):
                need(stats[label] == stats[label + "NoHistory"])
        else:
            need(stats["requests"][0] > baseline["deltaPages"])
            need(stats["burst"][:2] == [gap.PAGES] * 2)


def summarize(data):
    verify(data)
    verify_gap(data, json.loads(GAP.read_bytes()))
    versions = data["catalog"]["pages"]
    return {
        "baseline": wire.PIN,
        "plan": PLAN_PIN,
        "extension": EXTRA_PIN,
        "measured": RAW_PIN,
        "gapPlan": GAP_PLAN_PIN,
        "outages": GAP_PIN,
        "outageEngine": digest(Path(gap.__file__)),
        "projection": digest(Path(source.__file__)),
        "engine": digest(source.REDUCER),
        "peakPagesPerDelta": (data["delta"]["peak1"] + 99) // 100,
        "fullRestorePages": versions,
        "retainedAtLag": {
            str(depth): [lag for lag in (5, 15, 30) if lag // 5 < depth]
            for depth in (1, 2, 4, 8)
        },
        "comparisons": {
            split: {
                method: {key: comparison(data[split][method][key]) for key in OWNERS}
                for method in ("short", "long")
            }
            for split in source.SPLITS
        },
    }


def frozen():
    need(
        digest(PLAN) == PLAN_PIN
        and digest(EXTRA) == EXTRA_PIN
        and digest(RAW) == RAW_PIN
        and digest(GAP_PLAN) == GAP_PLAN_PIN
        and digest(GAP) == GAP_PIN
    )
    data = json.loads(RAW.read_bytes())
    need(summarize(data) == json.loads(OUT.read_bytes()))
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, metavar="COSMETICS_FOLDER")
    parser.add_argument(
        "--trace", action="store_true", help="Check local FirstWire trace"
    )
    args = parser.parse_args()
    data = frozen()
    if args.raw:
        need(source.capture(args.raw) == data)
    if args.trace:
        need(gap.capture() == json.loads(GAP.read_bytes()))
    print(
        "split duration operators watches byProduct custom100 fixed100 indexAndPages delta"
    )
    for split in source.SPLITS:
        for policy in ("short", "long"):
            for number in OWNERS:
                row = data[split][policy][number]
                print(
                    split,
                    policy,
                    number,
                    row["watches"],
                    row["items"],
                    row["batches"],
                    row["groups"],
                    comparison(row)["indexedRequests"],
                    row["deltaPages"],
                )


if __name__ == "__main__":
    main()
