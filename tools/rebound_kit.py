"""Distribute the dependency-free offline lab, merchant price replay and receiver tests."""

import argparse
import io
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "OfferWatch-Rebound"
ZIP = ROOT / "artifacts" / (NAME + ".zip")
FILES = (
    "pilot/rebound-start.ko.md",
    "pilot/rebound-prices.ko.md",
    "pilot/rebound-drop.ko.md",
    "docs/rebound.ko.html",
    "examples/rebound/prices.json",
    "tools/rebound.cjs",
    "tools/rebound_window.cjs",
    "tools/rebound_drop.cjs",
    "optional/rebound_sink.cjs",
    "tests/rebound.test.cjs",
    "tests/rebound-window.test.cjs",
    "tests/rebound-drop.test.cjs",
    "tests/rebound-sink.test.cjs",
)


def package():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name in sorted(FILES):
            f = ROOT / name
            if f.resolve() != f or not f.is_file() or not f.stat().st_size:
                raise ValueError("A required source is not a public regular file")
            dest = "START.ko.md" if name == "pilot/rebound-start.ko.md" else name
            entry = zipfile.ZipInfo(NAME + "/" + dest)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            data = f.read_bytes()
            if dest == "START.ko.md":
                data = data.replace(b"](../docs/", b"](docs/").replace(
                    b"](rebound-", b"](pilot/rebound-"
                )
            z.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)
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
                parser.exit(1, "Rebuild with python3 -B -m tools.rebound_kit\n")
    else:
        if ZIP.resolve() != ZIP:
            parser.exit(1, "Expected a local archive path.\n")
        ZIP.parent.mkdir(exist_ok=True)
        ZIP.write_bytes(data)
    print(ZIP.name, len(data), "bytes")


if __name__ == "__main__":
    main()
