"""Self-contained preferred time watch for isolated merchant trials."""

import argparse
import io
import zipfile
from pathlib import Path

from tools import retime_kit

ROOT = Path(__file__).resolve().parents[1]
ZIP = ROOT / "artifacts/OfferWatch-Evening.zip"


CORE = ROOT / "artifacts/OfferWatch-Evening-core.zip"


def package():
    return build(True)


def core():
    return build(False)


def build(public):
    body = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(retime_kit.package())) as base,
        zipfile.ZipFile(body, "w") as archive,
    ):
        assets = {
            name: base.read(name)
            for name in base.namelist()
            if name.startswith("tools/")
        }
        assets["__main__.py"] = b"from tools.evening import main\nmain()\n"
        for name in ("tools/evening.py", "tools/evening_demo.py"):
            assets[name] = (ROOT / name).read_bytes()
        for slug in ("window", "sprint", "evening"):
            plugin = f"offerwatch-{slug}/offerwatch-{slug}.php"
            assets[plugin] = (ROOT / "woocommerce" / plugin).read_bytes()
        assets["README.ko.md"] = (ROOT / "pilot/evening.ko.md").read_bytes()
        if public:
            assets["__main__.py"] = (
                b"import sys\nif sys.argv[1:2] == ['refresh']:\n"
                b"    from tools.evening_refresh import main\n"
                b"else:\n    from tools.evening import main\nmain()\n"
            )
            module = "tools/evening_refresh.py"
            assets[module] = (ROOT / module).read_bytes()
            plugin = "offerwatch-evening-public/offerwatch-evening-public.php"
            assets[plugin] = (ROOT / "woocommerce" / plugin).read_bytes()
            assets["REFRESH.ko.md"] = (
                ROOT / "pilot/evening-refresh.ko.md"
            ).read_bytes()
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
            cli.exit(1, "Rebuild the evening kit\n")
    else:
        ZIP.parent.mkdir(exist_ok=True)
        if ZIP.resolve() != ZIP:
            cli.exit(1, "Expected local ZIP\n")
        if CORE.resolve() != CORE:
            cli.exit(1, "Expected local core ZIP\n")
        CORE.write_bytes(core())
        ZIP.write_bytes(package())
    print(dest)
