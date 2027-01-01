"""Embed only verified, synthetic observations and public HTML samples."""

import base64
import hashlib
import json
import re

from tools.rule_notice import render, snapshot

from .rule_evidence import EXAMPLE, ROOT
from .rule_series import FILE

PAGE = ROOT / "docs/rules.ko.html"


def samples():
    old = snapshot(EXAMPLE.with_name("before.json"))
    output = {}
    for price in (90000, 100000, 110000, 120000):
        for name in ("before", "after"):
            for gap in (0, 1):
                prices = old["prices"] | {"UTC": price}
                prior = old if not gap else old | {"prices": prices, "rev": 2}
                new = prior | {
                    "rev": prior["rev"] + 1,
                    "prices": prices,
                    "rule": prior["rule"] | {"before_coupon": name == "before"},
                }
                output[f"{price}-{name}-{gap}"] = render(new, prior)
    return output


def page(data):
    html = PAGE.read_text(encoding="utf-8")
    for key, records in (
        ("measures", data),
        ("samples", samples()),
        ("series", json.loads(FILE.read_bytes())),
    ):
        start = f'<script type="application/json" id="{key}">'
        left, right = html.split(start)
        _, right = right.split("</script>", 1)
        packed = json.dumps(records, separators=(",", ":")).replace("<", r"\u003c")
        html = left + start + packed + "</script>" + right
    for tag in ("script", "style"):
        raw = html.split(f"<{tag}>")[1].split(f"</{tag}>")[0]
        sha = base64.b64encode(hashlib.sha256(raw.encode()).digest()).decode()
        html = re.sub(
            tag + "-src 'sha256-[^']+'", tag + "-src 'sha256-" + sha + "'", html
        )
    return html


if __name__ == "__main__":
    PAGE.write_text(page(json.loads(EXAMPLE.read_bytes())), encoding="utf-8")
