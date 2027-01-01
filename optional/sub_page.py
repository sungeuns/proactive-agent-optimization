"""Embed the public, offline replay and standalone executable sample."""

import base64
import hashlib
import json
import re

from tools import sub_demo, sub_kit

from .perk_page import fill
from .sub_evidence import SAMPLE, p, sample

PAGE = p.ROOT / "docs/subscribe.ko.html"


def page():
    html = fill(PAGE.read_text(), "measurements", SAMPLE)
    return attach(html, sub_kit.package())


def attach(html, block):
    marker = '<script type="application/octet-stream" id="kit">'
    left, right = html.split(marker)
    html = (
        left
        + marker
        + base64.b64encode(block).decode()
        + "</script>"
        + right.split("</script>", 1)[1]
    )
    for tag in ("script", "style"):
        raw = html.split(f"<{tag}>")[1].split(f"</{tag}>")[0]
        sha = base64.b64encode(hashlib.sha256(raw.encode()).digest()).decode()
        html = re.sub(
            tag + "-src 'sha256-[^']+'", tag + "-src 'sha256-" + sha + "'", html
        )
    return html


if __name__ == "__main__":
    SAMPLE.parent.mkdir(exist_ok=True)
    SAMPLE.write_text(json.dumps(sample(), sort_keys=True) + "\n")
    SAMPLE.with_name("seller.json").write_text(
        json.dumps(sub_demo.record(2)[2], indent=2) + "\n"
    )
    PAGE.write_text(page())
