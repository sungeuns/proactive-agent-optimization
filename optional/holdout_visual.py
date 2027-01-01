"""Offline, paired rendering audit of the synthetic storefronts."""

import argparse
import hashlib
import json
import re
import subprocess
from collections import Counter
from pathlib import Path

from .holdout_pages import LAYOUTS, MODES, pages

REPORT = Path(__file__).resolve().parents[1] / "results" / "holdout-visual.json"
WIDTHS = (360, 1280)
HEIGHT = 800
SKU, PRICE, UNTIL = "OW-42", 100000, 1938362645
LINE = "SKU OW-42 | KRW 100000 | Ends 2031-06-04T18:04:05Z"


def inputs(layouts=LAYOUTS):
    fixtures = []
    for layout in layouts:
        modes = pages(layout, SKU, PRICE, UNTIL)
        # The paired insertion marks the original range, even when local formats differ.
        (deadline,) = re.findall(r"<time [^>]+>([^<]+)</time>", modes["time"])
        amount = f"{PRICE:,}" if f"{PRICE:,}" in modes["html"] else str(PRICE)
        terms = [SKU, amount, deadline]
        if not all(modes["html"].count(term) == 1 for term in terms):
            raise ValueError(f"Ambiguous original terms in {layout}")
        fixtures.append({"layout": layout, "modes": modes, "terms": terms})
    return json.dumps(
        {"widths": WIDTHS, "height": HEIGHT, "line": LINE, "fixtures": fixtures},
        separators=(",", ":"),
    ).encode("ascii")


def summarize(rows, layouts=LAYOUTS):
    if [(r["width"], r["layout"]) for r in rows] != [
        (width, layout) for width in WIDTHS for layout in layouts
    ] or any(set(r["measurements"]) != set(MODES) for r in rows):
        raise ValueError("Expected exactly one paired measurement per width and layout")
    counts = (
        "same_pixels",
        "same_text",
        "same_ax_outline",
        "ax_time",
        "ax_terms",
        "visible_terms",
        "first_screen",
        "original_text",
    )
    summary = {}
    for width in WIDTHS:
        group = [r["measurements"] for r in rows if r["width"] == width]
        summary[str(width)] = here = {}
        for mode in MODES:
            cases = [g[mode] for g in group]
            here[mode] = {
                "pages": len(cases),
                **{key: sum(c[key] for c in cases) for key in counts},
                "overflow": sum(c["overflow_px"] > 0 for c in cases),
                "wrapped_deadline": sum(c["end_rows"] > 1 for c in cases),
            }
        here["line"].update(
            row_counts=dict(
                sorted(Counter(str(g["line"]["line_rows"]) for g in group).items())
            ),
            line_fits=sum(g["line"]["line_fits"] for g in group),
            ax_line=sum(g["line"]["ax_line"] for g in group),
            new_overflow=sum(
                g["html"]["overflow_px"] == 0 < g["line"]["overflow_px"] for g in group
            ),
            lost_first_screen=sum(
                g["html"]["first_screen"] and not g["line"]["first_screen"]
                for g in group
            ),
        )
    return summary


def generate(layouts=LAYOUTS):
    payload = inputs(layouts)
    result = json.loads(
        subprocess.run(
            ["node", Path(__file__).with_suffix(".cjs")],
            input=payload,
            stdout=subprocess.PIPE,
            check=True,
            timeout=180,
        ).stdout
    )
    return {
        "inputs_sha256": hashlib.sha256(payload).hexdigest(),
        "line": LINE,
        "viewport_height": HEIGHT,
        "summary": summarize(result["rows"], layouts),
        **result,
    }


def main(layouts=LAYOUTS, output=REPORT):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="Repeat and compare with saved data"
    )
    args = parser.parse_args()
    report = generate(layouts)
    if args.check:
        if json.loads(output.read_bytes()) != report:
            raise SystemExit(
                "Renderings differ. Compare browser version, fonts and layout."
            )
    else:
        output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], indent=2))


if __name__ == "__main__":
    main()
