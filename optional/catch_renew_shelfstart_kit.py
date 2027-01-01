"""Rebuild a closed, local-only shop onboarding exercise from native exports."""

import base64
import io
import json
import re
import sys
import zipfile

from . import catch_renew_roster_kit as roster
from . import catch_renew_shelfstart_peaks as peaks
from . import catch_renew_shelfstart_woo as woo
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

EX = "examples/renew-shelfstart/"
WEB = ROOT / "docs/renew-shelfstart.ko.html"
KIT = ROOT / "artifacts/OfferWatch-ShopStart.zip"
LIBS = ["tools/lead.js", "tools/offerwatch_renew_shelfstart.js"]
FILES = [
    *LIBS,
    *[EX + "woo/" + p + ".csv" for p in peaks.PHASES],
    *[EX + "overlap/" + p + ".csv" for p in ("candidates", "simulated")],
    "tools/offerwatch_renew_shelfstart_batch.php",
    "tools/offerwatch_renew_shelfstart_batch.py",
    "tools/offerwatch_renew_shelfstart_overlap.py",
    "pilot/renew-shelfstart-batch.ko.md",
    "pilot/renew-shelfstart-overlap.ko.md",
    "pilot/renew-shelfstart.ko.md",
]


def evidence():
    paired = ROOT / "results/measured/catch-renew-shelfstart-paired.json"
    peaks.require(
        peaks.digest(paired)
        == "630baecb2a5719bb01db19e8136b3eb4341875baa4463e16cd989088b08ae51f"
    )
    doc = woo.read()
    woo.first(doc, woo.catalog())
    worlds = {}
    for name, world in doc["runs"][0]["worlds"].items():
        worlds[name] = {
            zone: {
                sku: [world[p]["carts"][zone][sku].get("total") for p in peaks.PHASES]
                for sku in woo.SKU
            }
            for zone in woo.ZONE
        }
    return {
        "worlds": worlds,
        "paired": json.loads(paired.read_bytes())["summary"],
        "files": [
            source(EX + "woo/" + p + ".csv").decode("utf-8-sig") for p in peaks.PHASES
        ],
    }


def screen(kit=None):
    text = source(EX + "template.html").decode()
    if kit is None:
        text = re.sub(r'<a href="index.html">[^<]+</a>', "", text)
        text = re.sub(r"<footer>.*?</footer>", "", text, flags=re.DOTALL)
        text = text.replace('id="kit"', 'id="kit" hidden disabled')
        peaks.require("href=" not in text)
    raw = json.dumps(evidence(), separators=(",", ":")).replace("<", r"\u003c")
    payload = base64.b64encode(kit or b"").decode()
    for k, script in {
        "LIBRARY": "\n".join(source(name).decode() for name in LIBS),
        "EVIDENCE": f'const evidence = {raw};\nconst zip = "{payload}";',
        "INTERFACE": source(EX + "ui.js").decode(),
    }.items():
        marker = "/* " + k + " */"
        peaks.require(text.count(marker) == 1 and "</script" not in script.lower())
        text = text.replace(marker, script)
    return text.encode()


def bundle():
    with zipfile.ZipFile(io.BytesIO(roster.bundle())) as base:
        files = {
            ("개인비서.ko.md" if n == "시작.ko.md" else n): base.read(n)
            for n in base.namelist()
        }
    files.update({name: source(name) for name in FILES})
    files["시작.ko.md"] = files.pop("pilot/renew-shelfstart.ko.md")
    files["판매자.html"] = screen()
    return _zip(files)


def main():
    raw = bundle()
    html = screen(raw)
    if sys.argv[1:] == ["--write"]:
        KIT.parent.mkdir(exist_ok=True)
        KIT.write_bytes(raw)
        WEB.write_bytes(html)
    peaks.require(WEB.read_bytes() == html)
    for path in (KIT, ROOT / KIT.name):
        if path.exists():
            peaks.require(path.read_bytes() == raw)
    print(KIT.name, len(raw), len(html))


if __name__ == "__main__":
    main()
