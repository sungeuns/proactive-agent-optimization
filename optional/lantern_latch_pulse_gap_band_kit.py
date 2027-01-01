"""Deterministic offline public discount range publisher and private replay."""

import argparse
import hashlib
import io
import zipfile
from pathlib import Path

from tools import lantern_latch_pulse_gap_band_cli as cli
from tools.sale_times import require

ROOT = Path(__file__).resolve().parents[1]
NAME = "OfferWatch-Band.pyz"
FILE = ROOT / "artifacts" / NAME
GUIDE = ROOT / "pilot/lantern-latch-pulse-gap-band.ko.md"


def build():
    sources = {
        "tools/__init__.py": b"",
        "__main__.py": b"from tools.lantern_latch_pulse_gap_band_cli import main\nmain()\n",
        "START.ko.md": GUIDE.read_bytes(),
    }
    n, first, rows, last, caps = cli.example()
    require(n == 14)
    sources.update(
        {
            "shop/opening.csv": first,
            "shop/closing.csv": last,
            "shop/changes.csv": rows,
            "device/regular.json": cli.p.encode(caps),
            "device/deeper.json": cli.p.encode({"BOOK": 94000}),
            "device/outside.json": cli.p.encode({"BOOK": 99000}),
        }
    )
    for module in (
        "lantern_flash",
        *(
            "lantern_latch_pulse" + x
            for x in (
                "",
                "_csv",
                "_wire",
                "_gate",
                "_time",
                "_local",
                "_gap",
                "_gap_events",
                "_gap_rhythm",
                "_gap_compare",
                "_gap_fit",
                "_gap_band",
                "_gap_band_cli",
            )
        ),
    ):
        path = ROOT / "tools" / (module + ".py")
        require(path.resolve() == path)
        sources["tools/" + path.name] = path.read_bytes()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, body in sorted(sources.items()):
            z = zipfile.ZipInfo(name)
            z.create_system = 3
            z.external_attr = 0o100644 << 16
            archive.writestr(z, body, compress_type=zipfile.ZIP_DEFLATED)
    return buf.getvalue()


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
