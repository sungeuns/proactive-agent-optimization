"""Build the offline Go and Node exercise from its seven public inputs."""

import argparse
import tempfile

from tools.sale_times import require

from . import lantern_latch_pulse_gap_window_exchange as lab
from .lantern_latch_pulse_gap_display_kit import archive

NAME = "OfferWatch-Exchange"
FILE = lab.ROOT / "artifacts" / (NAME + ".zip")
SOURCES = (
    "CONTRACT.md",
    "START.ko.md",
    "vectors.json",
    "seller.go",
    "agent.cjs",
    "check.cjs",
    "experiment.cjs",
)


def build():
    lab.read()
    entries = {}
    for name in SOURCES:
        path = lab.EXAMPLE / name
        require(path.resolve() == path)
        entries[NAME + "/" + name] = path.read_bytes()
    return archive(entries)


def verify(raw):
    require(raw == build())
    for file in (FILE, lab.ROOT / FILE.name):
        if file.exists():
            require(file.resolve() == file and file.read_bytes() == raw)


def screen_replay():
    from . import lantern_latch_pulse_gap_window_exchange_panel as panel

    expected = panel.read()
    reader = ["node", lab.EXAMPLE / "check.cjs", "read"]
    with tempfile.TemporaryDirectory() as tmp:
        seller = lab.build(tmp)
        for year in panel.YEARS:
            for job in panel.jobs(seller, year):
                week, row = panel.week(job, reader)
                require(row == expected["years"][year][week])
        require(lab.differential(seller, 1000, reader) == lab.read()["random"])
    print("Checked the extra guard against all panel and seeded cases")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--build", action="store_true")
    cli.add_argument("--screen-replay", action="store_true")
    args = cli.parse_args()
    body = build()
    if args.build:
        require(FILE.resolve() == FILE)
        FILE.parent.mkdir(exist_ok=True)
        FILE.write_bytes(body)
    verify(body)
    if args.screen_replay:
        screen_replay()
    print(FILE.name, len(body), lab.digest(body))
