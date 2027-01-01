"""Build a deterministic standalone example and its unpackable Chromium extension."""

import argparse
import io
import zipfile
from pathlib import Path

from . import allowance_plugin, coverage_plugin, pack_woo

ROOT = Path(__file__).resolve().parents[1]
NAME = "OfferWatch-Bookmark"
ZIP = ROOT / "artifacts" / (NAME + ".zip")
GUIDE = "pilot/bookmark-start.ko.md"
EXT = "tools/bookmark_extension/"
POPUP = ("manifest.json", "popup.html", "popup.css", "popup.js")
FILES = (
    "docs/bookmark.ko.html",
    "tools/bookmark.cjs",
    "tools/bookmark_agent.cjs",
    "examples/bookmark/demo.cjs",
    "tests/bookmark.test.cjs",
    "tests/bookmark-extension.test.cjs",
    "tests/allowance.test.cjs",
    "tests/recheck-rank.test.cjs",
    "tools/recheck_rank.cjs",
    "examples/recheck/demo.cjs",
    "tools/allowance.cjs",
    "tools/allowance_agent.cjs",
    "examples/allowance/demo.cjs",
)


def read(name):
    path = ROOT / name
    if path.resolve() != path or not path.is_file() or not path.stat().st_size:
        raise ValueError("Expected local source " + name)
    return path.read_bytes()


def extension():
    return {name: read(EXT + name) for name in POPUP} | {
        "bookmark.js": read("tools/bookmark.cjs")
    }


def archive(files, prefix):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, body in sorted(files.items()):
            info = zipfile.ZipInfo(prefix + "/" + name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, body, compress_type=zipfile.ZIP_DEFLATED)
    return out.getvalue()


def plugins():
    return {
        "plugins/" + pack_woo.DELIVERY_ZIP.name: pack_woo.delivery_package(),
        "plugins/" + coverage_plugin.ZIP.name: coverage_plugin.package(),
        "plugins/" + allowance_plugin.ZIP.name: allowance_plugin.package(),
    }


def package():
    files = {k: read(k) for k in FILES}
    files.update(plugins())
    files.update({EXT + k: v for k, v in extension().items()})
    files["START.ko.md"] = read(GUIDE).replace(b"](../", b"](")
    return archive(files, NAME)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    body = package()
    if args.check:
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            if z.testzip() or len(z.namelist()) != len(FILES) + len(POPUP) + 2 + len(
                plugins()
            ):
                parser.exit(1, "Invalid Bookmark bundle\n")
        for path in (ZIP, ROOT / ZIP.name):
            if path.resolve() != path or path.exists() and path.read_bytes() != body:
                parser.exit(1, "Rebuild with python3 -B -m tools.bookmark_kit\n")
    else:
        if ZIP.resolve() != ZIP:
            parser.exit(1, "Invalid destination\n")
        ZIP.parent.mkdir(exist_ok=True)
        ZIP.write_bytes(body)
    print(ZIP.name, len(body), "bytes")


if __name__ == "__main__":
    main()
