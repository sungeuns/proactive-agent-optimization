"""Rebuild the local two-arm comparison and the optional Band converter."""

import argparse
import hashlib
import io
import json
import subprocess
import zipfile

from tools import lantern_latch_pulse_gap_band_cli as cli
from tools.sale_times import require

from . import lantern_latch_pulse_gap_band_kit as band
from . import lantern_latch_pulse_gap_display_adaptive as adaptive
from . import lantern_latch_pulse_gap_display_dwell as dwell
from . import lantern_latch_pulse_gap_display_full as full
from . import lantern_latch_pulse_gap_display_guard as guard
from . import lantern_latch_pulse_gap_display_shop as shop
from . import lantern_latch_pulse_gap_display_trace as trace

ROOT = band.ROOT
NAME = "OfferWatch-Display.zip"
FILE = ROOT / "artifacts" / NAME
GUIDE = ROOT / "pilot/lantern-latch-pulse-gap-display.ko.md"
ENGINE = ROOT / "tools/lantern_latch_pulse_gap_display.cjs"


def archive(sources):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as handle:
        for name, body in sorted(sources.items()):
            z = zipfile.ZipInfo(name)
            z.create_system = 3
            z.external_attr = 0o100644 << 16
            handle.writestr(z, body, compress_type=zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def converter():
    src = "tools/lantern_latch_pulse_gap_display_import.py"
    with zipfile.ZipFile(io.BytesIO(band.build())) as source:
        code = {
            name: source.read(name)
            for name in source.namelist()
            if name.startswith("tools/") and name.endswith(".py")
        }
    code[src] = (ROOT / src).read_bytes()
    code["__main__.py"] = (
        b"from tools.lantern_latch_pulse_gap_display_import import main\nmain()\n"
    )
    return archive(code)


def build():
    n, first, rows, last, caps = cli.example()
    require(n == 14 and ENGINE.resolve() == ENGINE)
    sources = {
        "OfferWatch-Display.cjs": ENGINE.read_bytes(),
        "START.ko.md": GUIDE.read_bytes(),
        "Band-to-Display.pyz": converter(),
        "band/opening.csv": first,
        "band/closing.csv": last,
        "band/changes.csv": rows,
        "band/budgets.json": cli.p.encode(caps),
    }
    sample = json.loads(
        subprocess.check_output(
            [
                "node",
                "-e",
                'process.stdout.write(JSON.stringify(require("./tools/lantern_latch_pulse_gap_display.cjs").sample()))',
            ],
            cwd=ROOT,
        )
    )
    for path, group in (
        ("sample", sample),
        ("full", full.inputs(full.read())),
        ("partial", trace.inputs(shop.read())),
        ("long", dwell.inputs(dwell.read(), "both")),
        ("short", dwell.inputs(dwell.read(), "short")),
        ("adaptive", adaptive.csvs(adaptive.read()["cases"][1])),
        ("surprise", adaptive.csvs(adaptive.read()["cases"][3])),
        ("guard", guard.inputs(guard.read(), "guard")),
        ("lost", guard.inputs(guard.read(), "lost")),
    ):
        for name, body in zip(("watch", "prices", "screen"), group, strict=True):
            sources[f"{path}/{name}.csv"] = body.encode("ascii")
    return archive(
        {"OfferWatch-Display/" + key: value for key, value in sources.items()}
    )


def verify(raw):
    require(raw == build())
    for p in (FILE, ROOT / NAME):
        if p.exists():
            require(p.resolve() == p and p.read_bytes() == raw)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true")
    data = build()
    if parser.parse_args().build:
        require(FILE.resolve() == FILE)
        FILE.parent.mkdir(exist_ok=True)
        FILE.write_bytes(data)
    verify(data)
    print(NAME, len(data), hashlib.sha256(data).hexdigest())
