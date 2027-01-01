"""Supplemental OpenClaw extraction test on raw sale_card.render fragments."""

import argparse
import json
from itertools import product

from tools import sale_card

from . import return_agent as study

REPORT = study.REPORT.with_name("return-agent-card.json")
FIELDS = {
    "sku": "LAMP-1",
    "identifier": "EVENT-4",
    "price": "95000",
    "priceCurrency": "KRW",
    "validFrom": "2027-01-18T00:00:00Z",
    "validThrough": "2027-01-19T00:00:00Z",
}
MODES = ("text", "markdown")


def cases():
    for mode, layout, style in product(MODES, sale_card.LAYOUTS, sale_card.STYLES):
        raw = sale_card.render(FIELDS, style=style, layout=layout)
        if sale_card.inspect_card(raw) != FIELDS:
            raise ValueError("Inconsistent source card")
        yield (
            layout,
            style,
            {"mode": mode, "kind": "card", "media": "text/html", "page": raw},
        )


def report(capture):
    cases_list = list(cases())
    summary = {}
    first = {}
    for (layout, style, source), obs in zip(
        cases_list, capture["fetched"], strict=True
    ):
        mode = source["mode"]
        study.check(obs["hits"] == 1 and obs["mode"] == mode, "Unexpected request")
        text = obs["text"]
        if style == "plain":
            first[mode, layout] = text
        summary.setdefault(
            mode,
            {
                "pages": 0,
                "source_marked": 0,
                "all_values": 0,
                "markers": 0,
                "same_as_plain": 0,
                "raw_html": 0,
            },
        )
        score = summary[mode]
        score["pages"] += 1
        score["raw_html"] += int(obs["extractor"] == "raw-html")
        score["source_marked"] += int(style != "plain")
        score["all_values"] += int(all(text.count(v) == 1 for v in FIELDS.values()))
        score["markers"] += int(
            any(
                word in text
                for word in (
                    "itemprop",
                    "data-ow-",
                    "itemscope",
                    "schema.org",
                    "@context",
                    "application/ld+json",
                    "validThrough",
                    "priceCurrency",
                )
            )
        )
        score["same_as_plain"] += int(text == first[mode, layout])
    return {
        **study.evidence(capture, [v for _, _, v in cases_list]),
        "fields": FIELDS,
        "summary": summary,
    }


def verify(result):
    study.check(
        study.compact(report(result["capture"])) == study.compact(result),
        "Invalid card trace",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        result = report(study.measure([v for _, _, v in cases()]))
        REPORT.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    result = json.loads(REPORT.read_bytes())
    verify(result)
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
