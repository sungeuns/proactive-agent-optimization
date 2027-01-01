"""Compose the local rescheduling trial as a reproducible, executable ZIP."""

import argparse
import io
import zipfile

from tools import launch_kit as base

ROOT = base.ROOT
ZIP = ROOT / "artifacts/OfferWatch-Shift.zip"
PLUGIN = "offerwatch-shift/offerwatch-shift.php"


def package():
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(base.package())) as original,
        zipfile.ZipFile(out, "w") as dest,
    ):
        files = {
            k: original.read(k)
            for k in original.namelist()
            if k.endswith(".py") or k == base.PLUGIN
        }
        files["__main__.py"] = b"from tools.shift import main\nmain()\n"
        for name in ("shift", "shift_watch", "shift_demo"):
            key = "tools/" + name + ".py"
            files[key] = (ROOT / key).read_bytes()
        files[PLUGIN] = (ROOT / "woocommerce" / PLUGIN).read_bytes()
        files["README.ko.md"] = (ROOT / "pilot/shift.ko.md").read_bytes()
        for key, raw in sorted(files.items()):
            info = zipfile.ZipInfo(key)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            dest.writestr(info, raw)
    return out.getvalue()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    if p.parse_args().check:
        source = ZIP if ZIP.is_file() else ROOT / ZIP.name
        if source.read_bytes() != package():
            p.exit(1, "Rebuild the Shift example\n")
    else:
        ZIP.parent.mkdir(exist_ok=True)
        if ZIP.resolve() != ZIP:
            p.exit(1, "Expected a local archive\n")
        ZIP.write_bytes(package())
    print(ZIP.name)
