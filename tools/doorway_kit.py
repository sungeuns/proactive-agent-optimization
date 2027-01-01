"""Bundle the offline Doorway example with two opt-in local WooCommerce trials."""

import argparse
import io
import zipfile
from pathlib import Path

from . import doorway_plugin, pack_woo

ROOT = Path(__file__).resolve().parents[1]
NAME = "OfferWatch-Doorway"
ZIP = ROOT / "artifacts" / (NAME + ".zip")
GUIDE = "pilot/doorway-start.ko.md"
FILES = (
    GUIDE,
    "docs/doorway.ko.html",
    "examples/doorway/demo.cjs",
    "tools/doorway.cjs",
    "tools/doorway_budget.cjs",
    "tests/doorway-budget.test.cjs",
    "tools/signpost.cjs",
    "tests/doorway.test.cjs",
)


def contents():
    # Rebuild the inner plugins from their manifests. The Signpost JS reader
    # is a local dependency, independent of the optional Signpost plugin.
    files = {
        "plugins/" + pack_woo.PRICE_ZIP.name: pack_woo.price_package(),
        "plugins/" + doorway_plugin.ZIP.name: doorway_plugin.package(),
    }
    for name in FILES:
        path = ROOT / name
        if path.resolve() != path or not path.is_file() or not path.stat().st_size:
            raise ValueError(f"Expected a regular public source file at {name}")
        data = path.read_bytes()
        if name == GUIDE:
            files["START.ko.md"] = data.replace(b"](../", b"](")
        else:
            files[name] = data
    return files


def package():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, body in sorted(contents().items()):
            info = zipfile.ZipInfo(NAME + "/" + name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, body, compress_type=zipfile.ZIP_DEFLATED)
    return out.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = package()
    if args.check:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if len(archive.namelist()) != len(FILES) + 2 or archive.testzip():
                parser.exit(1, "Invalid standalone example\n")
        for path in (ZIP, ROOT / ZIP.name):
            if path.resolve() != path or path.exists() and path.read_bytes() != data:
                parser.exit(1, "Rebuild with python3 -B -m tools.doorway_kit\n")
    else:
        if ZIP.resolve() != ZIP:
            parser.exit(1, "Expected a local archive path.\n")
        ZIP.parent.mkdir(exist_ok=True)
        ZIP.write_bytes(data)
    print(ZIP.name, len(data), "bytes")


if __name__ == "__main__":
    main()
