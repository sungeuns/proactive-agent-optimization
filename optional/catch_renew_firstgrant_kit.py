"""Build one offline lab containing the allocator, private queue and earlier cart commands."""

import json
import sys
from hashlib import sha256

from tools import offerwatch_renew_firstgrant_queue as queue

from . import catch_renew_firstcover_kit as previous
from . import catch_renew_firstgrant as study
from . import catch_renew_firstgrant_queue as rolling
from . import catch_renew_firstgrant_race as race
from . import catch_renew_firstgrant_time as timing
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

encode, need, offers = previous.encode, queue.need, queue.offers
OUT = ROOT / "artifacts/OfferWatch-FirstGrant.zip"


def files():
    entries = previous.files()
    for filename, name in [
        ("README.ko.md", "COVER.ko.md"),
        ("demo.json", "cover-demo.json"),
        ("observed.json", "cover-observed.json"),
    ]:
        entries[name] = entries.pop(filename)
    for tag in ("", "_cli", "_queue", "_offer", "_ledger"):
        path = "tools/offerwatch_renew_firstgrant" + tag + ".py"
        entries[path] = source(path)
    sample = source("examples/renew-firstgrant/requests.json")
    need(json.loads(sample) == offers.cli.SAMPLE)
    return entries | {
        "__main__.py": b"from tools.offerwatch_renew_firstgrant_queue import main\nraise SystemExit(main())\n",
        "README.ko.md": source("pilot/renew-firstgrant.ko.md")
        .replace(b"../docs/", b"")
        .replace(b"(renew-firstcover.ko.md)", b"(COVER.ko.md)"),
        "renew-firstgrant.ko.html": source("docs/renew-firstgrant.ko.html"),
        "demo.json": encode(offers.core.compare(offers.cli.SAMPLE)),
        "requests.json": sample,
        "quotes.json": encode(offers.SAMPLE),
        "offers.json": encode(offers.report(offers.SAMPLE)),
        "notice.json": offers.note(offers.book.decode(entries["board.json"])),
        "observed.json": encode(study.check()),
        "retries.json": encode(race.check()),
        "timing.json": encode(timing.check()),
        "queue.json": encode(rolling.check()),
    }


def bundle():
    return _zip(files())


def main():
    if sys.argv[1:] not in ([], ["--write"]):
        raise SystemExit("unexpected arguments")
    data = bundle()
    if sys.argv[1:]:
        OUT.parent.mkdir(exist_ok=True, parents=True)
        with OUT.open("xb") as f:
            f.write(data)
    for path in (OUT, ROOT / OUT.name):
        if path.exists():
            need(path.read_bytes() == data)
    print(OUT.name, len(data), sha256(data).hexdigest())


if __name__ == "__main__":
    main()
