"""Offline demo and executable client, with Settle, Select, Next and Sprint for a local test shop."""

import argparse
import io
import zipfile

from tools import handoff_kit

ROOT = handoff_kit.ROOT
ZIP = ROOT / "artifacts/OfferWatch-Settle.zip"


def companion():
    """Extra host and merchant examples, kept separate from the measured executable."""
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as kit:
        for rel in (
            "pilot/settle-device.ko.md",
            "tools/settle_limit.py",
            "tools/settle_slack.py",
            "woocommerce/offerwatch-settle-start/offerwatch-settle-start.php",
        ):
            item = zipfile.ZipInfo(
                rel.removeprefix("woocommerce/").removeprefix("pilot/")
            )
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            item.compress_type = zipfile.ZIP_DEFLATED
            kit.writestr(item, (ROOT / rel).read_bytes())
    return stream.getvalue()


def package():
    stream = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(handoff_kit.package())) as base,
        zipfile.ZipFile(stream, "w") as kit,
    ):
        assets = {n: base.read(n) for n in base.namelist()}
        assets["handoff.ko.md"] = assets["README.ko.md"]
        assets["__main__.py"] = b"from tools.settle import main\nmain()\n"
        for name in (
            "tools/settle.py",
            "tools/settle_demo.py",
            "tools/notice.py",
            "tools/notice_owner.py",
            "tools/notice_window.py",
        ):
            assets[name] = (ROOT / name).read_bytes()
        plugin = "offerwatch-settle/offerwatch-settle.php"
        assets[plugin] = (ROOT / "woocommerce" / plugin).read_bytes()
        assets["README.ko.md"] = (ROOT / "pilot/settle.ko.md").read_bytes()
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
            cli.exit(1, "Rebuild the Settle kit\n")
    else:
        if path.resolve() != path:
            cli.exit(1, "Expected local ZIP\n")
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(package())
    print(path)
