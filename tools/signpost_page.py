"""Embed all signpost cohorts and controls in a standalone offline HTML page."""

import argparse
import json
from pathlib import Path

from optional import signpost_demand as study
from optional import signpost_window as window
from tools.sale_times import require

HERE = Path(__file__).resolve().parent
PAGE = HERE.parent / "docs/signpost.ko.html"


def timing():
    data = window.load()
    a, b = (window.totals(data, rate) for rate in (10, 100))
    require(data["minutes"] == [30, 360, 1440, 2880])
    return "".join(
        f"<div><dt>{title}</dt><dd>{n:,}건</dd><dd>{n / a['owners']:.2%}</dd>"
        f"<dd>전원 가정 {total:,}건<br>{total / b['owners']:.2%}</dd></div>"
        for title, n, total in zip(
            ("30분", "6시간", "24시간", "48시간"), a["within"], b["within"], strict=True
        )
    )


def build():
    raw = study.load()
    tables = {"all": study.totals(raw), **raw["months"]}
    page = (HERE / "signpost_ui.html").read_text()
    for name, text in {
        "WINDOW": timing(),
        "READER": (HERE / "signpost.cjs").read_text(),
        "SAMPLE": (HERE.parent / "examples/signpost/public.json").read_text(),
        "DEMO": (HERE / "signpost_replay.js").read_text(),
        "CSS": (HERE / "signpost_ui.css").read_text(),
        "JS": (HERE / "signpost_ui.js").read_text(),
        "DATA": json.dumps(tables, separators=(",", ":"), allow_nan=False),
    }.items():
        marker = "{{" + name + "}}"
        require(
            page.count(marker) == 1
            and "</script" not in text.lower()
            and "</style" not in text.lower()
        )
        page = page.replace(marker, text)
    return page.encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = build()
    require(PAGE.resolve() == PAGE)
    if args.check:
        require(PAGE.read_bytes() == data, "Run python3 -B -m tools.signpost_page")
    else:
        PAGE.write_bytes(data)
    print(PAGE.name, len(data), "bytes")


if __name__ == "__main__":
    main()
