"""Fill the display evidence and bind the offline page script and style to CSP."""

import base64
import hashlib
import json
import re

from .perk_evidence import ROOT, SAMPLE
from .resend_panel import SAMPLE as RESUMED

PAGE = ROOT / "docs/perks.ko.html"


def fill(html, key, source):
    start = f'<script type="application/json" id="{key}">'
    left, right = html.split(start)
    _, right = right.split("</script>", 1)
    data = json.dumps(json.loads(source.read_bytes()), separators=(",", ":")).replace(
        "<", r"\u003c"
    )
    return left + start + data + "</script>" + right


def page():
    html = fill(PAGE.read_text(), "measurements", SAMPLE)
    html = fill(html, "resumption", RESUMED)
    html = fill(html, "delays", RESUMED.with_name("lag.json"))
    for tag in ("script", "style"):
        raw = html.split(f"<{tag}>")[1].split(f"</{tag}>")[0]
        sha = base64.b64encode(hashlib.sha256(raw.encode()).digest()).decode()
        html = re.sub(
            tag + "-src 'sha256-[^']+'", tag + "-src 'sha256-" + sha + "'", html
        )
    return html


if __name__ == "__main__":
    PAGE.write_text(page())
