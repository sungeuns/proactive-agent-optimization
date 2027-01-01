"""Rebuild a small local trial without store credentials or raw shop logs."""

import json
import sys

from tools.offerwatch_renew_postmark import diagnose

from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-Postmark.zip"


def bundle():
    files = {
        "시작.ko.md": source("pilot/renew-postmark.ko.md"),
        "실습.html": source("docs/renew-postmark.ko.html"),
        "observations.csv": source("examples/renew-postmark/observations.csv"),
        "diagnose.py": source("tools/offerwatch_renew_postmark.py"),
        "merge.py": source("tools/offerwatch_renew_postmark_merge.py"),
    }
    csv = files["observations.csv"]
    need(files["실습.html"].count(csv) == 1)
    result = json.loads(source("results/measured/catch-renew-postmark.json"))
    need(diagnose(csv) == result["diagnosis"] and sha(csv) == result["csvSha256"])
    return _zip(files)


def main():
    raw = bundle()
    if sys.argv[1:] == ["--write"]:
        KIT.parent.mkdir(exist_ok=True)
        KIT.write_bytes(raw)
    paths = [p for p in (KIT, ROOT / KIT.name) if p.exists()]
    need(paths and all(p.read_bytes() == raw for p in paths))
    print(KIT.name, len(raw), sha(raw))


if __name__ == "__main__":
    main()
