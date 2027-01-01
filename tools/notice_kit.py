"""Pack the trusted local host and the unchanged Handoff client for an offline lab."""

import argparse
import io
import zipfile

from tools import handoff_kit

ROOT = handoff_kit.ROOT
ZIP = ROOT / "artifacts/OfferWatch-Notice.zip"


def package():
    inner = handoff_kit.package()
    output = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(inner)) as z:
        assets = {
            name: z.read(name) for name in z.namelist() if name.startswith("tools/")
        }
    for src in ("notice.py", "notice_owner.py", "notice_demo.py", "notice_window.py"):
        name = "tools/" + src
        assets[name] = (ROOT / name).read_bytes()
    assets["OfferWatch-Handoff.zip"] = inner
    assets["README.ko.md"] = (ROOT / "pilot/notice.ko.md").read_bytes()
    assets["handoff.ko.md"] = (ROOT / "pilot/handoff.ko.md").read_bytes()
    assets["packing.ko.md"] = (ROOT / "pilot/packing.ko.md").read_bytes()
    assets["__main__.py"] = b"from tools.notice_demo import main\nmain()\n"
    with zipfile.ZipFile(output, "w") as kit:
        for name, body in sorted(assets.items()):
            item = zipfile.ZipInfo(name)
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            item.compress_type = zipfile.ZIP_DEFLATED
            kit.writestr(item, body)
    return output.getvalue()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    path = ZIP
    if cli.parse_args().check:
        if not path.exists():
            path = ROOT / ZIP.name
        if path.read_bytes() != package():
            cli.exit(1, "Rebuild the notice kit\n")
    else:
        if path.resolve() != path:
            cli.exit(1, "Expected a local ZIP\n")
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(package())
    print(path)
