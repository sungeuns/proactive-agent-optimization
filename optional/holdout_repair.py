"""Exploratory vocabulary and time normalization, separate from the frozen screen study."""

import argparse
import json
import re
import shutil
from datetime import datetime, timezone

from tools.offer_line import parts, verify_text
from tools.sale_times import Invalid, iso

from .holdout_pages import LANES, LAYOUTS, MODES, SKU, pages, predict
from .woo.fresh_origin import process, rpc
from .woo.holdout_trial import REPORT as PRIMARY
from .woo.holdout_trial import preview, verify
from .woo.prices import require
from .woo.skill_trial import compact

REPORT = PRIMARY.with_name("holdout-repair.json")
LABELS = ("original", "word", "utc", "both")
VARIED = (
    ("TEA-10", 80001, "2028-02-29T17:50:31Z"),
    ("B-2", 95239, "2029-12-31T15:00:01Z"),
    ("NIGHT-17", 121123, "2031-06-15T23:59:58Z"),
    ("SALE-89", 145000, "2032-03-01T06:40:15Z"),
    ("Q-5", 114754, "2033-12-31T23:00:00Z"),
    ("DAY-500", 99999, "2034-01-01T12:00:00Z"),
)


def edits(row):
    cutoff = row["epoch"] + 5
    standard = iso(datetime.fromtimestamp(cutoff, timezone.utc))
    panel = pages(row["layout"], SKU, 100000, cutoff)
    original = panel["html"]
    (visible,) = re.findall(r'<time datetime="[^"]+">([^<]+)</time>', panel["time"])
    require(original.count(visible) == 1, "Time range missing")
    normalized = original.replace(visible, standard)

    def label(doc):
        return doc.replace("before", "before the sale ends at")

    return dict(
        zip(
            MODES,
            [original, label(original), normalized, label(normalized)],
            strict=True,
        )
    )


def measure(data):
    identifier = shutil.which("openclaw")
    with process(
        ["node", "optional/fetch_announcements.cjs", identifier, "--store-stream"]
    ) as worker:
        return [
            rpc(worker, list(edits(r).values()))
            for r in data["rows"]
            if r["kind"] == "live"
        ]


def varied():
    totals = {k: [0, 0, 0] for k in MODES}
    for sku, price, cutoff in VARIED:
        end = int(
            datetime.strptime(cutoff, "%Y-%m-%dT%H:%M:%SZ")
            .replace(tzinfo=timezone.utc)
            .timestamp()
        )
        for layout in LAYOUTS:
            for mode, doc in pages(layout, sku, price, end).items():
                result = predict(doc, sku)
                index = 0 if result == [price, end] else (1 if result is None else 2)
                totals[mode][index] += 1
    return totals


def accepts(text, line):
    try:
        verify_text(text, line)
    except Invalid:
        return False
    return True


def run(data, extractions):
    verify(data)
    counts = {k: [0, 0, 0] for k in LANES}
    retained = []
    receipts = [0] * 6
    for row, record in zip(
        (r for r in data["rows"] if r["kind"] == "live"), extractions, strict=True
    ):
        truth = [100000, row["epoch"] + 5]
        sale = preview(edits(row), record)
        for lane, read in sale.items():
            index = 0 if read == truth else (1 if read is None else 2)
            counts[lane][index] += 1
        original = row["reader"]["samples"][0]["results"]["text"]["text"]
        require(
            original == record["samples"][0]["results"]["text"]["text"],
            "Changed original excerpt",
        )
        if (
            SKU in original
            and "100000" in original.replace(",", "")
            and str(datetime.fromtimestamp(truth[1], timezone.utc).year) in original
        ):
            retained.append(row["layout"])
        note = row["reader"]["samples"][3]["results"]["text"]["text"]
        correct = parts(
            SKU, 100000, iso(datetime.fromtimestamp(truth[1], timezone.utc))
        )["line"]
        older = parts(
            SKU, 100000, iso(datetime.fromtimestamp(truth[1] - 3600, timezone.utc))
        )["line"]
        for n, change in enumerate(
            (
                correct,
                older,
                correct.replace("100000", "100001"),
                correct.replace(SKU, "OW-43"),
                "",
                correct + "\n" + older,
            )
        ):
            receipts[n] += int(accepts(note.replace(correct, change), correct))
    return {
        "retained_components": retained,
        "checks": receipts,
        "editing": {
            k.split("_")[0] + "_" + LABELS[MODES.index(k.split("_")[1])]: v
            for k, v in counts.items()
        },
        "varied": varied(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--save", action="store_true")
    group.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = json.loads(PRIMARY.read_bytes())
    old = None if args.save else json.loads(REPORT.read_bytes())
    records = measure(data) if args.save else old["records"]
    summary = run(data, records)
    if args.save:
        REPORT.write_bytes(compact({"summary": summary, "records": records}) + b"\n")
    else:
        require(summary == old["summary"], "Changed score")
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
