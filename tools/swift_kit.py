"""Build an offline example and opt-in WooCommerce batch client for test stores."""

import argparse
import io
import zipfile

from tools import nativewatch_kit as base

ROOT = base.ROOT
ZIP = ROOT / "artifacts/OfferWatch-Swift.zip"
PLUGIN = base.launch_kit.PLUGIN


def package():
    buf = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(base.package())) as original,
        zipfile.ZipFile(buf, "w") as out,
    ):
        files = {k: original.read(k) for k in original.namelist()}
        files["tools/swift.py"] = (ROOT / "tools/swift.py").read_bytes()
        files["README.ko.md"] = (ROOT / "pilot/swift.ko.md").read_bytes()
        files["__main__.py"] = b"from tools.swift import main\nmain()\n"
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            out.writestr(info, data)
    return buf.getvalue()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    if cli.parse_args().check:
        path = ZIP if ZIP.is_file() else ROOT / ZIP.name
        if path.read_bytes() != package():
            cli.exit(1, "Rebuild the Swift ZIP\n")
    else:
        ZIP.parent.mkdir(exist_ok=True)
        if ZIP.resolve() != ZIP:
            cli.exit(1, "Expected a local file\n")
        ZIP.write_bytes(package())
    print(ZIP.name)
