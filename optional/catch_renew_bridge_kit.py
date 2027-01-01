"""Rebuild a small local trial without store credentials or raw shop logs."""

import json
import sys
import zipfile

from tools.offerwatch_renew_bridge import evaluate

from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-PriceBridge.zip"


def bundle():
    files = {
        "시작.ko.md": source("pilot/renew-bridge.ko.md"),
        "실습.html": source("docs/renew-bridge.ko.html"),
        "observations.csv": source("examples/renew-bridge/observations.csv"),
        "diagnose.py": source("tools/offerwatch_renew_postmark.py"),
        "evaluate.py": source("tools/offerwatch_renew_bridge.py"),
        "try.py": source("examples/renew-bridge/try.py"),
        "origin.py": source("tools/offerwatch_renew_bridge_origin.py"),
        "origin.php": source("tools/offerwatch_renew_bridge_origin.php"),
    }
    csv = files["observations.csv"]
    need(files["실습.html"].count(csv) == 1)
    result = json.loads(source("results/measured/catch-renew-bridge.json"))
    need(sha(csv) == result["csvSha256"])
    for fmt in ("html", "json"):
        need(evaluate(csv, fmt) == result["evaluation"][fmt])
    return _zip(files)


def main():
    raw = bundle()
    if sys.argv[1:] == ["--write"]:
        KIT.parent.mkdir(exist_ok=True)
        need(KIT.resolve() == KIT)
        if KIT.exists():
            with zipfile.ZipFile(KIT) as old:
                need(
                    {"origin.py", "origin.php", "evaluate.py", "try.py"}.issubset(
                        old.namelist()
                    )
                )
        KIT.write_bytes(raw)
    paths = [p for p in (KIT, ROOT / KIT.name) if p.exists()]
    need(paths and all(p.read_bytes() == raw for p in paths))
    print(KIT.name, len(raw), sha(raw))


if __name__ == "__main__":
    main()
