"""Compare two seven-day visits against forward notices and undisclosed item starts."""

import json
import sys
from collections import Counter, defaultdict
from datetime import date
from itertools import combinations
from pathlib import Path

from . import catch_window_history as prior

ROOT = prior.ROOT
FILE = ROOT / "results/measured/catch-gap-history.json"
PLAN = ROOT / "research/catch-gap-history-plan.ko.md"
HORIZON = 7
PAIRS = tuple(combinations(range(1, HORIZON + 1), 2))
PROFILES = ("item", "restricted")
GAP_RULES = ("gap2", "gap3", "open")
LABELS = (
    "pack",
    "retry",
    "fill",
    "fixed",
    "mon_thu",
    *GAP_RULES,
    "keep_early",
    "keep_late",
    "oracle",
    "instant",
)
DAY, need, mask = prior.DAY, prior.need, prior.mask
serialize = prior.serialize


def sources():
    need(
        prior.digest(PLAN)
        == "0b53972595add6e1e4af19514ae7ed3bf2b90d0355d7cb86df9174212af9358f"
    )
    need(
        prior.digest(prior.FILE)
        == "d23a6fc4739a8df7507250c2aac50d661ab382c979ea91ae326159538c6d152b"
    )
    return {
        **prior.sources(),
        **{
            str(p.relative_to(ROOT)): prior.digest(p)
            for p in (Path(__file__), PLAN, prior.FILE)
        },
    }


def load(name):
    """Retain every branch at registration, even branches lacking item prices."""
    meta = json.loads(prior.panel.OUT.read_bytes())["source"][name]
    out = {}
    for rec in meta["files"]:
        v = rec["version"]
        folder = {"city_oct": "chime", "city_new": "catchup", "city_dec": "shift"}[name]
        if 690 <= v <= 694:
            folder = "rollcall"
        raw = ROOT / "artifacts" / f"{folder}-history" / f"citymarketshops-{v}.csv"
        rows = prior.Units()
        day, offers, audit = prior.panel.archive.read(raw, rows)
        need(rec == {k: audit[k] for k in rec if k != "version"} | {"version": v})
        rates = {
            (k, sku): (o.start, o.end, p, strict)
            for k, o in offers.items()
            for sku, (p, strict) in rows[k].items()
        }
        out[day] = ({k[:2] for k in offers}, rates)
    need(
        {str(d): len(branches) for d, (branches, _) in out.items()}
        == {d["date"]: d["branches"] for d in meta["days"]}
    )
    return out


def observe(table, anchor, cohort):
    roster, initial = table[anchor]
    watches, _ = prior.enroll(initial, anchor, HORIZON, cohort)
    predicted = defaultdict(Counter)
    for key, (start, end, _, _) in watches.items():
        span = prior.window(
            (start - anchor).days, min(HORIZON, (end - anchor).days - 1)
        )
        predicted[key[0][:2]][span] += 1
    # Attach later records only to the scorecard, never the forecast.
    present = Counter()
    targets = Counter()
    for step in range(1, HORIZON + 1):
        t = anchor + DAY * step
        branches, rates = table.get(t, ((), {}))
        for b in branches:
            present[b] |= 1 << (step - 1)
        for key, r in rates.items():
            if prior.accepted(r, cohort) and anchor < r[0] <= t < r[1]:
                targets[key, r[0], r[2]] |= 1 << (step - 1)
    observed = defaultdict(Counter)
    outside = 0
    for (key, start, price), ticks in targets.items():
        branch = key[0][:2]
        if branch not in roster:
            outside += 1
            continue
        ids = watches.get(key)
        match = ids is not None and ids[0] == start and ids[2] == price
        observed[branch][int(match), ticks] += 1
    blocks = []
    for b in roster:
        terms = sorted([span, n] for span, n in predicted[b].items())
        evidence = sorted(
            [flag, observed_days, n] for (flag, observed_days), n in observed[b].items()
        )
        blocks.append([present[b], terms, evidence])
    return {"outside": outside, "blocks": sorted(blocks)}


def extract():
    data = {}
    for name in prior.ANCHORS:
        table = load(name)
        data[name] = {
            str(t): {cohort: observe(table, t, cohort) for cohort in PROFILES}
            for t in sorted(table)
            if t + DAY * HORIZON <= max(table)
        }
        print("Transformed", name, flush=True)
    return data


def gaps(dates):
    a, b = dates
    return (a - 1, b - a - 1, HORIZON - b)


def gap_choice(terms, cap):
    def rank(days):
        m = mask(days)
        covered = sum(n for span, n in terms if m & span)
        skipped = gaps(days)
        return -covered, max(skipped), sum(g * g for g in skipped), days

    return min((d for d in PAIRS if max(gaps(d)) <= cap), key=rank)


def keep(pack, late):
    """Exploratory rule added *after* the primary results. Preserve the original dates."""

    def rank(days):
        skipped = gaps(days)
        return (
            max(skipped),
            sum(g * g for g in skipped),
            tuple(-d if late and pack else d for d in days),
        )

    return min((d for d in PAIRS if set(pack).issubset(d)), key=rank)


def allocate(terms, weekday):
    """No future observations or missing-date masks are accepted here."""

    def rank(days, retry=False):
        m = mask(days)
        total = sum(n for span, n in terms if m & span)
        twice = (
            sum(n for span, n in terms if (m & span).bit_count() == 2) if retry else 0
        )
        return -total, -twice, len(days), days

    options = [(), *prior.calendars(HORIZON, 2)]
    mon_thu = tuple(i for i in range(1, 8) if (weekday + i) % 7 in (0, 3))
    pack = min(options, key=rank)
    return {
        "pack": pack,
        "keep_early": keep(pack, False),
        "keep_late": keep(pack, True),
        "retry": min(options, key=lambda d: rank(d, True)),
        "fill": min(PAIRS, key=rank),
        "fixed": (2, 6),
        "mon_thu": mon_thu,
        "gap2": gap_choice(terms, 2),
        "gap3": gap_choice(terms, 3),
        "open": gap_choice(terms, 7),
    }


def score(block, days):
    present, terms, evidence = block
    m = mask(days)
    out = Counter(
        reads=len(days),
        empty=len(days) - (m & present).bit_count(),
        covered=sum(n for span, n in terms if m & span),
        hits=0,
        first=0,
        match=0,
        match_first=0,
    )
    for flag, ticks, n in evidence:
        if ticks & m:
            out["hits"] += n
            out["match"] += flag * n
            if m & (ticks & -ticks):
                out["first"] += n
                out["match_first"] += flag * n
    return out


def oracle(table, first=False):
    a, b = ("first", "hits") if first else ("hits", "first")
    return min(PAIRS, key=lambda pair: (-table[pair][a], -table[pair][b], pair))


def evaluate(case, weekday):
    total = Counter(
        branches=0,
        announced=0,
        targets=case["outside"],
        known=0,
        outside=case["outside"],
        no_plan=0,
    )
    scores = {label: Counter() for label in LABELS}
    pairs = {p: Counter() for p in PAIRS}
    for block in case["blocks"]:
        _, terms, evidence = block
        total.update(
            branches=1,
            announced=sum(n for _, n in terms),
            targets=sum(n for _, _, n in evidence),
            known=sum(flag * n for flag, _, n in evidence),
            no_plan=int(not terms),
        )
        selected = allocate(terms, weekday)
        by_pair = {p: score(block, p) for p in PAIRS}
        selected.update(oracle=oracle(by_pair), instant=oracle(by_pair, True))
        for label, days in selected.items():
            scores[label].update(
                by_pair[days] if len(days) == 2 else score(block, days)
            )
        for p in PAIRS:
            pairs[p].update(by_pair[p])
    return total, scores, pairs


def validate_case(case, ref, days, branches):
    need(
        set(case) == {"outside", "blocks"}
        and type(case["outside"]) is int
        and case["outside"] >= 0
    )
    blocks = case["blocks"]
    need(len(blocks) == branches and blocks == sorted(blocks))
    predicted = Counter()
    all_future = case["outside"]
    known = 0
    for present, terms, evidence in blocks:
        need(type(present) is int and present >= 0 and not present & ~days)
        need(terms == sorted(terms) and len({x[0] for x in terms}) == len(terms))
        need(
            evidence == sorted(evidence)
            and len({(s, t) for s, t, _ in evidence}) == len(evidence)
        )
        for span, n in terms:
            need(type(n) is type(span) is int and n > 0 and 0 < span <= 127)
            need(not ((span + (span & -span)) & span))
            predicted[span] += n
        match = 0
        for flag, ticks, n in evidence:
            need(type(flag) is type(ticks) is type(n) is int)
            need(
                flag in (0, 1) and 0 < ticks <= 127 and not (ticks & ~present) and n > 0
            )
            all_future += n
            match += flag * n
        need(match <= sum(n for _, n in terms))
        known += match
    expected = Counter()
    for group in ref["branches"]:
        for lo, hi, _, n in group:
            expected[prior.window(lo, hi)] += n
    need(
        predicted == expected
        and all_future == ref["future"]
        and known == ref["same_start"]
    )


def aggregate(cases, show_pairs):
    totals = Counter()
    scores = {key: Counter() for key in LABELS}
    pairs = {p: Counter() for p in PAIRS}
    for d, case in cases:
        t, s, b = evaluate(case, date.fromisoformat(d).weekday())
        totals.update(t)
        for k, series in scores.items():
            series.update(s[k])
        for p in PAIRS:
            pairs[p].update(b[p])
    totals["denominator_days"] = len(cases)
    best = oracle(pairs)
    first = oracle(pairs, True)
    for stat in list(scores.values()) + list(pairs.values()):
        need(
            0
            <= stat["match_first"]
            <= stat["match"]
            <= totals["known"]
            <= totals["targets"]
        )
        need(stat["first"] <= scores["instant"]["first"])
        need(
            stat["first"]
            <= stat["hits"]
            <= scores["oracle"]["hits"]
            <= totals["targets"] - totals["outside"]
        )
        need(
            stat["first"] - stat["match_first"]
            <= stat["hits"] - stat["match"]
            <= totals["targets"] - totals["known"]
        )
        need(stat["covered"] <= scores["pack"]["covered"] <= totals["announced"])
    return {
        "counts": dict(totals),
        "arms": {k: dict(v) for k, v in scores.items()},
        "best_pair": list(best),
        "first_pair": list(first),
        "pairs": {
            f"{i}-{j}": dict(pairs[i, j])
            for i, j in PAIRS
            if show_pairs or (i, j) in (best, first)
        },
    }


def summarize(data):
    ref = json.loads(prior.FILE.read_bytes())
    prior.verify(ref)
    meta = json.loads(prior.panel.OUT.read_bytes())["source"]
    need(set(data) == set(prior.ANCHORS))
    results = {}
    for name, anchor in prior.ANCHORS.items():
        baseline = ref["data"][name]["7"]
        dates = data[name]
        need(set(dates) == set(baseline))
        records = {
            date.fromisoformat(r["date"]): r["branches"] for r in meta[name]["days"]
        }
        for key, parts in dates.items():
            need(set(parts) == set(PROFILES))
            d = date.fromisoformat(key)
            seen = mask([(t - d).days for t in records if d < t <= d + 7 * DAY])
            for c in PROFILES:
                validate_case(parts[c], baseline[key][c], seen, records[d])
        results[name] = {}
        for c in PROFILES:
            results[name][c + "_anchor"] = aggregate([(anchor, dates[anchor][c])], True)
            results[name][c + "_rolling"] = aggregate(
                [(d, parts[c]) for d, parts in sorted(dates.items())], False
            )
    return results


def verify(doc):
    need(set(doc) == {"sources", "data", "summary"})
    need(doc["sources"] == sources())
    result = summarize(doc["data"])
    need(serialize(doc["summary"]) == serialize(result))
    return result


def main():
    args = sys.argv[1:]
    need(args in ([], ["--measure"], ["--replay"]))
    if args:
        before = sources()
        data = extract()
        doc = {"sources": before, "data": data, "summary": summarize(data)}
        verify(doc)
        if args == ["--measure"]:
            with FILE.open("x") as out:
                print(serialize(doc), file=out)
        else:
            need(serialize(doc) == serialize(json.loads(FILE.read_bytes())))
    views = verify(json.loads(FILE.read_bytes()))
    for name, view in views.items():
        r = view["item_anchor"]
        print(name, r["counts"], {k: v["hits"] for k, v in r["arms"].items()})


if __name__ == "__main__":
    main()
