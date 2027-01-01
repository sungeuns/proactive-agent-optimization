"""Build the deterministic, offline OfferWatch-Gap archive and its examples."""

import argparse
import hashlib
import io
import zipfile
from pathlib import Path

from tools import lantern_latch_pulse_gap_cli as cli
from tools.sale_times import require

ROOT = Path(__file__).resolve().parents[1]
NAME = "OfferWatch-Gap.pyz"
FILE = ROOT / "artifacts" / NAME
GUIDE = ROOT / "pilot/lantern-latch-pulse-gap.ko.md"


def build():
    sources = {"tools/__init__.py": b""}
    sources["__main__.py"] = (
        b"from tools.lantern_latch_pulse_gap_cli import main\nmain()\n"
    )
    sources["START.ko.md"] = GUIDE.read_bytes()
    sources["example/budgets.json"] = cli.p.encode(cli.EXAMPLE_CAPS)
    sources["example/changes.csv"] = cli.example_changes()
    _, opening, changes, closing, caps = cli.trial.example()
    sources["trial/opening.csv"] = opening
    sources["trial/changes.csv"] = changes
    sources["trial/closing.csv"] = closing
    sources["trial/budgets.json"] = cli.p.encode(caps)
    for i, raw in enumerate(cli.examples(), 1):
        sources[f"example/day{i}.csv"] = raw
    for name in (
        "lantern_flash",
        "lantern_latch_pulse",
        "lantern_latch_pulse_csv",
        "lantern_latch_pulse_wire",
        "lantern_latch_pulse_gate",
        "lantern_latch_pulse_time",
        "lantern_latch_pulse_local",
        "lantern_latch_pulse_gap",
        "lantern_latch_pulse_gap_board",
        "lantern_latch_pulse_gap_events",
        "lantern_latch_pulse_gap_rhythm",
        "lantern_latch_pulse_gap_compare",
        "lantern_latch_pulse_gap_fit",
        "lantern_latch_pulse_gap_fit_view",
        "lantern_latch_pulse_gap_cli",
    ):
        path = ROOT / "tools" / f"{name}.py"
        require(path.resolve() == path)
        sources["tools/" + path.name] = path.read_bytes()
    template = "tools/lantern_latch_pulse_gap_fit.html"
    sources[template] = (ROOT / template).read_bytes()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, body in sorted(sources.items()):
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, body, compress_type=zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def verify(blob):
    require(blob == build())
    for path in (FILE, ROOT / NAME):
        if path.exists():
            require(path.resolve() == path and path.read_bytes() == blob)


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
