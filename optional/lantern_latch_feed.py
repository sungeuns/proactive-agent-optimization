"""Build the single-file Korean feed lab, including the offline Python kit."""

import argparse
import base64
import hashlib
import re
from io import BytesIO
from zipfile import ZipFile

from tools.bookmark_kit import ROOT, read

from . import lantern_latch_kit as kit

PAGE = ROOT / "docs/lantern-latch-feed.ko.html"


def b64(raw):
    return base64.b64encode(raw).decode("ascii")


def digest(text):
    return "sha256-" + b64(hashlib.sha256(text.encode()).digest())


def render(bundle):
    template = read("tools/lantern_latch_feed.html").decode()
    style = read("tools/lantern_latch_feed.css").decode()
    script = "\n".join(
        [
            '"use strict";',
            read("tools/twin.js").decode(),
            read("tools/launch.js").decode(),
            read("tools/lantern_latch_feed.js").decode(),
            read("tools/lantern_latch_chain.js").decode(),
            'const embeddedKit = "' + b64(bundle) + '";',
            read("tools/lantern_latch_feed_ui.js").decode(),
        ]
    )
    if "</script" in script.lower() or "</style" in style.lower():
        raise ValueError("Embedded closing tag")
    return (
        template.replace("@STYLE_HASH@", digest(style))
        .replace("@SCRIPT_HASH@", digest(script))
        .replace("@STYLE@", style)
        .replace("@SCRIPT@", script)
        .encode()
    )


def verify(raw, expected):
    match = re.search(rb'const embeddedKit = "([A-Za-z0-9+/=]+)";', raw)
    if not match:
        raise ValueError("Missing kit")
    bundle = base64.b64decode(match[1], validate=True)
    if render(bundle) != raw:
        raise ValueError("Regenerate the feed page")
    # zlib versions can encode the same member bytes differently.
    with ZipFile(BytesIO(bundle)) as actual, ZipFile(BytesIO(expected)) as target:
        if actual.namelist() != target.namelist() or any(
            actual.read(name) != target.read(name) for name in target.namelist()
        ):
            raise ValueError("Regenerate the embedded kit")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    _, bundle = kit.build()
    if args.write:
        PAGE.write_bytes(render(bundle))
    raw = PAGE.read_bytes()
    verify(raw, bundle)
    print(PAGE.name, len(raw), "bytes")


if __name__ == "__main__":
    main()
