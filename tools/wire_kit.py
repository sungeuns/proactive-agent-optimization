"""Build the local/staging-only WooCommerce price observation plugin."""

import argparse
import io
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ZIP = ROOT / "artifacts/OfferWatch-Wire.zip"
NAME = "offerwatch-wire"
PHP = f"woocommerce/{NAME}/{NAME}.php"
GUIDE = "pilot/wire.ko.md"


def package():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for filename, src in ((NAME + ".php", PHP), ("README.ko.md", GUIDE)):
            file = ROOT / src
            if file.resolve(strict=True) != file:
                raise ValueError("Expected a local file")
            info = zipfile.ZipInfo(NAME + "/" + filename)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, file.read_bytes())
    return buf.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    if parser.parse_args().check:
        zip_path = ZIP if ZIP.is_file() else ROOT / ZIP.name
        if zip_path.read_bytes() != package():
            parser.exit(1, "Rebuild the Wire staging ZIP\n")
    else:
        if ZIP.resolve() != ZIP:
            parser.exit(1, "Expected a local file\n")
        ZIP.parent.mkdir(exist_ok=True)
        ZIP.write_bytes(package())
    print(ZIP.name)
