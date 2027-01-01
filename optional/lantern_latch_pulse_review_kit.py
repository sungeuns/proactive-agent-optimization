"""Repackage the same local gate and reader with a manual terminal entry point."""

import argparse
import io
import zipfile

from . import lantern_latch_pulse_assistant_kit as kit
from . import lantern_latch_pulse_choose as q
from . import lantern_latch_pulse_confirm_trial as trial

NAME = "OfferWatch-Review.pyz"
ENTRY = kit.ROOT / "tools/lantern_latch_pulse_review.py"
GUIDE = kit.ROOT / "pilot/lantern-latch-pulse-review.ko.md"
PATH = kit.ROOT / "artifacts" / NAME


def build():
    source = kit.build()
    q.require(q.digest(source) == trial.SHA)
    output = io.BytesIO()
    edits = {"__main__.py": ENTRY, "START.ko.md": GUIDE}
    with (
        zipfile.ZipFile(io.BytesIO(source)) as src,
        zipfile.ZipFile(output, "w") as dst,
    ):
        q.require(edits.keys() <= set(src.namelist()))
        for entry in src.infolist():
            name = entry.filename
            data = edits[name].read_bytes() if name in edits else src.read(name)
            dst.writestr(entry, data)
    return output.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true")
    result = build()
    if parser.parse_args().build:
        q.require(PATH.resolve() == PATH)
        PATH.parent.mkdir(exist_ok=True)
        PATH.write_bytes(result)
    if PATH.exists():
        q.require(PATH.read_bytes() == result)
    print(NAME, len(result), q.digest(result))
