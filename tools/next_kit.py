"""Self-contained new sale watch for isolated merchant trials."""

import argparse
import io
import zipfile
from pathlib import Path

from tools import sprint_kit

ROOT = Path(__file__).resolve().parents[1]
ZIP = ROOT / "artifacts/OfferWatch-Next.zip"


def package():
    body = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(sprint_kit.package())) as base,
        zipfile.ZipFile(body, "w") as archive,
    ):
        assets = {
            name: base.read(name)
            for name in base.namelist()
            if name.startswith("tools/")
        }
        assets["__main__.py"] = b"from tools.next_sale import main\nmain()\n"
        assets["tools/cutoff.py"] = (ROOT / "tools/cutoff.py").read_bytes()
        for name in (
            "tools/next_sale.py",
            "tools/next_demo.py",
            "tools/cutoff_screen.py",
        ):
            assets[name] = (ROOT / name).read_bytes()
        for slug in ("next",):
            plugin = f"offerwatch-{slug}/offerwatch-{slug}.php"
            assets[plugin] = (ROOT / "woocommerce" / plugin).read_bytes()
        assets["README.ko.md"] = (ROOT / "pilot/next.ko.md").read_bytes()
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
            cli.exit(1, "Rebuild the next kit\n")
    else:
        ZIP.parent.mkdir(exist_ok=True)
        if ZIP.resolve() != ZIP:
            cli.exit(1, "Expected local ZIP\n")
        ZIP.write_bytes(package())
    print(dest)
