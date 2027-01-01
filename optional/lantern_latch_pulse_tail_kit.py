"""Build the deterministic, offline OfferWatch-Tail archive and its examples."""

import argparse
import io
import zipfile

from tools import lantern_latch_pulse_tail_cli as cli
from tools.sale_times import require

from . import lantern_latch_pulse_pace_kit as base

ROOT = base.ROOT
NAME = "OfferWatch-Tail.pyz"
FILE = ROOT / "artifacts" / NAME
GUIDE = ROOT / "pilot/lantern-latch-pulse-tail.ko.md"


def build():
    with zipfile.ZipFile(io.BytesIO(base.build())) as parent:
        sources = {
            n: parent.read(n) for n in parent.namelist() if n.startswith("tools/")
        }
    sources["__main__.py"] = (
        b"from tools.lantern_latch_pulse_tail_cli import main\nmain()\n"
    )
    sources["START.ko.md"] = GUIDE.read_bytes()
    sources["example/budgets.json"] = base.q.canonical(cli.EXAMPLE_CAPS)
    for i, raw in enumerate(cli.examples(), 1):
        sources[f"example/day{i}.csv"] = raw
    for name in (
        "lantern_latch_pulse_tail",
        "lantern_latch_pulse_tail_resume",
        "lantern_latch_pulse_tail_session",
        "lantern_latch_pulse_tail_cli",
    ):
        path = ROOT / "tools" / f"{name}.py"
        require(path.resolve() == path)
        sources["tools/" + path.name] = path.read_bytes()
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
    print(NAME, len(data), base.q.digest(data))
