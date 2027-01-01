"""PriceCatcher budget crossings under paired, deterministic loss of price changes."""

import argparse
import hashlib
import json
from collections import Counter
from itertools import pairwise

from tools.sale_times import require, unique

from .basket_history import END, MONTHS, ROOT, SOURCES, load

OUT = ROOT / "results/lantern-flash-panel.json"
PLAN = ROOT / "research/lantern-flash-panel-plan.ko.md"
PLAN_PIN = "eab94bc601cc64fe2ded8f743d1898b37c60fa71ffcdd0e9a18fbc0d5813529b"
PIN = "d5dccf2c6e0c3f0edd11f786522cd346a5a858c165837acd5a883af2c302d152"
CREDIT = {
    "publisher": "KPDN and DOSM, Malaysia",
    "source": "https://data.gov.my/data-catalogue/pricecatcher",
    "license": "https://creativecommons.org/licenses/by/4.0/",
    "changes": "Days 14–30, synthetic opt-in unit price limits, observed daily entries and simulated loss. Aggregate counts only.",
}
LIMITS = (95, 90)
# A phase marks the first lost observation among non-equal adjacent prices.
LOSS = {"none": (1, 0), "oneOfFour": (4, 1), "twoOfEight": (8, 2)}
ARMS = ("all", "allSafe", "current", "currentSafe", "every", "lookup", "pair")
COUNTS = (
    "opportunities",
    "first",
    "lost",
    "afterLoss",
    "changes",
    "drops",
    "deliveredChanges",
    "deliveredDrops",
    "lookups",
)
SCORES = ("correct", "wrong", "duplicate", "afterLossCorrect")


def natural(v):
    return type(v) is int and v >= 0


def empty():
    return {
        "counts": dict.fromkeys(COUNTS, 0),
        "arms": {k: dict.fromkeys(SCORES, 0) for k in ARMS},
    }


def streams(line):
    """Keep changes and fresh post-gap baselines only. No synthetic missing values."""
    require(len(line) > 0 and line[0] > 0 and all(natural(n) for n in line))
    events = []
    adj = 0
    for old, new in pairwise(line):
        if old and new:
            adj += 1
        if new and new != old:
            events.append((old, new))
    return adj, events


def observe(result, start, events, n, pct, loss, phase):
    """All arms see the same losses. No reader gets the truth except when explicitly bought."""
    period, width = LOSS[loss]
    require(0 <= phase < period and pct in LIMITS and natural(n) and n > 0)
    cap = start * pct // 100
    last_change = last_drop = start
    change_gap = drop_gap = seen = False
    notified = set()
    seq = 0
    counts = result["counts"]
    for old, new in events:
        if not old:
            last_change = last_drop = new
            change_gap = drop_gap = False
            notified.clear()
            continue
        counts["changes"] += n
        down = new < old
        fits = new <= cap
        if not fits:
            notified.clear()
        target = fits and cap < old
        if target:
            counts["opportunities"] += n
            if not seen:
                counts["first"] += n
            seen = True
        if down:
            counts["drops"] += n
        lost = (seq - phase) % period < width
        seq += 1
        if lost:
            counts["lost"] += n * target
            change_gap = True
            drop_gap |= down
            continue
        counts["deliveredChanges"] += n
        counts["deliveredDrops"] += n * down
        if fits:
            after = target and drop_gap
            counts["afterLoss"] += n * after
            choices = []
            if last_change > cap:
                choices.append("all")
                if not change_gap:
                    choices.append("allSafe")
            if down:
                choices.append("every")
                if last_drop > cap or new == cap:
                    choices.append("current")
                if (not drop_gap and last_drop > cap) or new == cap:
                    choices.extend(("currentSafe", "lookup"))
                else:
                    counts["lookups"] += n
                    if old > cap:
                        choices.append("lookup")
                if old > cap:
                    choices.append("pair")
            for key in choices:
                arm = result["arms"][key]
                if target:
                    arm["correct"] += n
                    arm["afterLossCorrect"] += n * after
                else:
                    arm["wrong"] += n
                    arm["duplicate"] += n * (key in notified)
                notified.add(key)
        last_change = new
        change_gap = False
        if down:
            last_drop = new
            drop_gap = False


def summarize(lines):
    trials = {
        str(pct): {
            name: [empty() for _ in range(period)] for name, (period, _) in LOSS.items()
        }
        for pct in LIMITS
    }
    adjacent = returns = 0
    for line, n in lines.items():
        adj, events = streams(line)
        adjacent += adj * n
        returns += sum(old == 0 for old, _ in events) * n
        if not events:
            continue
        for pct in LIMITS:
            for loss, phases in trials[str(pct)].items():
                for phase, result in enumerate(phases):
                    observe(result, line[0], events, n, pct, loss, phase)
    return {"adjacent": adjacent, "returns": returns, "trials": trials}


def package(months):
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN)
    return {
        "credit": CREDIT,
        "planSha256": PLAN_PIN,
        "sourceSha256": MONTHS,
        "days": [14, 14 + END],
        "loss": LOSS,
        "months": months,
    }


def replay():
    months = {}
    for month in MONTHS:
        groups, meta = load(SOURCES / f"pricecatcher_{month}.csv", month)
        meta["missing_days"] = {str(k): v for k, v in meta["missing_days"].items()}
        lines = Counter()
        for group in groups:
            lines.update(group)
        require(sum(lines.values()) == meta["observed_on_14th"])
        months[month] = {"input": meta, **summarize(lines)}
    return package(months)


def score_valid(result):
    c = result["counts"]
    a = result["arms"]
    require(set(c) == set(COUNTS) and set(a) == set(ARMS))
    require(all(natural(x) for x in c.values()))
    arrived = c["opportunities"] - c["lost"]
    require(c["first"] <= c["opportunities"] <= c["drops"] <= c["changes"])
    require(c["afterLoss"] <= arrived <= c["deliveredDrops"] <= c["drops"])
    require(
        c["lost"]
        <= c["drops"] - c["deliveredDrops"]
        <= c["changes"] - c["deliveredChanges"]
    )
    require(c["lookups"] <= c["deliveredDrops"] <= c["deliveredChanges"])
    for arm, x in a.items():
        require(set(x) == set(SCORES) and all(natural(n) for n in x.values()))
        require(x["duplicate"] <= x["wrong"] and x["correct"] <= arrived)
        require(x["afterLossCorrect"] <= min(x["correct"], c["afterLoss"]))
        require(
            x["correct"] + x["wrong"]
            <= c["deliveredChanges" if arm.startswith("all") else "deliveredDrops"]
        )
    for key in ("allSafe", "currentSafe", "lookup", "pair"):
        require(a[key]["wrong"] == 0)
    require(
        a["pair"] == a["lookup"] and a["pair"]["afterLossCorrect"] == c["afterLoss"]
    )
    require(a["pair"]["correct"] == a["every"]["correct"] == arrived)
    require(a["allSafe"]["correct"] <= a["all"]["correct"])
    require(a["currentSafe"]["correct"] <= a["current"]["correct"])
    require(
        c["lookups"] + a["currentSafe"]["correct"]
        == a["every"]["correct"] + a["every"]["wrong"]
    )


def validate(months):
    require(set(months) == set(MONTHS))
    for panel in months.values():
        meta = panel["input"]
        n = meta["observed_on_14th"]
        require(0 < meta["sellers"] <= n <= meta["source_rows"])
        require(n == sum(meta["missing_days"].values()))
        missed = sum(int(k) * v for k, v in meta["missing_days"].items())
        require(
            0 <= panel["returns"] <= missed
            and panel["adjacent"] + panel["returns"] + missed == END * n
        )
        trials = panel["trials"]
        require(set(trials) == set(map(str, LIMITS)))
        shape = None
        for by_loss in trials.values():
            require(set(by_loss) == set(LOSS))
            baseline = by_loss["none"][0]
            orig = baseline["counts"]
            require(orig["changes"] <= panel["adjacent"] and not orig["afterLoss"])
            require(
                baseline["arms"]["all"]
                == baseline["arms"]["allSafe"]
                == baseline["arms"]["pair"]
            )
            require(baseline["arms"]["current"] == baseline["arms"]["currentSafe"])
            for name, (period, width) in LOSS.items():
                phases = by_loss[name]
                require(len(phases) == period)
                for row in phases:
                    score_valid(row)
                    require(
                        all(
                            row["counts"][k] == orig[k]
                            for k in ("changes", "drops", "opportunities", "first")
                        )
                    )
                for got, total in (
                    ("deliveredChanges", "changes"),
                    ("deliveredDrops", "drops"),
                    ("lost", "opportunities"),
                ):
                    factor = width if got == "lost" else period - width
                    require(
                        sum(t["counts"][got] for t in phases) == factor * orig[total]
                    )
            observed = [
                tuple(
                    t["counts"][k]
                    for k in ("changes", "drops", "deliveredChanges", "deliveredDrops")
                )
                for name in LOSS
                for t in by_loss[name]
            ]
            require(shape is None or observed == shape)
            shape = observed


def canonical(data):
    return (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode()


def verify():
    raw = OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN)
    data = json.loads(raw, object_pairs_hook=unique)
    require(canonical(package(data["months"])) == raw)
    validate(data["months"])
    return data


def aggregate(groups):
    totals = empty()
    for row in groups:
        for k, v in row["counts"].items():
            totals["counts"][k] += v
        for arm, values in row["arms"].items():
            for k, v in values.items():
                totals["arms"][arm][k] += v
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    doc = verify()
    if args.replay:
        require(canonical(doc) == canonical(replay()))
    for pct in LIMITS:
        for loss in LOSS:
            summary = aggregate(
                t
                for panel in doc["months"].values()
                for t in panel["trials"][str(pct)][loss]
            )
            print(
                pct,
                loss,
                summary["counts"],
                {k: v["correct"] for k, v in summary["arms"].items()},
            )
