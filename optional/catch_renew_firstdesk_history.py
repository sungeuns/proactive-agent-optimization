"""Audit catalog churn, key persistence and page costs against pinned prior records."""

import argparse
import json
from pathlib import Path

from . import catch_renew_firstdesk_history_follow as follow
from . import catch_renew_firstdesk_history_source as source
from . import catch_renew_firstdesk_history_trigger as trigger
from . import catch_renew_firststock_history as stock

ROOT = source.ROOT
OUT = ROOT / "results/catch-renew-firstdesk-history.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "8c10ae05b4ea6e7ca198d4a19b90104818462f034501bc928a86494e874eea1e"
MORE = RAW.with_name("catch-renew-firstdesk-history-follow.json")
EXTRA = "09adfb98803860ba0af58d7e6f2c35f6106e75210a6929497af982554197858d"
THIRD = RAW.with_name("catch-renew-firstdesk-history-trigger.json")
SIGNAL = "aa5e60bb852e80cf4cab07a87964f70c12ce023d1e51c63101defc4cae467fae"
need = source.need


def rate(a, b):
    return round(100 * a / b, 4) if b else None


def hit(v):
    return sum(v[1:])


def group_counts(counts, expected):
    need(set(counts) == set(expected.split()))
    need(all(type(v) is int and v >= 0 for v in counts.values()))


def verify_churn(c, b):
    group_counts(c, source.CHURN)
    need(c["union"] == b["products"] == c["start"] + c["newcomers"])
    need(c["permanent"] <= min(c["start"], c["end"]) <= c["union"])
    need(c["adjacent"] == b["panels"] - 1 and c["same"] <= c["adjacent"])
    need(1 <= c["exactFirst"] <= b["panels"])
    need(c["seen"] == b["slots"] - b["missing"] == c["matched"] + c["end"] + c["exits"])
    need(c["seen"] == c["matched"] + c["union"] + c["comeback"])
    need(c["ready"] == b["ready"] == c["seen"] - b["out"] - c["unclear"])
    need(c["missing"] == b["missing"] == b["unknown"] - c["unclear"])
    need(c["lookedUp"] == c["reentryReady"] + c["continuousReady"] <= c["ready"])
    need(c["reentryReady"] <= c["comeback"] and c["continuousReady"] <= c["matched"])
    need(c["ready"] - c["lookedUp"] <= c["union"])


def page_summary(p, c, b):
    need(set(p) == set(map(str, source.RATES)))
    report = {}
    for share, scenarios in p.items():
        need(set(scenarios) == set(map(str, source.WIDTHS)))
        result = {}
        for size, x in scenarios.items():
            k = int(size)
            group_counts(x, source.COST)
            need(x["ticks"] <= c["adjacent"])
            need(x["ready"] <= x["registered"] <= b["slots"] - c["union"])
            need(x["ticks"] <= x["custom"] <= x["stable"] <= x["registered"])
            need(
                x["registered"] <= x["custom"] * k < x["registered"] + k * x["ticks"]
                or x["ticks"] == x["registered"] == 0
            )
            need(x["registered"] <= x["stableRows"] <= k * x["stable"])
            need(x["ticks"] <= x["whole"] and x["fullRows"] <= k * x["whole"])
            need(x["oldReady"] <= x["oldRows"] <= x["oldPages"] * k)
            need(x["sameKey"] <= x["oldReady"] <= x["ready"] <= x["fullRows"])
            need(x["oldRows"] <= x["fullRows"] and x["oldPages"] <= x["registered"])
            need(
                x["oldReady"] - x["sameKey"]
                <= x["priorMissing"]
                <= x["ready"] - x["sameKey"]
            )
            if share == "100":
                need(x["registered"] == b["slots"] - c["union"])
                need(
                    x["ready"] == c["lookedUp"]
                    and x["priorMissing"] == c["reentryReady"]
                )
                need(x["custom"] == x["stable"])
            if size == "100":
                other = scenarios["10"]
                for key in ("ticks", "registered", "ready", "fullRows", "priorMissing"):
                    need(x[key] == other[key])
                for key in ("oldPages", "whole", "custom", "stable"):
                    need(x[key] <= other[key])
                for key in ("oldReady", "oldRows", "sameKey", "stableRows"):
                    need(x[key] >= other[key])
            result[size] = {
                "ready": x["ready"],
                "registered": x["registered"],
                "full": x["whole"],
                "previous": x["oldPages"],
                "permanentGroups": x["stable"],
                "target": x["custom"],
                "missed": x["ready"] - x["oldReady"],
                "movedAway": x["ready"] - x["priorMissing"] - x["sameKey"],
                "returnMissed": x["priorMissing"] - (x["oldReady"] - x["sameKey"]),
                "previousRecallPct": rate(x["oldReady"], x["ready"]),
                "fullOverTarget": round(x["whole"] / x["custom"], 4)
                if x["custom"]
                else None,
            }
        report[share] = result
    for size in map(str, source.WIDTHS):
        for key in (
            "registered",
            "custom",
            "ready",
            "oldPages",
            "oldReady",
            "stable",
            "whole",
        ):
            v = [p[str(r)][size][key] for r in source.RATES]
            need(v == sorted(v))
    return report


def check_matrix(matrix, actual):
    need(len(matrix) == 4)
    for i, row in enumerate(matrix):
        need(len(row) == 4 and sum(row) == actual[i])
        for j, k in enumerate(row):
            need(type(k) is int and k >= 0 and (not k or (j & i) == j))
    return {
        "exact": sum(matrix[i][i] for i in range(1, 4)),
        "partial": matrix[3][1] + matrix[3][2],
        "miss": sum(r[0] for r in matrix[1:]),
    }


def gap_summary(record, base):
    end = record["end"]
    group_counts(end, source.WORDS)
    need(
        end["starts"]
        == end["readyEnd"] + end["finalOff"] + end["finalMissing"] + end["finalUnclear"]
    )
    need(end["outOfRange"] == base["overLimit"])
    need({k: v for k, v in record["days"].items() if v} == base["spans"])
    cohorts = record["cohorts"]
    need(set(cohorts) == set(source.COHORTS))
    v = cohorts["all"]
    need(v == base["observed"] and cohorts["complete"] == base["complete"])
    need(sum(v) == end["readyEnd"] - end["outOfRange"])
    for row in cohorts.values():
        need(type(row) is list and len(row) == 4)
        need(all(type(x) is int and 0 <= x <= y for x, y in zip(row, v, strict=True)))
    for i in range(4):
        need(
            sum(
                cohorts[k][i]
                for k in ("complete", "onlyMissing", "onlyUnclear", "bothGaps")
            )
            == v[i]
        )
        need(
            cohorts["continuousKey"][i]
            == cohorts["complete"][i] + cohorts["onlyUnclear"][i]
        )
        need(
            cohorts["permanent"][i]
            <= min(cohorts["first"][i], cohorts["continuousKey"][i])
        )
        need(
            cohorts["exactRoster"][i]
            <= min(cohorts["continuousKey"][i], cohorts["endpointsMatch"][i])
        )
    missing = [x - y for x, y in zip(v, cohorts["continuousKey"], strict=True)]
    reset = check_matrix(record["reset"], v)
    need(reset["exact"] >= hit(cohorts["continuousKey"]))
    cadence = record["cadence"]
    need(set(cadence) == set(map(str, source.STRIDES)))
    samples = {k: check_matrix(matrix, v) for k, matrix in cadence.items()}
    prev = {"exact": hit(v), "miss": 0}
    for n in source.STRIDES:
        r = samples[str(n)]
        need(r["exact"] <= prev["exact"] and r["miss"] >= prev["miss"])
        need(sum(r.values()) == hit(v))
        prev = r
    return {
        "windows": sum(v),
        "supported": {key: hit(q) for key, q in cohorts.items()},
        "missingWindows": sum(missing),
        "supportedDespiteGap": hit(missing),
        "unsupportedReturn": sum(missing[:2]),
        "unsupportedOnly": missing[0],
        "newSinceStart": hit(v) - hit(cohorts["first"]),
        "resetAfterGap": reset,
        "stride": samples,
        "noFinalRow": end["finalMissing"],
    }


def additional(trial, group, reference):
    control = trial["control"]
    need(set(control) == {"empty", "nonempty"})
    current = group["windows"]["8"]
    for key, row in control.items():
        group_counts(row, follow.CONTROL)
        need(row["supports"] <= row["windows"] and row["resetLoss"] <= row["supports"])
        need(
            row["noOffEvidence"]
            <= row["unsupportedOnly"]
            <= row["unsupportedReturn"]
            <= row["gap"]
            <= row["windows"]
        )
        if key == "empty":
            need(row["windows"] == row["gap"])
            if not reference["input"]["empty"]:
                need(not any(row.values()))
    for k, target in {
        "windows": current["windows"],
        "supports": current["supported"]["all"],
        "gap": current["missingWindows"],
        "unsupportedOnly": current["unsupportedOnly"],
        "unsupportedReturn": current["unsupportedReturn"],
        "resetLoss": current["resetAfterGap"]["miss"],
    }.items():
        need(sum(r[k] for r in control.values()) == target)
    need(set(trial["watch"]) == set(map(str, source.RATES)))
    result = {}
    for share, metrics in trial["watch"].items():
        stale = group["pages"][share]["100"]
        need(0 <= metrics["afterEmpty"] <= stale["returnMissed"])
        stats = metrics["schedules"]
        need(set(stats) == set(map(str, follow.CADENCES)))
        limited = stats["1"]
        need(limited["directReads"] == limited["missedReady"] == limited["lost"] == 0)
        if share == "100":
            need(limited["ready"] == group["churn"]["ready"])
            need(limited["supported"] == current["supported"]["all"])
            need(stats["0"]["lost"] == current["newSinceStart"])
        prior = limited
        selections = {}
        for cadence in follow.CADENCES:
            r = stats[str(cadence)]
            group_counts(r, follow.METRICS)
            need(
                r["ready"] == limited["ready"]
                and r["supported"] == limited["supported"]
            )
            need(prior["lost"] <= r["lost"] <= r["supported"])
            need(prior["missedReady"] <= r["missedReady"] <= r["ready"])
            need(1 <= r["fullReads"] <= prior["fullReads"])
            need(r["directReads"] <= stale["target"])
            calls = r["fullReads"] + r["directReads"]
            selections[str(cadence)] = {
                "requests": calls,
                "fullOverMixed": round(limited["fullReads"] / calls, 4),
                "missedReady": r["missedReady"],
                "lost": r["lost"],
                "retainedPct": rate(r["supported"] - r["lost"], r["supported"]),
            }
            prior = r
        result[share] = {
            "possible": limited["supported"],
            "ready": limited["ready"],
            "afterEmpty": metrics["afterEmpty"],
            "every": selections,
        }
    need(len({x["every"]["1"]["requests"] for x in result.values()}) == 1)
    return {"control": control, "discovery": result}


def trigger_summary(trial, group, more):
    need(set(trial) == set(more["discovery"]))
    out = {}
    for share, modes in trial.items():
        need(set(modes) == set(trigger.MODES))
        d = more["discovery"][share]
        prior = {
            s: v["requests"]
            for s, v in d["every"].items()
            if not v["missedReady"] and not v["lost"]
        }
        fixed = min(prior.values())
        results = {}
        for mode, r in modes.items():
            group_counts(r, trigger.COUNTS)
            need(
                r["lost"] <= min(r["missedReady"], d["possible"])
                and r["missedReady"] <= d["ready"]
            )
            need(r["triggered"] <= r["signalReads"])
            if mode == "registered":
                need(r["fullReads"] == r["signalReads"] == 0)
            else:
                n = group["churn"]["adjacent"]
                regular = n // 16 if mode.endswith("16") else 0
                need(r["signalReads"] == n - regular)
                need(
                    1 + regular + r["triggered"]
                    <= r["fullReads"]
                    <= d["every"]["1"]["requests"]
                )
                fixed_key = "16" if regular else "0"
                baseline = d["every"][fixed_key]
                need(
                    r["missedReady"] <= baseline["missedReady"]
                    and r["lost"] <= baseline["lost"]
                )
            if not mode.startswith("lagged"):
                need(r["missedReady"] == 0)
            calls = r["fullReads"] + r["directReads"] + r["signalReads"]
            results[mode] = {
                "requests": calls,
                "fixedMinusRequests": fixed - calls,
                "triggered": r["triggered"],
                "missedReady": r["missedReady"],
                "lost": r["lost"],
            }
        out[share] = {"cheapestLosslessFixed": fixed, "modes": results}
    return out


def summarize(data, extra, signal):
    need(
        signal["sources"] == trigger.pins()
        and set(signal["markets"]) == set(data["markets"])
    )
    need(
        extra["sources"] == follow.pins()
        and set(extra["markets"]) == set(data["markets"])
    )
    raw = stock.frozen()[0]
    need(data["sources"] == source.sources())
    need(set(data["markets"]) == set(raw["markets"]))
    groups = {}
    lines = 0
    for name, sample in raw["markets"].items():
        study = data["markets"][name]
        need(
            study["lines"] == sample["lines"]
            and set(study["stores"]) == set(sample["stores"])
        )
        need(set(extra["markets"][name]) == set(study["stores"]))
        need(set(signal["markets"][name]) == set(study["stores"]))
        lines += study["lines"]
        for key, current in study["stores"].items():
            base = sample["stores"][key]
            c = current["churn"]
            need(current["input"] == base["input"])
            verify_churn(c, base["counts"])
            pages = page_summary(current["pages"], c, base["counts"])
            need(set(current["windows"]) == set(base["gaps"]))
            windows = {
                g: gap_summary(m, base["gaps"][g])
                for g, m in current["windows"].items()
            }
            group = {"churn": c, "pages": pages, "windows": windows}
            more = additional(extra["markets"][name][key], group, current)
            scenarios = trigger_summary(signal["markets"][name][key], group, more)
            groups[name + "-" + key] = group | more | {"enrollment": scenarios}
    return {
        "signal": SIGNAL,
        "caveat": "Report unsupported returns separately for windows crossing an entirely empty channel and all other windows. Prior-page geometry excludes discovery. Enrollment models explicit ID registration or a hypothetical external discovery signal.",
        "source": PIN,
        "follow": EXTRA,
        "reference": stock.PIN,
        "sourceRows": lines,
        "pairs": sum(
            item["windows"] for s in groups.values() for item in s["windows"].values()
        ),
        "scope": "Partial public product observations. Overlapping windows, modeled ID grouping and page reads. No individual watches or measured alerts.",
        "groups": groups,
    }


def frozen():
    need(source.previous.sha(RAW) == PIN)
    need(source.previous.sha(MORE) == EXTRA)
    need(source.previous.sha(THIRD) == SIGNAL)
    return (
        json.loads(RAW.read_bytes()),
        json.loads(MORE.read_bytes()),
        json.loads(THIRD.read_bytes()),
    )


def check():
    r = summarize(*frozen())
    need(r == json.loads(OUT.read_bytes()))
    return r


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--raw", type=Path, metavar="ARCHIVE_ROOT")
    args = p.parse_args()
    x = check()
    if args.raw:
        a, b, c = frozen()
        need(source.capture(args.raw) == a)
        need(follow.capture(args.raw) == b)
        need(trigger.capture(args.raw) == c)
    print("FirstDesk", x["sourceRows"], "rows", x["pairs"], "overlapping windows")
    print(
        "group supported first continuous unsupportedAcrossEmpty unsupportedOther missedEvery2"
    )
    for name, s in x["groups"].items():
        w = s["windows"]["8"]
        r = w["supported"]
        print(
            name,
            r["all"],
            r["first"],
            r["continuousKey"],
            s["control"]["empty"]["unsupportedReturn"],
            s["control"]["nonempty"]["unsupportedReturn"],
            w["stride"]["2"]["miss"],
        )


if __name__ == "__main__":
    main()
