"""Self-contained guest sampler and local Woo plugin for isolated merchant trials."""

import argparse
import io
import zipfile
from pathlib import Path

from tools import clock_kit

ROOT = Path(__file__).resolve().parents[1]
ZIP = ROOT / "artifacts/OfferWatch-Counter.zip"
PLUGIN = "woocommerce/offerwatch-counter/offerwatch-counter.php"


def package():
    body = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(clock_kit.package())) as base,
        zipfile.ZipFile(body, "w") as archive,
    ):
        assets = {
            name: base.read(name)
            for name in base.namelist()
            if name.startswith("tools/")
        }
        assets["__main__.py"] = b"from tools.counter import main\nmain()\n"
        assets["tools/counter.py"] = (ROOT / "tools/counter.py").read_bytes()
        assets["offerwatch-counter/offerwatch-counter.php"] = (
            ROOT / PLUGIN
        ).read_bytes()
        assets["README.ko.md"] = (ROOT / "pilot/counter.ko.md").read_bytes()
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
    if cli.parse_args().check:
        if ZIP.read_bytes() != package():
            cli.exit(1, "Rebuild the counter kit\n")
    else:
        ZIP.parent.mkdir(exist_ok=True)
        if ZIP.resolve() != ZIP:
            cli.exit(1, "Expected local ZIP\n")
        ZIP.write_bytes(package())
    print(ZIP)
