"""Build an offline seller/agent retention experiment with example exports."""

import argparse
import io
import zipfile

from tools import lantern_latch_pulse_pool_cli as cli
from tools.sale_times import require

from . import lantern_latch_pulse_choose as q

ROOT = q.ROOT
NAME = "OfferWatch-History.pyz"
FILE = ROOT / "artifacts" / NAME
GUIDE = ROOT / "pilot/lantern-latch-pulse-pool.ko.md"


def build():
    sources = {
        "__main__.py": b"from tools.lantern_latch_pulse_pool_cli import main\nmain()\n",
        "tools/__init__.py": b"",
        "START.ko.md": GUIDE.read_bytes(),
        "example/budgets.json": q.canonical({"BOOK": 100000}),
    }
    for i, raw in enumerate(cli.examples(), 1):
        sources[f"example/day{i}.csv"] = raw
    for module in [
        "lantern_flash",
        *(
            "lantern_latch_pulse" + name
            for name in (
                "",
                "_wire",
                "_csv",
                "_gate",
                "_time",
                "_local",
                "_pool",
                "_history",
                "_pool_cli",
            )
        ),
    ]:
        path = ROOT / "tools" / (module + ".py")
        require(path.resolve() == path)
        sources["tools/" + path.name] = path.read_bytes()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, body in sorted(sources.items()):
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, body, compress_type=zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def verify(blob):
    paths = [p for p in (FILE, ROOT / NAME) if p.exists()]
    if paths:
        require(all(p.read_bytes() == blob for p in paths))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true")
    data = build()
    if parser.parse_args().build:
        require(FILE.resolve() == FILE)
        FILE.parent.mkdir(exist_ok=True)
        FILE.write_bytes(data)
    verify(data)
    print(NAME, len(data), q.digest(data))
