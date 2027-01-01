"""Holdout comparison on December dates. References are translations, not carts."""

import sys
from collections import Counter
from functools import lru_cache

from . import catch_renew_dailywatch_prices as prior
from . import catch_renew_offercheck_prices as src
from .catch_renew_offercheck_prices import encode, need, tool

OUT = src.FILE.with_name("catch-renew-offercheck.json")
ARMS = ("unit", "buy", "previous", "english", "agree", "reference")


@lru_cache(maxsize=100000)
def price_choices(unit, labels):
    en, hant, hans = labels
    eng = tool.parse(0, en)
    chinese = [tool.parse(1, hant), tool.parse(2, hans)]
    state, agreed = tool.evaluate(unit, *labels)
    refstate, reference = tool.interpret(unit, chinese)
    previous = prior.offer(unit, en)
    english = tool.interpret(unit, [eng])[1]
    buy = english if eng and eng[2] < 3 else None
    need(agreed is None or reference == agreed == english)
    return state, refstate, (unit * 2, buy, previous, english, agreed, reference)


def count_trace(rows, totals, examples):
    cap = rows[0][1] * 2 * 95 // 100
    lastday = 0
    last = [None] * len(ARMS)
    active = False
    seen = set()
    has = set()
    for day, unit, terms, changed in rows:
        if terms is not None:
            labels = src.phrases(terms)
            state, rstate, amounts = price_choices(unit, labels)
            totals["offers"] += 1
            totals["all_" + state] += 1
            totals["ref_" + rstate] += 1
            if state == "review":
                examples.add((unit, *labels))
            if amounts[-1] is not None:
                for name, v in zip(ARMS, amounts, strict=True):
                    key = (
                        "hold"
                        if v is None
                        else "match"
                        if v == amounts[-1]
                        else "wrong"
                    )
                    totals[name + "_" + key] += 1
        else:
            amounts = (unit * 2,) * len(ARMS)
        if changed:
            continue
        if lastday + 1 != day:
            last = [None] * len(ARMS)
            active = False
        truth = amounts[-1]
        certain = truth is not None and last[-1] is not None
        if not certain or truth > cap:
            active = False
        edge = certain and last[-1] > cap >= truth
        if edge:
            seen.clear()
            active = True
            totals["opportunities"] += 1
            if terms:
                totals["withTermsNow"] += 1
                if amounts[0] == last[0]:
                    totals["flatUnits"] += 1
        for i, name in enumerate(ARMS):
            if edge and (last[i] is None or amounts[i] is None):
                totals[name + "_missing"] += 1
            if last[i] is None or amounts[i] is None or not last[i] > cap >= amounts[i]:
                continue
            if not certain:
                label = "unscored"
            elif amounts[i] != truth:
                label = "wrongAmount"
            elif not active:
                label = "outside"
            elif name in seen:
                label = "duplicate"
            else:
                seen.add(name)
                has.add(name)
                label = "hit" if edge else "late"
            totals[name + "_" + label] += 1
        lastday, last = day, amounts
    for name in has:
        totals[name + "_item"] += 1
    totals["keys"] += 1


def mutation(examples):
    counts = Counter()
    for unit, en, hant, hans in sorted(examples):
        labels = (en, hant, hans)
        parsed = [tool.parse(i, t) for i, t in enumerate(labels)]
        value = parsed[0][1]
        other = value + 1
        money = f"{other // 100}.{other % 100:02d}"
        altered = []
        for i, (_, _, rule, _) in enumerate(parsed):
            pre, post, _ = tool.TERMS[i][rule]
            altered.append(pre + money + post)
            for name, v in [
                ("cent", altered[-1]),
                ("missing", ""),
                ("extra", labels[i] + " / member"),
                (
                    "count",
                    pre.replace("2", "3") + parsed[i][3] + post.replace("2", "3"),
                ),
            ]:
                case = list(labels)
                case[i] = v
                state = tool.evaluate(unit, *case)[0]
                counts[name + "_" + state] += 1
                need(state != "review")
        counts["joint_" + tool.evaluate(unit, *altered)[0]] += 1
    counts["examples"] = len(examples)
    return dict(counts)


def report():
    obj = src.load()
    unique = set()
    years = {}
    grand = Counter()
    for y, block in obj["year"].items():
        totals = Counter()
        for rows in block["traces"]:
            count_trace(rows, totals, unique)
        need(totals["offers"] == block["counts"]["withOffer"])
        need(totals["opportunities"] == totals["reference_hit"])
        for name in ARMS:
            need(
                totals["ref_review"]
                == sum(totals[name + "_" + m] for m in ("match", "wrong", "hold"))
            )
        years[y] = dict(totals)
        grand.update(totals)
    return {
        "source": src.SOURCE,
        "url": src.URL,
        "file": src.PIN,
        "year": years,
        "all": dict(grand),
        "perturbations": mutation(unique),
    }


if __name__ == "__main__":
    result = report()
    raw = encode(result)
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
    for y, d in result["year"].items():
        print(
            y,
            [
                d.get(k, 0)
                for k in ("offers", "ref_review", "opportunities", "flatUnits")
            ],
            {n: d.get(n + "_hit", 0) for n in ARMS},
        )
    print(result["all"], result["perturbations"])
