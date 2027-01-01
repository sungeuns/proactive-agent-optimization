"""Sensitivity to unlabeled days and inspection of unrecognized English labels."""

import json
import re
import sys
from collections import Counter

from . import catch_renew_offercheck as study
from .catch_renew_offercheck_prices import (
    DATA,
    FILE,
    LANGS,
    SOURCE,
    URL,
    digest,
    documents,
    encode,
    load,
    need,
    price,
    tool,
)

OUT = FILE.with_name("catch-renew-offercheck-rescue.json")
PIN = "1b66f4f3f0f2bc0f043c190b76dd19cf0e326f18d0f8301224e097dd1113c3d8"


def diagnose(text):
    if type(text) is str:
        if text.endswith(" /") and tool.parse(0, text[:-2]):
            return "trailingSeparator", tool.parse(0, text[:-2])
        if m := re.fullmatch(r"[Bb]uy 2 for ([$][0-9.]+)", text):
            return "shorter", tool.parse(0, "2 for " + m[1])
    return "other", None


def missing(year):
    counts = Counter()
    for _, _, rows in documents(DATA, year):
        for item in rows:
            money = {x["supermarketCode"]: price(x["price"]) for x in item["prices"]}
            need(len(money) == len(item["prices"]))
            need(
                len(item["offers"])
                == len({o["supermarketCode"] for o in item["offers"]})
            )
            for o in item["offers"]:
                p = money.get(o["supermarketCode"])
                if p and not tool.parse(0, o["en"]):
                    pair = [tool.parse(i, o[lang]) for i, lang in enumerate(LANGS) if i]
                    if tool.interpret(p, pair)[1]:
                        kind, reading = diagnose(o["en"])
                        counts[kind] += 1
                        counts["hypotheticalMatch"] += (
                            tool.interpret(p, [reading, *pair])[1] is not None
                        )
                        counts["held"] += 1
    return dict(counts)


def sensitivity(traces):
    stats = Counter()
    for rows in traces:
        cap = rows[0][1] * 2 * 95 // 100
        prior = None
        for d, unit, offer, changed in rows:
            if changed or offer is None:
                prior = None
                continue
            _, _, values = study.price_choices(unit, study.src.phrases(offer))
            if prior and d == prior[0] + 1:
                previous = prior[1]
                if previous[-1] is not None and values[-1] is not None:
                    stats["transitions"] += 1
                    if previous[-1] > cap >= values[-1]:
                        stats["true"] += 1
                        for i, name in enumerate(study.ARMS):
                            stats[name] += int(
                                previous[i] is not None
                                and previous[i] > cap
                                and values[i] == values[-1]
                            )
            prior = d, values
    return dict(stats)


def report(raw):
    orig = json.loads(study.OUT.read_bytes())
    data = load()
    if not raw:
        need(digest(OUT.read_bytes()) == PIN)
        saved = json.loads(OUT.read_bytes())
    years = {}
    for year, block in data["year"].items():
        issue = missing(int(year)) if raw else saved["year"][year]["unread"]
        need(issue.get("held", 0) == orig["year"][year].get("english_hold", 0))
        years[year] = {"unread": issue, "bothOffers": sensitivity(block["traces"])}
    return {"source": SOURCE, "url": URL, "year": years}


if __name__ == "__main__":
    result = report(sys.argv[1:] in (["--raw"], ["--write"]))
    raw = encode(result)
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
    print(digest(raw))
    print(result["year"])
