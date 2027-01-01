"""Small offline kit with demonstration inputs only."""

import json
import sys
import zipfile

from tools import offerwatch_renew_mirror as seller

from . import catch_renew_mirror as lab
from . import catch_renew_mirror_ready as ready
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-RelayScreen.zip"


def bundle():
    data = lab.OUT.read_bytes()
    need(json.loads(data) == lab.compute())
    repeat = ready.OUT.read_bytes()
    need(json.loads(repeat) == ready.compute())
    files = {
        "실습.html": source("docs/renew-mirror.ko.html"),
        "시작.ko.md": source("pilot/renew-mirror.ko.md"),
        "판매자.ko.md": source("pilot/renew-mirror-publisher.ko.md"),
        "재사용.ko.md": source("pilot/renew-revisit.ko.md"),
        "try.py": source("tools/offerwatch_renew_revisit.py"),
        "publish.py": source("tools/offerwatch_renew_mirror.py"),
        "watch.py": source("tools/offerwatch_renew_pool.py"),
        "replay.py": source("examples/renew-mirror/replay.py"),
        "experiment.json": data,
        "prepared.json": repeat,
        "prices.csv": seller.sample(),
    }
    return _zip(files)


def main():
    raw = bundle()
    if sys.argv[1:] == ["--write"]:
        KIT.parent.mkdir(exist_ok=True)
        need(KIT.resolve() == KIT)
        if KIT.exists():
            with zipfile.ZipFile(KIT) as old:
                need(
                    {"watch.py", "publish.py", "try.py", "experiment.json"}.issubset(
                        old.namelist()
                    )
                )
        KIT.write_bytes(raw)
    paths = [p for p in (KIT, ROOT / KIT.name) if p.exists()]
    need(paths and all(p.read_bytes() == raw for p in paths))
    print(KIT.name, len(raw), sha(raw))


if __name__ == "__main__":
    main()
