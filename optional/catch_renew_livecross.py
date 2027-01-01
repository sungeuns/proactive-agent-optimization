"""Audit complete local runs using forward episode labels and conservative pixel spans."""

import json
import re
import sys
from collections import defaultdict
from itertools import pairwise
from statistics import median

from . import catch_renew_livecross_capture as capture
from . import catch_renew_readycast as study
from .catch_renew_readycast import exact, need, old, stamps

PINS = {
    "first": "2bf221da8e06f25806c23215cf787e25d030a19a4fdce8f36c9507a4a4852d50",
    "repeat": "7da0b0aebaade97f80135bffad344354a10c85317833c686082978f822365f59",
}
OUT = capture.ROOT / "results/measured/catch-renew-livecross.json"
H = [120000, 120000]
L = [89000, 89000]
CASES = {
    "baseline": [H],
    "single": [L],
    "reentry": [[100000, 100000], [96000, 91000], L],
    "cancel": [H, L, H],
    "other": [[89000, 120000], [89000, 118000], [89000, 118001], L],
    "restart": [H],
    "gap": [[None, 122000], L],
    "further": [H, [96000, 91000], L],
    "withdraw": [H, L],
    "return": [H, L],
    "older": [H, [89000, 120000], L],
}
ARMS = ("adjacent", "endpoints", "history", "archive")
CAPS = (100000, 99999, 95000, 90000)


def load(mode):
    raw = capture.path(mode).read_bytes()
    exact(old.lab.digest(raw), PINS[mode])
    doc = json.loads(raw, object_pairs_hook=old.lab.unique)
    exact(doc["sources"], capture.sources())
    need(old.lab.canonical(doc) == raw)
    return doc["trace"]


def eligibility(arm, name, who, revision, before):
    if who == 3 and name == "withdraw":
        return "inactive", None
    if before is None or (who == 3 and name == "return"):
        return "baseline", None
    seq = CASES[name]
    if arm == "adjacent" and len(seq) > 1:
        return "baseline", None
    if arm == "endpoints":
        seq = seq[-1:]
    cap = CAPS[who - 1]
    col = int(who == 4)
    entry = None
    prev = before[col]
    for i, price in enumerate(seq, revision - len(seq) + 1):
        value = price[col]
        if value is None or value > cap:
            entry = None
        elif prev is not None and prev > cap:
            entry = i
        prev = value
    return ("won", entry) if entry else ("quiet", None)


def pixels(record):
    screen = record["capture"]
    base = record["received"]
    exact(screen["start"], base)
    calls = {str(v["id"]): v["callback"][0] for v in record["results"] if v["emitted"]}
    exact(sorted(screen["events"]), sorted(calls))
    for k, (at, request, reply, ref) in screen["events"].items():
        exact(at, calls[k])
        stamps(base, at, request, reply, record["end"])
        need(type(ref) is int and ref > 0)
    unknown = [0] * 4
    wrong = [0] * 4
    spans = [[] for _ in range(4)]
    prior = [None] * 4
    last = base
    for sample in screen["frames"]:
        for i, (start, stop, label) in zip(range(4), sample, strict=True):
            stamps(last, start, stop, record["end"])
            last = stop
            need(label in ("blank", "exact", "wrong", "unknown"))
            unknown[i] += label == "unknown"
            wrong[i] += label == "wrong"
            if label != "exact":
                prior[i] = None
                continue
            key = str(i + 1)
            need(key in calls and stop >= calls[key])
            if start < calls[key]:
                unknown[i] += 1
                prior[i] = None
                continue
            if prior[i] is None or stop - prior[i] > 100000:
                spans[i].append([stop - base, start - base])
            else:
                spans[i][-1][1] = start - base
            prior[i] = start
    need(last >= base + 1570000)
    for i, runs in enumerate(spans):
        yield {
            "first": runs[0][0] if runs else None,
            "runs": len(runs),
            "wrong": wrong[i],
            "unknown": unknown[i],
            "samples": len(screen["frames"]),
            "timely": any(
                end - start >= 500000 and start + 500000 <= 800000
                for start, end in runs
            ),
        }


def inspect(doc, mode):
    exact(
        {k: v for k, v in doc.items() if k not in ("until", "runs", "templates")},
        {**old.host.EXPECTED, "sessions": 4, "mode": mode},
    )
    need(len(doc["templates"]) == 4)
    for templates in doc["templates"]:
        exact(sorted(templates.values()), ["blank", "exact", "wrong"])
        need(all(re.fullmatch("[a-f0-9]{64}", k) for k in templates))
    last = 0
    for arm, run in zip(
        ARMS if mode == "first" else reversed(ARMS), doc["runs"], strict=True
    ):
        exact(run["arm"], arm)
        before = None
        revision = 0
        previous = None
        names = [name for name in CASES if name != "older" or arm == "archive"]
        for name, row in zip(names, run["rows"], strict=True):
            prices = CASES[name]
            revision += len(prices)
            exact(
                [row["name"], row["prices"], row["price"], row["revision"]],
                [name, prices, prices[-1], revision],
            )
            stamps(
                last,
                row["start"],
                row["begin"],
                row["decoded"],
                row["filed"],
                row["end"],
            )
            last = row["end"]
            exact(row["begin"], row["received"])
            need(0 < row["bytes"] <= 65536 and 0 < row["stream"] <= 65536)
            if arm != "archive" or name == "baseline":
                exact(row["stream"], row["bytes"])
            times = row["times"]
            need(
                len(times) == len(prices) + int(previous is not None)
                and all(x < y for x, y in pairwise(times))
                and times[-1] < doc["until"]
            )
            if previous is not None:
                exact(times[0], previous)
            previous = times[-1]
            if name == "older":
                need(
                    times[-1] - times[-2] >= 3000
                    and row["begin"] - row["start"] >= 3000000
                )
            screen = name not in ("baseline", "restart")
            exact(row["capture"] is not None, screen)
            evidence = list(pixels(row)) if screen else [None] * 4
            units = []
            for who, (r, image) in enumerate(
                zip(row["results"], evidence, strict=True), 1
            ):
                state, entry = eligibility(arm, name, who, revision, before)
                gold = eligibility("history", name, who, revision, before)[1]
                exact(r.get("entry"), entry)
                study.result(
                    {k: v for k, v in r.items() if k != "entry"},
                    who,
                    state,
                    prices[-1],
                    row,
                    None,
                )
                if screen:
                    units.append(
                        {**image, "wanted": gold is not None, "sent": r["emitted"]}
                    )
            before = prices[-1]
            if screen:
                yield arm, name, row["bytes"], row["stream"], units


def summary(rows):
    units = [u for _, _, _, items in rows for u in items]
    seen = [u["first"] for u in units if u["first"] is not None and u["wanted"]]
    return {
        "opportunities": sum(u["wanted"] for u in units),
        "sent": sum(u["sent"] for u in units),
        "validTimely": sum(u["timely"] and u["wanted"] for u in units),
        "falseVisible": sum(not u["wanted"] and bool(u["runs"]) for u in units),
        "falseSent": sum(not u["wanted"] and u["sent"] for u in units),
        "extraRuns": sum(max(0, u["runs"] - 1) for u in units),
        "wrongSamples": sum(u["wrong"] for u in units),
        "unknownSamples": sum(u["unknown"] for u in units),
        "samples": sum(u["samples"] for u in units),
        "medianFirstUs": median(seen) if seen else None,
        "bytes": sum(b for _, b, _, _ in rows),
        "streamBytes": sum(b for _, _, b, _ in rows),
        "byCase": {
            k: [
                sum(u["wanted"] for name, _, _, us in rows if name == k for u in us),
                sum(
                    u["timely"] and u["wanted"]
                    for name, _, _, us in rows
                    if name == k
                    for u in us
                ),
            ]
            for k, _, _, _ in rows
        },
    }


def compute():
    groups = defaultdict(list)
    for mode in PINS:
        for arm, name, amount, stream, units in inspect(load(mode), mode):
            groups[arm if name != "older" else "over3s"].append(
                (name, amount, stream, units)
            )
    return {k: summary(rows) for k, rows in groups.items()}


if __name__ == "__main__":
    results = compute()
    raw = old.lab.canonical(results)
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
    for k, r in results.items():
        print(k, r["validTimely"], r["opportunities"], r["falseVisible"])
