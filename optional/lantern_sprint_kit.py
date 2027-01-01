"""Package the offline calculator and a paired seller and agent rehearsal."""

import argparse

from tools.bookmark_kit import ROOT, archive, read

from . import lantern_flash_kit as inbox
from . import lantern_sprint_trial as trial

NAME = "OfferWatch-ZoneAudit"
KIT = ROOT / "artifacts" / (NAME + ".zip")
PAGE = ROOT / "artifacts" / (NAME + ".ko.html")
GUIDE = "pilot/lantern-sprint.ko.md"
REPORT = "research/lantern-sprint.ko.md"
WEB = "docs/lantern-sprint.ko.html"


def build():
    summary = trial.report()
    record = trial.load("repeat")["record"]
    rehearsal = inbox.example(record)
    web = read(WEB)
    files = {
        WEB: web,
        GUIDE: read(GUIDE),
        REPORT: read(REPORT).split("\n## 저장소에서 재현하기".encode())[0],
        "START.ko.md": read(GUIDE).replace(b"](../", b"]("),
        "lab.json": trial.canonical(summary),
        "route.jsonl": trial.archive(record),
        "example.json": trial.canonical(rehearsal),
    }
    for name in (
        "sprint",
        "route",
        "tap",
        "peak",
        "bell",
        "tag_local",
        "flash",
        "flash_demo",
    ):
        path = "tools/lantern_" + name + ".py"
        files[path] = read(path)
    return web, archive(files, NAME)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = ap.parse_args()
    for file, content in zip((PAGE, KIT), build(), strict=True):
        if args.write:
            file.parent.mkdir(exist_ok=True, parents=True)
            file.write_bytes(content)
        if args.check and file.read_bytes() != content:
            raise SystemExit("Regenerate " + file.name)
        print(file.name, len(content), "bytes")
