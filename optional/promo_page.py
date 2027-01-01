"""Bundle sample merchant data and verified results for a standalone, offline viewer."""

import base64
import hashlib
import json
import re

from .perk_page import fill
from .promo_evidence import ROOT, SAMPLES, load, samples

PAGE = ROOT / "docs/promotions.ko.html"


def page():
    html = fill(PAGE.read_text(), "measured", SAMPLES / "measured.json")
    for tag in ("script", "style"):
        raw = html.split(f"<{tag}>")[1].split(f"</{tag}>")[0]
        sha = base64.b64encode(hashlib.sha256(raw.encode()).digest()).decode()
        html = re.sub(
            tag + "-src 'sha256-[^']+'", tag + "-src 'sha256-" + sha + "'", html
        )
    return html


def write_examples():
    SAMPLES.mkdir(exist_ok=True)
    for name, data in samples(*load(), load(True)).items():
        (SAMPLES / (name + ".json")).write_text(
            json.dumps(data, indent=2 if name != "measured" else None, sort_keys=True)
            + "\n"
        )


if __name__ == "__main__":
    write_examples()
    PAGE.write_text(page())
