"""Build a local Linux pilot using only the Python standard library."""

import argparse
import hashlib
from pathlib import Path

from tools import lantern_latch_pulse_gap_window_resume_cli as cli
from tools.sale_times import require

from .lantern_latch_pulse_gap_display_kit import archive

ROOT = Path(__file__).resolve().parents[1]
NAME = "OfferWatch-Resume"
FILE = ROOT / "artifacts" / (NAME + ".zip")
GUIDE = ROOT / "pilot/lantern-latch-pulse-gap-window-resume.ko.md"
MODULES = (
    "flash",
    "latch_pulse",
    "latch_pulse_csv",
    "latch_pulse_wire",
    "latch_pulse_gate",
    "latch_pulse_gap_window_topics",
    "latch_pulse_gap_window_topics_cli",
    "latch_pulse_gap_window_resume",
    "latch_pulse_gap_window_resume_cli",
    "latch_pulse_gap_window_pair",
    "latch_pulse_gap_window_pair_audit",
    "latch_pulse_gap_window_recheck",
    "latch_pulse_gap_window_recheck_fit",
)


def app():
    files = {
        "__main__.py": b"from tools.lantern_latch_pulse_gap_window_resume_cli import main\nmain()\n",
        "tools/__init__.py": b"",
    }
    for module in MODULES:
        path = f"tools/lantern_{module}.py"
        files[path] = (ROOT / path).read_bytes()
    return archive(files)


def build():
    entries = {"START.ko.md": GUIDE.read_bytes(), NAME + ".pyz": app(), **cli.example()}
    return archive({NAME + "/" + k: v for k, v in entries.items()})


def verify(body):
    require(build() == body)
    for file in (FILE, ROOT / FILE.name):
        if file.exists():
            require(file.resolve() == file and file.read_bytes() == body)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true")
    body = build()
    if parser.parse_args().build:
        require(FILE.resolve() == FILE)
        FILE.parent.mkdir(exist_ok=True)
        FILE.write_bytes(body)
    verify(body)
    print(FILE.name, len(body), hashlib.sha256(body).hexdigest())
