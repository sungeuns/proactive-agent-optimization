"""Pack portable offline files for inspection, replay and sale timing."""

import base64
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
OUTPUT = ROOT / "artifacts" / "OfferWatch-Replay.html"
CHECK = OUTPUT.with_name("OfferWatch-Check.ko.html")


def bundle(entry="replay.html"):
    html = (DOCS / entry).read_text(encoding="utf-8")
    # The standalone copy has no site root. Keep in-page navigation only.
    html = html.replace(
        'class="brand back" href="index.html"', 'class="brand" href="#top"'
    )
    html = re.sub(r'<a class="back" href="index.html"[^>]*>[^<]*</a>', "", html)
    for tag, pattern in (
        ("style", r'<link rel="stylesheet" href="([\w-]+\.css)">'),
        ("script", r'<script src="([\w-]+\.js)"></script>'),
    ):
        hashes = []
        for match in re.finditer(pattern, html):
            data = (DOCS / match[1]).read_text(encoding="utf-8")
            if f"</{tag}" in data.lower():
                raise ValueError(f"Cannot inline {match[1]}")
            digest = hashlib.sha256(data.encode()).digest()
            hashes.append("'sha256-" + base64.b64encode(digest).decode() + "'")
            html = html.replace(match[0], f"<{tag}>{data}</{tag}>")
        directive = f"{tag}-src 'self'"
        if not hashes or directive not in html:
            raise ValueError(f"Check {tag} sources and policy")
        html = html.replace(directive, f"{tag}-src " + " ".join(hashes), 1)
    return html


if __name__ == "__main__":
    content = bundle()
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_bytes(content.encode())
    print(OUTPUT.relative_to(ROOT))
    merchant = content.replace(
        '<html lang="en">', '<html lang="ko" data-default="ko">', 1
    )
    merchant = merchant.replace('<details id="offer"', '<details open id="offer"', 1)
    if (
        '<details open id="offer"' not in merchant
        or 'data-default="ko"' not in merchant
    ):
        raise SystemExit("Check the merchant entry point")
    CHECK.write_bytes(merchant.encode())
    print(CHECK.relative_to(ROOT))
    timing = OUTPUT.with_name("OfferWatch-Timing.ko.html")
    experiment = bundle("timing.html").replace(
        '<html lang="en">', '<html lang="ko" data-default="ko">', 1
    )
    timing.write_bytes(experiment.encode())
    print(timing.relative_to(ROOT))
