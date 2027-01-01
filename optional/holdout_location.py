"""After two missing lines, compare placement and an explicit single-item URL."""

import argparse
import json
import re
import shutil
from datetime import datetime, timezone

from tools.offer_line import note, parts
from tools.sale_times import iso

from .holdout_pages import MODES, SKU, pages
from .holdout_repair import accepts
from .woo.fresh_origin import process, rpc
from .woo.holdout_trial import REPEATED, preview, verify
from .woo.holdout_trial import REPORT as FIRST
from .woo.prices import require
from .woo.skill_trial import compact

REPORT = FIRST.with_name("holdout-location.json")
LABELS = ("inline", "first", "beside_end", "note")


def variants(row):
    end = row["epoch"] + 5
    stamp = iso(datetime.fromtimestamp(end, timezone.utc))
    line = parts(SKU, 100000, stamp)["line"]
    docs = pages(row["layout"], SKU, 100000, end)
    raw = docs["html"]
    (date,) = re.findall(r'<time datetime="[^"]+">([^<]+)</time>', docs["time"])
    require(raw.count(date) == 1 and raw.count("<body>") == 1, "Bad insertion")
    return line, dict(
        zip(
            MODES,
            (
                docs["line"],
                raw.replace("<body>", f"<body><p>{line}</p>"),
                raw.replace(date, f"{date}<br>{line}<br>"),
                note(SKU, 100000, stamp),
            ),
            strict=True,
        )
    )


def rows():
    out = []
    for repeat, path in enumerate((FIRST, REPEATED)):
        data = json.loads(path.read_bytes())
        verify(data, repeat=bool(repeat))
        out.extend(r for r in data["rows"] if r["kind"] == "live")
    return out


def run(inputs, extracted):
    summary = []
    for row, sample in zip(inputs, extracted, strict=True):
        line, docs = variants(row)
        readings = preview(docs, sample)
        hits = []
        kept = []
        for label, key, s in zip(LABELS, MODES, sample["samples"], strict=True):
            text = s["results"]["text"]
            if label == "inline":
                require(
                    text["text"]
                    == row["reader"]["samples"][3]["results"]["text"]["text"],
                    "Drift",
                )
            if not text["truncated"] and accepts(text["text"], line):
                kept.append(label)
            if readings["excerpt_" + key] == [100000, row["epoch"] + 5]:
                hits.append(label)
        summary.append({"layout": row["layout"], "exact": hits, "kept": kept})
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--save", action="store_true")
    group.add_argument("--check", action="store_true")
    inputs = rows()
    if parser.parse_args().save:
        with process(
            [
                "node",
                "optional/fetch_announcements.cjs",
                shutil.which("openclaw"),
                "--store-stream",
            ]
        ) as worker:
            records = [rpc(worker, list(variants(row)[1].values())) for row in inputs]
        results = run(inputs, records)
        REPORT.write_bytes(compact({"results": results, "records": records}) + b"\n")
    else:
        data = json.loads(REPORT.read_bytes())
        results = run(inputs, data["records"])
        require(results == data["results"], "Changed scores")
    for key in ("exact", "kept"):
        for label in LABELS:
            print(key, label, [r["layout"] for r in results if label not in r[key]])


if __name__ == "__main__":
    main()
