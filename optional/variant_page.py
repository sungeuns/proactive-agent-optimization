"""Fill the display evidence and bind the offline page script and style to CSP."""

import base64
import hashlib
import json
import re

from .variant_evidence import ROOT, SAMPLE

PAGE = ROOT / "docs/variants.ko.html"


def page():
    html = PAGE.read_text()
    start = '<script type="application/json" id="measurements">'
    left, right = html.split(start)
    _, right = right.split("</script>", 1)
    data = json.dumps(json.loads(SAMPLE.read_bytes()), separators=(",", ":")).replace(
        "<", r"\u003c"
    )
    html = left + start + data + "</script>" + right
    for tag in ("script", "style"):
        raw = html.split(f"<{tag}>")[1].split(f"</{tag}>")[0]
        sha = base64.b64encode(hashlib.sha256(raw.encode()).digest()).decode()
        html = re.sub(
            tag + "-src 'sha256-[^']+'", tag + "-src 'sha256-" + sha + "'", html
        )
    return html


if __name__ == "__main__":
    PAGE.write_text(page())
