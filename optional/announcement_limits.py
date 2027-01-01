"""Vary the reader budget and contrast short, approved notices with split conflicts."""

import argparse
import json
from datetime import timedelta

from tools.public_time import documents
from tools.sale_times import Invalid, approved, iso, parse_time

from .announcement_panel import REVIEW, STYLES, TEMPLATE, line, panel, read
from .announcement_reads import ROOT, extract

REPORT = ROOT / "results/announcement-limits.json"


def publishable(items):
    # The copy and the table share the same invented upstream data. This
    # checks selection, not the independence or accuracy of the source.
    clock = min(parse_time(t) for _, t in items)
    url = "https://store.example.invalid/product/Q"
    rows = ["id,link,sale_price_effective_date"]
    for sku, t in items:
        rows.append(f"{sku},{url},{t}/{iso(parse_time(t) + timedelta(hours=1))}")
    match = next((t for sku, t in items if sku == "Q"), None)
    approval = {
        "sku": "Q",
        "offerId": "Q",
        "link": url,
        "savedStart": match,
        "publishStart": True,
        "feedLabel": "KR",
        "contentLanguage": "ko",
    }
    try:
        hint = approved(
            "\n".join(rows).encode(),
            "csv",
            json.dumps(approval).encode(),
            iso(clock - timedelta(days=1)),
        )
    except Invalid:
        return None
    return documents(hint)


def split_cases():
    items = [("Q", "2032-01-01T22:00:00Z"), ("Q", "2032-01-02T00:00:00Z")]
    a, b = (line(s, t, "stamp") for s, t in items)
    reviews = "\n".join(REVIEW.format(i) for i in range(1, 73))
    return items, {
        "shown": TEMPLATE.format(content=a + "\n" + b),
        "aside": TEMPLATE.format(content=a + "\n<aside>" + b + "</aside>"),
        "below": TEMPLATE.format(content=a + "\n" + reviews + "\n" + b),
    }


def inputs():
    pages = {}
    for row in panel():
        pair = publishable(row["items"])
        for style, doc in row["pages"].items():
            pages[row["id"] + "." + style] = doc
        if pair:
            pages[row["id"] + ".short"] = pair["notice.html"]
            pages[row["id"] + ".negotiated"] = pair
    items, splits = split_cases()
    if publishable(items):
        raise ValueError("Contradictory event was published")
    pages.update(splits)
    return pages


def metrics(receipt):
    output = {}
    for mode in ("text", "markdown"):
        m = receipt["results"][mode]
        parsed = read(m["text"], broad=True)
        output[mode] = {
            "extractor": m["extractor"],
            "accept": m["accept"],
            "truncated": m["truncated"],
            "bytes": len(m["text"].encode()),
            "value": parsed,
            "usable": parsed if m["truncated"] is False else None,
        }
    return {"sha256": receipt["sha256"], "media": receipt["media"], "results": output}


def scores(rows):
    data = {}
    for style in (*STYLES, "short", "negotiated"):
        for mode in ("text", "markdown"):
            counts = {
                "found": 0,
                "skipped": 0,
                "truncated": 0,
                "missing": 0,
                "wrong": 0,
                "silent": 0,
                "positive_bytes": 0,
            }
            for case in panel():
                entry = rows.get(case["id"] + "." + style)
                truth = case["expected"]
                if entry is None:
                    counts["missing" if truth else "skipped"] += 1
                    continue
                sample = entry["results"][mode]
                counts["truncated"] += int(sample["truncated"])
                if truth:
                    counts["positive_bytes"] += sample["bytes"]
                value = sample["usable"]
                if value == truth:
                    counts["found" if truth else "silent"] += 1
                else:
                    counts["wrong" if value else "missing"] += 1
            data[style + "." + mode] = counts
    return data


def run(wide):
    pages = inputs()
    data = extract(list(pages.values()), wide=wide)
    rows = {k: metrics(v) for k, v in zip(pages, data.pop("samples"), strict=True)}
    return {**data, "scores": scores(rows), "pages": rows}


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--check", action="store_true")
    control = args.parse_args().check
    result = [run(w) for w in (False, True)]
    if control:
        if result != json.loads(REPORT.read_bytes()):
            raise SystemExit("Reader budget results changed")
    else:
        REPORT.write_text(json.dumps(result, indent=2) + "\n")
    for mode in result:
        print(
            mode["max_chars"],
            len(mode["pages"]),
            {k: v["found"] for k, v in mode["scores"].items() if k.endswith("text")},
        )
