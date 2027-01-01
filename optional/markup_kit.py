"""Bundle the already tested receipt grader with the timing comparison for offline use."""

import argparse
import json
from pathlib import Path
from textwrap import dedent, indent

from .catch_markup_trial import POLICIES, files
from .markup_delivery import report
from .markup_shipping import report as shipping_report

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs/downloads/offerwatch_compare.js"
TRIAL = ROOT / "docs/markup-trial.js"


def trials():
    examples = {}
    for policy in POLICIES:
        ledger, reads = files(policy)
        examples[policy] = {"ledger": ledger, "reads": reads}
    data = json.dumps(examples, separators=(",", ":"))
    delivery = json.dumps(report(), separators=(",", ":"))
    shipping = json.dumps(shipping_report()["web"], separators=(",", ":"))
    return (
        f"window.MarkupTrial = {data};\nwindow.MarkupDelivery = {delivery};\n"
        f"window.MarkupShipping = {shipping};\n"
    ).encode("ascii")


def bundle():
    page = (ROOT / "docs/renew-audit.ko.html").read_text(encoding="utf8")
    wrapper = (ROOT / "tools/offerwatch_compare.js").read_text(encoding="utf8")
    start = "      const fields =\n"
    end = "      function cost(values)"
    marker = "  // INSERT RECEIPT GRADER"
    if page.count(start) != 1 or page.count(end) != 1 or wrapper.count(marker) != 1:
        raise ValueError("Check the receipt grader boundaries.")
    block = page[page.index(start) : page.index(end)]
    if not all(
        "function " + name + "(" in block
        for name in (
            "csvLine",
            "stamp",
            "parseLedger",
            "grade",
            "outcomes",
        )
    ):
        raise ValueError("Incomplete receipt grader.")
    return wrapper.replace(marker, indent(dedent(block).rstrip(), "  ")).encode("utf8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    for path, value in ((OUT, bundle()), (TRIAL, trials())):
        if path.resolve() != path:
            raise SystemExit("Unexpected download path.")
        if args.write:
            path.write_bytes(value)
        if path.read_bytes() != value:
            raise SystemExit("Stale timing comparison. Rebuild with --write.")
        print(path.name, len(value), "bytes")


if __name__ == "__main__":
    main()
