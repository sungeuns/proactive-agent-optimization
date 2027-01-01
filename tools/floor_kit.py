"""Build the offline, permission-limited Chromium exercise."""

import argparse
import json

from .promo_kit import ROOT, build_zip

ZIP = ROOT / "artifacts/OfferWatch-Browser.zip"
PREFIX = "examples/floor-extension/"
FILES = (
    "manifest.json",
    "worker.js",
    "terms.js",
    "seller.js",
    "popup.html",
    "popup.js",
    "popup.css",
)


def package():
    src = ROOT / PREFIX
    m = json.loads((src / "manifest.json").read_bytes())
    if (
        set(m)
        != {
            "manifest_version",
            "name",
            "version",
            "description",
            "permissions",
            "background",
            "action",
            "content_security_policy",
        }
        or m["manifest_version"] != 3
        or sorted(m["permissions"]) != ["alarms", "notifications", "storage"]
        or "connect-src data:;" not in m["content_security_policy"]["extension_pages"]
        or any(
            t in (src / f).read_text()
            for f in FILES
            for t in (
                "fetch(",
                "http://",
                "https://",
                "WebSocket",
                "XMLHttpRequest",
                "127.0.0.1",
            )
        )
    ):
        raise ValueError("Unexpected permissions or network input")
    return build_zip({k: PREFIX + k for k in FILES})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    opts = parser.parse_args()
    block = package()
    if ZIP.resolve() != ZIP:
        raise SystemExit("Expected regular archive")
    if opts.check:
        if ZIP.read_bytes() != block:
            raise SystemExit("Stale offline exercise")
    else:
        ZIP.parent.mkdir(exist_ok=True)
        ZIP.write_bytes(block)
    print(ZIP)
