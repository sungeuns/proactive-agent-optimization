"""Build a self-contained experimental WooCommerce watch for an approved guest session."""

import argparse
import io
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ZIP = ROOT / "artifacts/OfferWatch-Clock.zip"


def package():
    body = io.BytesIO()
    with zipfile.ZipFile(body, "w") as archive:
        for name, data in (
            ("__main__.py", b"from tools.store_clock import main\nmain()\n"),
            ("tools/__init__.py", b""),
            ("tools/revisit.py", (ROOT / "tools/revisit.py").read_bytes()),
            ("tools/lead_reader.py", (ROOT / "tools/lead_reader.py").read_bytes()),
            ("tools/store_clock.py", (ROOT / "tools/store_clock.py").read_bytes()),
            ("tools/woo_watch.py", (ROOT / "tools/woo_watch.py").read_bytes()),
            ("README.ko.md", (ROOT / "pilot/store-clock.ko.md").read_bytes()),
        ):
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            entry.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(entry, data)
    return body.getvalue()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    if cli.parse_args().check:
        if ZIP.read_bytes() != package():
            cli.exit(1, "Rebuild the clock kit\n")
    else:
        ZIP.parent.mkdir(exist_ok=True)
        if ZIP.resolve() != ZIP:
            cli.exit(1, "Expected local ZIP\n")
        ZIP.write_bytes(package())
    print(ZIP)
