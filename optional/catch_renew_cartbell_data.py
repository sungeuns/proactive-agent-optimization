"""Time at risk on historical price traces. No messages or screens are created."""

import argparse
import json
from bisect import bisect_right
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import accumulate, pairwise
from multiprocessing import get_context
from pathlib import Path
from typing import NamedTuple
from unittest.mock import patch

from . import catch_renew_quietbell_data as base

cross = base.cross
data = cross.data
ROOT = base.ROOT
PLAN = ROOT / "research/catch-renew-cartbell-data-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-cartbell-data.json"
PIN = "1a302f71ae1ad4006246f751b751db5925c25779e193744c71aaa8247ff80076"
HOLDS = (2000, 30000, 300000, 3600000, 86400000)
KINDS = ("lower", "higher", "over", "unknown")
LEADS = (250, 1000, 5000)
FIXED = (100, 2000)
PARTS = (1, 4, 16)
NEVER = 10**15


def check(ok):
    if not ok:
        raise ValueError("inconsistent withdrawal evidence")


class Card(NamedTuple):
    horizon: int
    change: int
    kind: str
    board: int
    risk: int
    delay: int
    missing: bool
    peers: tuple = (NEVER,) * len(PARTS)


def deadline(times, now):
    i = bisect_right(times, now)
    return times[i] - now if i < len(times) else NEVER


def classify(price, after, cap):
    if after is None:
        return "unknown"
    if after > cap:
        return "over"
    return "higher" if price < after else "lower"


def adverse(series):
    return sorted(
        {
            t
            for seq in series
            for (_, p), (t, q) in pairwise(seq)
            if p and (q is None or q > p)
        }
    )


def cards(series, orders, horizon, delays, audit):
    """Times below are relative to successful confirmation, in milliseconds."""
    board = sorted({t for seq in series for t, _ in seq[1:]})
    risk = adverse(series)
    subs = {
        width: [adverse(series[k : k + width]) for k in range(0, len(series), width)]
        for width in PARTS
    }
    risk_set = set(risk)
    audit.update(
        items=len(series),
        releases=len(board),
        riskReleases=len(risk),
        changes=sum(len(s) - 1 for s in series),
    )
    for pos, (rows, order) in enumerate(zip(series, orders, strict=True)):
        peers = [subs[w][pos // w] for w in PARTS]
        cap = max(1, rows[0][1] * 99 // 100)
        for event in base.episodes(rows, cap):
            now = event.start + 1000
            audit["entries"] += 1
            audit["riskAtEntry"] += event.start in risk_set
            if event.end is not None and now >= event.end:
                audit["earlyExit"] += 1
                continue
            if now >= horizon:
                audit["truncated"] += 1
                continue
            audit["cards"] += 1
            audit["riskAtValidEntry"] += event.start in risk_set
            for width, times in zip(PARTS, peers, strict=True):
                audit[f"riskAtValid{width}"] += deadline(times, event.start - 1) == 1
            i = bisect_right(rows, now, key=lambda row: row[0]) - 1
            change, kind = NEVER, "censored"
            if i + 1 < len(rows):
                t, q = rows[i + 1]
                change = t - now
                kind = classify(rows[i][1], q, cap)
            seed = data.digest(f"cart/{order}/{event.start}".encode())
            d = delays[int(seed[:16], 16) % len(delays)]
            yield Card(
                horizon - now,
                change,
                kind,
                deadline(board, now),
                deadline(risk, now),
                d,
                int(seed[-1], 16) % 2 == 1,
                tuple(deadline(times, now) for times in peers),
            )


def policies(card):
    c, d = card.change, card.delay
    yield "post", c + d
    for lead in LEADS:
        cut = c + d - lead
        yield f"early{lead}", cut
        yield f"timed{lead}", max(c, cut)
    yield "missing", c + d if card.missing else c + d - 1000
    yield "board", card.board + d - 1000
    yield "riskBoard", min(c + d, card.risk + d - 1000)
    for width, next_ in zip(PARTS, card.peers, strict=True):
        yield f"risk{width}", min(c + d, next_ + d - 1000)
    for lag in FIXED:
        yield f"postFixed{lag}", c + lag
        yield f"earlyFixed{lag}", c + lag - 1000


class Distribution:
    """Exact clamped positive-part sums over all confirmed delay samples."""

    def __init__(self, delays):
        self.values = delays
        self.n = len(delays)
        self.prefix = list(accumulate(delays, initial=0))

    def below(self, t):
        i = bisect_right(self.values, t)
        return i * t - self.prefix[i]

    def above(self, t):
        return self.prefix[-1] - self.n * t + self.below(t)

    def apply(self, table, card, hold):
        c = card.change
        end = min(hold, card.horizon)
        if c >= end + max(LEADS):
            return
        for lead in (0, *LEADS):
            z = table[str(lead)]
            # Lost = clamp(lead - (change - good) - delay, 0, good).
            # Old = clamp(delay - lead, 0, max(0, end - change)).
            z["lostMs"] += self.below(lead - max(c - end, 0)) - self.below(lead - c)
            if c >= end:
                continue
            old = self.above(lead) - self.above(lead + end - c)
            z["oldMs"] += old
            z["old"] += self.n - bisect_right(self.values, lead)
            if card.kind in ("over", "unknown"):
                z[card.kind + "Ms"] += old


def blank():
    dummy = Card(1, 1, "over", 1, 1, 1, False)
    return {
        "allDelays": {
            str(lead): Counter(lostMs=0, oldMs=0, old=0, overMs=0, unknownMs=0)
            for lead in (0, *LEADS)
        },
        "window": Counter(
            cards=0,
            truncated=0,
            validMs=0,
            possibleMs=0,
            readable=0,
            lateStarts=0,
            allStarts=0,
            missedWarnings=0,
            falsePool=0,
            falseMs=0,
            restoreMs=0,
            **dict.fromkeys(KINDS, 0),
        ),
        "arms": {
            name: Counter(
                lostMs=0,
                oldMs=0,
                old=0,
                lost=0,
                blocked=0,
                readable=0,
                overMs=0,
                unknownMs=0,
            )
            for name, _ in policies(dummy)
        },
    }


def tally(out, card, hold, cuts):
    """Counterfactual stop at arrival, bounded by the observed horizon."""
    c = card.change
    end = min(card.horizon, hold)
    good = min(c, end)
    w = out["window"]
    w["cards"] += 1
    w["truncated"] += card.horizon < hold
    w["validMs"] += good
    w["possibleMs"] += end - good
    w["readable"] += good >= 1000
    w["allStarts"] += min(c, card.horizon)
    if c < card.horizon:
        w["lateStarts"] += min(c, hold - 1)
    if c < end:
        w[card.kind] += 1
        w["missedWarnings"] += card.missing
    elif end == hold:
        # Only fully followed, unchanged cards in the independent false-alert arm.
        w["falsePool"] += 1
        w["falseMs"] += hold // 2
        w["restoreMs"] += min(hold // 2, 1000)
    for name, cut in cuts:
        z = out["arms"][name]
        if cut >= end:
            stop = end
        else:
            stop = max(0, cut)
        lost = max(0, good - stop)
        old = max(0, stop - c)
        z["lostMs"] += lost
        z["oldMs"] += old
        z["old"] += old > 0
        z["lost"] += lost > 0
        z["blocked"] += stop == 0
        z["readable"] += min(good, stop) >= 1000
        if card.kind == "over":
            z["overMs"] += old
        elif card.kind == "unknown":
            z["unknownMs"] += old


def analyze(name, items, clock, delays):
    horizon = clock.at(clock.duration) - clock.origin
    items.sort()
    distribution = Distribution(delays)
    audit = Counter(
        items=0,
        changes=0,
        releases=0,
        riskReleases=0,
        entries=0,
        riskAtEntry=0,
        riskAtValidEntry=0,
        **{f"riskAtValid{w}": 0 for w in PARTS},
        earlyExit=0,
        truncated=0,
        cards=0,
    )
    windows = {str(hold): blank() for hold in HOLDS}
    for start in range(0, len(items), 64):
        block = items[start : start + 64]
        series = [[(clock.at(t) - clock.origin, p) for t, p in k.prices] for k in block]
        for card in cards(series, [k.order for k in block], horizon, delays, audit):
            cuts = tuple(policies(card))
            for hold in HOLDS:
                table = windows[str(hold)]
                tally(table, card, hold, cuts)
                distribution.apply(table["allDelays"], card, hold)
    return {"audit": audit, "windows": windows}


def market(folder, name, delays):
    # Isolated spawned worker, same source selection and timestamps as 324.
    with patch.object(
        base, "analyze", lambda key, items, clock: analyze(key, items, clock, delays)
    ):
        return base.market(folder, name)


def sources():
    text = Path(__file__).read_bytes()
    tag = f'PIN = "{PIN}"'.encode()
    check(text.count(tag) == 1)
    src = base.sources()
    desc = "Simulated stale price risk after confirmed entries, timed and untimed withdrawal, missed and false signals."
    return {
        "script": data.digest(text.replace(tag, b"PIN = " + b'""')),
        "plan": data.digest(PLAN.read_bytes()),
        "extension": data.digest(
            PLAN.with_name("catch-renew-cartbell-data-extension.ko.md").read_bytes()
        ),
        "inputs": {n: v | {"changes": desc} for n, v in src["inputs"].items()},
        "network": cross.spot.sources()["network"]
        | {
            "changes": "Ceiling to ms, paired empirical distribution and deterministic individual sampling for hypothetical notification delays."
        },
        "readers": src["readers"]
        | {
            m.__name__: data.digest(Path(m.__file__).read_bytes())
            for m in (base, cross.spot.net)
        },
        "holds": list(HOLDS),
        "leads": list(LEADS),
        "fixed": list(FIXED),
    }


def raw(folder):
    delays, network = cross.spot.delays(folder)
    with ProcessPoolExecutor(max_workers=3, mp_context=get_context("spawn")) as pool:
        jobs = {name: pool.submit(market, folder, name, delays) for name in cross.FEEDS}
        return {
            "sources": sources(),
            "network": network,
            "markets": {name: job.result() for name, job in jobs.items()},
        }


def verify_window(table, hold, count, samples):
    ref = blank()
    w, a = table["window"], table["arms"]
    check(w.keys() == ref["window"].keys() and a.keys() == ref["arms"].keys())
    base.natural(w)
    n = sum(w[k] for k in KINDS)
    check(w["cards"] == count and w["readable"] <= count)
    check(w["missedWarnings"] <= n <= count - w["falsePool"] <= n + w["truncated"])
    check(
        w["lateStarts"] <= w["allStarts"]
        and w["falseMs"] == w["falsePool"] * (hold // 2)
    )
    check(w["restoreMs"] == w["falsePool"] * 1000)
    check(
        (count - w["truncated"]) * hold
        <= w["validMs"] + w["possibleMs"]
        <= count * hold
    )
    for key, z in a.items():
        check(z.keys() == ref["arms"][key].keys())
        base.natural(z)
        check(z["overMs"] + z["unknownMs"] <= z["oldMs"] <= w["possibleMs"])
        check(z["old"] <= n and z["blocked"] <= z["lost"] <= count - z["old"])
        check(z["lostMs"] <= w["validMs"] and z["readable"] <= w["readable"])
        check(z["lostMs"] >= z["lost"] and z["oldMs"] >= z["old"])
        if key.startswith(("post", "timed")):
            check(z["lostMs"] == 0 and z["readable"] == w["readable"])
        if key.startswith("post"):
            check(z["old"] == n)
    dist = table["allDelays"]
    check(
        dist.keys() == ref["allDelays"].keys()
        and dist["0"]["old"] == n * samples
        and dist["0"]["lostMs"] == 0
    )
    z = dist["0"]
    for key in map(str, (0, *LEADS)):
        t = dist[key]
        base.natural(t)
        check(
            t["old"] <= z["old"]
            and t["overMs"] + t["unknownMs"]
            <= t["oldMs"]
            <= z["oldMs"]
            <= w["possibleMs"] * samples
        )
        check(z["lostMs"] <= t["lostMs"] <= w["validMs"] * samples)
        z = t
    for left, right in pairwise(["risk1", "risk4", "risk16", "riskBoard", "board"]):
        check(
            a[left]["lostMs"] <= a[right]["lostMs"]
            and a[left]["oldMs"] >= a[right]["oldMs"]
        )
    previous = a["post"]
    for lead in LEADS:
        v = a[f"early{lead}"]
        t = a[f"timed{lead}"]
        check(v["oldMs"] == t["oldMs"] <= previous["oldMs"])
        check(v["old"] == t["old"] <= previous["old"])
        check(v["lostMs"] >= previous["lostMs"])
        previous = v
    check(a["early1000"]["oldMs"] <= a["missing"]["oldMs"] <= a["post"]["oldMs"])
    check(a["missing"]["lostMs"] <= a["early1000"]["lostMs"] <= a["board"]["lostMs"])
    check(a["board"]["oldMs"] <= a["riskBoard"]["oldMs"] <= a["post"]["oldMs"])
    check(a["board"]["lostMs"] >= a["riskBoard"]["lostMs"])
    check(a["earlyFixed100"]["oldMs"] == a["earlyFixed2000"]["lostMs"] == 0)


def verify(doc):
    check(
        doc["sources"] == sources() and doc["network"] == cross.spot.read()["network"]
    )
    prior = base.read()["markets"]
    check(doc["markets"].keys() == prior.keys())
    for key, src in doc["markets"].items():
        check(
            src["audit"] == prior[key]["audit"]
            and src["groups"].keys() == prior[key]["groups"].keys()
        )
        for name, g in src["groups"].items():
            old = prior[key]["groups"][name]
            a = g["audit"]
            base.natural(a)
            for k in ("items", "changes", "releases"):
                check(a[k] == old["audit"][k])
            check(a["riskReleases"] <= a["releases"])
            expected = old["delays"]["99"]["1000"]
            check(
                a["cards"] == expected["valid"] and a["earlyExit"] == expected["closed"]
            )
            check(
                a["truncated"] == expected["truncated"]
                and a["entries"] == a["cards"] + a["earlyExit"] + a["truncated"]
            )
            check(a["riskAtValidEntry"] <= a["riskAtEntry"] <= a["entries"])
            check(
                a["riskAtValid1"]
                == 0
                <= a["riskAtValid4"]
                <= a["riskAtValid16"]
                <= a["riskAtValidEntry"]
            )
            check(g["windows"].keys() == set(map(str, HOLDS)))
            earlier = None
            for hold in HOLDS:
                current = g["windows"][str(hold)]
                verify_window(current, hold, a["cards"], doc["network"]["timed"])
                w = current["window"]
                if earlier:
                    check(w["allStarts"] == earlier["allStarts"])
                    for field in (
                        *KINDS,
                        "lateStarts",
                        "possibleMs",
                        "validMs",
                        "truncated",
                    ):
                        check(w[field] >= earlier[field])
                earlier = w


def read():
    content = OUT.read_bytes()
    check(data.digest(content) == PIN)
    doc = json.loads(content)
    verify(doc)
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path, default=ROOT / "artifacts")
    parser.add_argument("--raw", action="store_true")
    args = parser.parse_args()
    doc = read()
    if args.raw:
        check(raw(args.archives) == doc)
    for src in doc["markets"].values():
        for name, group in src["groups"].items():
            windows = group["windows"]
            a = windows["3600000"]["arms"]
            print(
                name,
                group["audit"]["cards"],
                "changes within",
                *[
                    f"{h // 1000}s={windows[str(h)]['arms']['post']['old']}"
                    for h in HOLDS
                ],
                "1h saved/lost ms (1s early)",
                a["post"]["oldMs"] - a["early1000"]["oldMs"],
                a["early1000"]["lostMs"],
            )


if __name__ == "__main__":
    main()
