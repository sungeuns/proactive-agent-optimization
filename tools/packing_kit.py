"""Single-cart selection using the empty cart and a final ranking check."""

import argparse
import io
import zipfile
from pathlib import Path

from tools import bouquet_kit

ROOT = Path(__file__).resolve().parents[1]
ZIP = ROOT / "artifacts/OfferWatch-Packing.zip"


def package():
    body = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(bouquet_kit.package())) as base,
        zipfile.ZipFile(body, "w") as archive,
    ):
        assets = {
            name: base.read(name)
            for name in base.namelist()
            if name.startswith(("tools/", "offerwatch-"))
            and name != "tools/bouquet_demo.py"
        }
        assets["__main__.py"] = b"from tools.packing import main\nmain()\n"
        for name in (
            "tools/packing.py",
            "tools/packing_demo.py",
            "tools/packing_wire.py",
        ):
            assets[name] = (ROOT / name).read_bytes()
        for kind in ("packing", "select"):
            plugin = f"offerwatch-{kind}/offerwatch-{kind}.php"
            assets[plugin] = (ROOT / "woocommerce" / plugin).read_bytes()
        assets["README.ko.md"] = (ROOT / "pilot/packing.ko.md").read_bytes()
        for key, value in sorted(assets.items()):
            entry = zipfile.ZipInfo(key)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            entry.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(entry, value)
    return body.getvalue()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    dest = ZIP
    if cli.parse_args().check:
        if not dest.exists() and (ROOT / dest.name).is_file():
            dest = ROOT / dest.name
        if dest.read_bytes() != package():
            cli.exit(1, "Rebuild the packing kit\n")
    else:
        ZIP.parent.mkdir(exist_ok=True)
        if ZIP.resolve() != ZIP:
            cli.exit(1, "Expected local ZIP\n")
        ZIP.write_bytes(package())
    print(dest)
