"""Distribute a minimal standalone Node example and synthetic seller data."""

import argparse
import io
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "OfferWatch-Dispatch"
ZIP = ROOT / "artifacts" / (NAME + ".zip")
FILES = (
    "pilot/dispatch.ko.md",
    "examples/dispatch/observations.json",
    "examples/dispatch/offer.json",
    "tests/dispatch-demo.test.cjs",
    "tests/dispatch.test.cjs",
    "tools/dispatch_demo.cjs",
    "tools/dispatch_first.cjs",
    "tools/dispatch_holds.cjs",
    "tools/stamp_agent.cjs",
    "tools/rung.js",
    "tools/stamp.js",
    "tools/rung_publish.cjs",
    "tools/stamp_publish.cjs",
    "tools/rejoin_agent.cjs",
    "tools/frontier_agent.cjs",
    "tools/frontier.js",
    "tools/patrol.cjs",
    "tools/switch.cjs",
    "tools/launch.js",
)


def package():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name in sorted(FILES):
            f = ROOT / name
            if f.resolve() != f or not f.is_file() or not f.stat().st_size:
                raise ValueError("A required source is not a public regular file")
            dest = "START.ko.md" if name == "pilot/dispatch.ko.md" else name
            entry = zipfile.ZipInfo(NAME + "/" + dest)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            z.writestr(entry, f.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    return out.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = package()
    if args.check:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if len(z.namelist()) != len(FILES) or z.testzip():
                parser.exit(1, "Invalid standalone example\n")
        for path in [ZIP, ROOT / ZIP.name]:
            if path.resolve() != path or path.exists() and path.read_bytes() != data:
                parser.exit(1, "Rebuild with python3 -B -m tools.dispatch_kit\n")
    else:
        if ZIP.resolve() != ZIP:
            parser.exit(1, "Expected a local archive path.\n")
        ZIP.parent.mkdir(exist_ok=True)
        ZIP.write_bytes(data)
    print(ZIP.name, len(data), "bytes")


if __name__ == "__main__":
    main()
