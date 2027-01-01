"""Build the isolated OfferWatch read-only adapter from the reviewed local libraries."""

import argparse
import hashlib
import io
import zipfile

from tools import lantern_latch_pulse_assistant as assistant

from . import lantern_latch_pulse_choose as choose
from . import lantern_latch_pulse_kit as base

ROOT = base.ROOT
ZIP = ROOT / "artifacts/OfferWatch-Assistant.zip"
GUIDE = ROOT / "pilot/lantern-latch-pulse-assistant.ko.md"


def baseline():
    """Historical synthetic trials only. Never publish as the current executable."""
    return _assemble(False)


def build():
    return _assemble(True)


def _assemble(protected):
    choose.require((assistant.TITLE, assistant.DETAIL) == (choose.TITLE, choose.DETAIL))
    with zipfile.ZipFile(io.BytesIO(base.build())) as src:
        items = {
            k: src.read(k)
            for k in src.namelist()
            if k.startswith("tools/") and k.endswith(".py")
        }
    items["tools/lantern_latch_pulse_assistant.py"] = (
        ROOT / "tools/lantern_latch_pulse_assistant.py"
    ).read_bytes()
    items["__main__.py"] = (
        b"from tools.lantern_latch_pulse_assistant import main\nmain()\n"
    )
    if protected:
        target = "tools/lantern_latch_pulse_confirm.py"
        items[target] = (ROOT / target).read_bytes()
        items["__main__.py"] = (
            b"from tools.lantern_latch_pulse_confirm import main\nmain()\n"
        )
        items["START.ko.md"] = GUIDE.read_bytes()
    else:
        items["START.ko.md"] = (
            ROOT / "tools/lantern_latch_pulse_assistant_baseline.md"
        ).read_bytes()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, data in sorted(items.items()):
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)
    return out.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true")
    args = parser.parse_args()
    blob = build()
    if args.build:
        ZIP.parent.mkdir(exist_ok=True)
        choose.require(ZIP.resolve() == ZIP)
        ZIP.write_bytes(blob)
    path = ZIP if ZIP.exists() else ROOT / ZIP.name
    choose.require(path.read_bytes() == blob)
    print(ZIP.name, len(blob), hashlib.sha256(blob).hexdigest())


if __name__ == "__main__":
    main()
