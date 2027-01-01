"""Reproducible local agent and WooCommerce guest cart trial."""

import argparse
import io
import zipfile

from tools import launch_kit

ROOT = launch_kit.ROOT
ZIP = ROOT / "artifacts/OfferWatch-Native.zip"


def package():
    buf = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(launch_kit.package())) as base,
        zipfile.ZipFile(buf, "w") as archive,
    ):
        files = {
            k: base.read(k)
            for k in base.namelist()
            if k.endswith(".py") or k == launch_kit.PLUGIN
        }
        for name in ("nativewatch", "nativewatch_demo"):
            path = f"tools/{name}.py"
            files[path] = (ROOT / path).read_bytes()
        files["README.ko.md"] = (ROOT / "pilot/nativewatch.ko.md").read_bytes()
        files["__main__.py"] = b"from tools.nativewatch import main\nmain()\n"
        for name, value in sorted(files.items()):
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            entry.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(entry, value)
    return buf.getvalue()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    if cli.parse_args().check:
        file = ZIP if ZIP.is_file() else ROOT / ZIP.name
        if file.read_bytes() != package():
            cli.exit(1, "Rebuild Native ZIP\n")
    else:
        ZIP.parent.mkdir(exist_ok=True)
        if ZIP.resolve() != ZIP:
            cli.exit(1, "Expected a local file\n")
        ZIP.write_bytes(package())
    print(ZIP.name)
