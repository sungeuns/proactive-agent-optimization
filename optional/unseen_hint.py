"""Post-hoc seller repair experiment. New public punctuation, same values."""

import argparse
import json
from collections import Counter
from itertools import product

from tools import sale_pair
from tools.sale_times import require

from . import return_agent as agent
from . import unseen as study
from . import unseen_readers as r

REPORT = study.REPORT.with_name("unseen-hint.json")
MODES = ("text", "markdown")
ARMS = ("same", "space", "hash", "both")


def change(template, arm):
    if arm in ("space", "both"):
        template = template.replace("}{", "} {")
    if arm in ("hash", "both"):
        template = template.replace("{identifier}", "#{identifier}")
    return template


def item(slug, group, phase, arm):
    fields = r.values(group, phase)
    template = change(study.TEMPLATES[slug], arm)
    return study.sources(template, fields)[0]


def inputs():
    pages = {}
    for slug, group, phase in study.panel():
        for arm in ARMS:
            raw = item(slug, group, phase, arm)
            for mode in MODES:
                pages[(mode, raw)] = {
                    "kind": "card",
                    "mode": mode,
                    "media": "text/html",
                    "page": raw,
                }
    return list(pages.values())


def anchor(raw, sku):
    """Treat an unambiguous hash preceding a single field as the sale label."""
    parsed = sale_pair.unpack(raw)
    if not any("#" in gap for gap in parsed.gaps):
        return r.plain_example(raw, sku)
    require(sum(g.count("#") for g in parsed.gaps) == 1)
    labels = [i for i, s in enumerate(parsed.gaps[:6]) if s.endswith("#")]
    require(len(labels) == 1)
    seq = [v for _, _, v in parsed.items]
    times = sorted(v for v in seq if r.DATES.fullmatch(v))
    require(len(times) == 2 and seq.count(sku) == seq.count("KRW") == 1)
    known = {
        sku: "sku",
        "KRW": "priceCurrency",
        times[0]: "validFrom",
        times[1]: "validThrough",
    }
    order = [
        "identifier" if i == labels[0] else known.get(v, "price")
        for i, v in enumerate(seq)
    ]
    return sale_pair.checked(dict(zip(order, seq, strict=True)), order, parsed.gaps)


def score(capture):
    fixtures = inputs()
    seen = {}
    for req, res in zip(fixtures, capture["fetched"], strict=True):
        require(res["hits"] == 1 and res["mode"] == req["mode"])
        seen[req["mode"], req["page"]] = res["text"]
    summary = {}
    for arm, mode in product(ARMS, MODES):
        total = Counter()
        for slug, group, phase in study.panel():
            fields = r.values(group, phase)
            raw = item(slug, group, phase, arm)
            actual = seen[mode, raw]
            expected = change(study.TEMPLATES[slug], arm).format(**fields)
            total["verbatim"] += int(actual == expected)
            total["bytes_added"] += len(raw.encode()) - len(
                item(slug, group, phase, "same").encode()
            )
            if phase == "start":
                continue
            base = item(slug, group, "start", arm)
            pattern = r.attempt(anchor, base, r.SKU)
            pred = r.attempt(pattern.read, actual) if pattern else None
            if pred and r.eligible(pred):
                total[
                    "correct" if phase in ("cut", "new") and pred == fields else "wrong"
                ] += 1
            if pred and pred != fields:
                total["misread"] += 1
        summary[f"{mode}-{arm}"] = dict(total)
    return {**agent.evidence(capture, fixtures), "summary": summary}


def verify(result):
    require(agent.compact(result) == agent.compact(score(result["capture"])))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        rows = inputs()
        batches = [agent.measure(rows[i : i + 600]) for i in range(0, len(rows), 600)]
        require(len({c["node"] for c in batches}) == 1)
        result = score(
            {
                "node": batches[0]["node"],
                "fetched": [o for c in batches for o in c["fetched"]],
            }
        )
        REPORT.write_text(
            json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
    result = json.loads(REPORT.read_bytes())
    verify(result)
    print(len(result["capture"]["fetched"]), json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
