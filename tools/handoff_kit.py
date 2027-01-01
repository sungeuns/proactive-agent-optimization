"""Offline demo and executable client, with Select, Next and Sprint for a local test shop."""

import argparse
import io
import zipfile

from tools import packing_kit

ROOT = packing_kit.ROOT
ZIP = ROOT / "artifacts/OfferWatch-Handoff.zip"


def package():
    stream = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(packing_kit.package())) as base,
        zipfile.ZipFile(stream, "w") as kit,
    ):
        assets = {
            n: base.read(n)
            for n in base.namelist()
            if n.startswith(
                (
                    "tools/",
                    "offerwatch-select/",
                    "offerwatch-next/",
                    "offerwatch-sprint/",
                )
            )
            and not n.endswith("_demo.py")
        }
        assets["__main__.py"] = b"from tools.handoff import main\nmain()\n"
        for name in ("tools/handoff.py", "tools/handoff_demo.py"):
            assets[name] = (ROOT / name).read_bytes()
        assets["README.ko.md"] = (ROOT / "pilot/handoff.ko.md").read_bytes()
        assets["packing.ko.md"] = (ROOT / "pilot/packing.ko.md").read_bytes()
        assets["docs/next.ko.html"] = (ROOT / "docs/next.ko.html").read_bytes()
        for key, value in sorted(assets.items()):
            item = zipfile.ZipInfo(key)
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            item.compress_type = zipfile.ZIP_DEFLATED
            kit.writestr(item, value)
    return stream.getvalue()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    check = cli.parse_args().check
    path = ZIP
    if check:
        if not path.exists():
            path = ROOT / ZIP.name
        if path.read_bytes() != package():
            cli.exit(1, "Rebuild the handoff kit\n")
    else:
        if path.resolve() != path:
            cli.exit(1, "Expected local ZIP\n")
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(package())
    print(path)
