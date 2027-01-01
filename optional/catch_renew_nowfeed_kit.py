"""A reproducible, offline merchant and agent kit for a single public guest basket."""

import hashlib
import io
import json
import sys
import zipfile

from tools import offerwatch_renew_nowfeed as wire
from tools import offerwatch_renew_nowfeed_cli as cli

from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-NowFeed.zip"
BASE = "https://shop.example/demo/"
CHANNEL = "Demo"
CAP = 280000
PIN = "9ec1ed725f35db3c7c175c43e4a3db6c8ab92634dc07a63c6b91d68069c97689"


def app():
    return _zip(
        {
            "__main__.py": b"from tools.offerwatch_renew_nowfeed_cli import main\nraise SystemExit(main())\n",
            "tools/__init__.py": b"",
            **{
                f"tools/offerwatch_renew_{name}.py": source(
                    f"tools/offerwatch_renew_{name}.py"
                )
                for name in (
                    "dailywatch",
                    "offercheck",
                    "offercheck_quote",
                    "quotepulse",
                    "nowfeed",
                    "nowfeed_drop",
                    "nowfeed_cli",
                )
            },
        }
    )


def sample():
    raw = source("results/measured/catch-renew-nowfeed.json")
    cli.require(hashlib.sha256(raw).hexdigest() == PIN)
    store = []
    readings = []
    expected = []
    for row in json.loads(raw)["trial"]:
        quote = json.loads(row["source"])
        store.append({"at": quote["at"], "amount": quote["quote"]["basket_minor"]})
        if row["published"]:
            head = row["published"]
        if "scan" not in row:
            continue
        readings.append(
            {
                "article": wire.article(head).decode("ascii"),
                "confirmed": json.loads(row["verify"])["quote"]["basket_minor"],
            }
        )
        expected.append(
            {
                "rev": head["rev"],
                "decision": row["answer"].get("blog_both", "repeat"),
                "candidate": "blog_both" in row["view"]["seen"],
            }
        )
    store = cli.jsonl(store)
    inputs = cli.jsonl(readings)
    output = cli.jsonl(expected)
    cli.require(cli.watch(inputs, CHANNEL, CAP) == output)
    site = cli.build(BASE, CHANNEL, store, cli.APPROVE, hints=True)
    with zipfile.ZipFile(io.BytesIO(site)) as z:
        for line in readings:
            article = line["article"].encode()
            cli.require(z.read(wire.link(wire.read(article), "both")) == article)
        drops = z.read("drops.jsonl")
    candidates = cli.select(drops, CHANNEL, CAP)
    cli.require(len(candidates.splitlines()) == 21)
    cli.require(sum(x["candidate"] for x in expected) == 13)
    return {
        "store.jsonl": store,
        "readings.jsonl": inputs,
        "drops.jsonl": drops,
        "expected-filter.jsonl": candidates,
        "expected-watch.jsonl": output,
    }


def bundle():
    guide = source("pilot/renew-nowfeed.ko.md").replace(
        b"../docs/renew-nowfeed.ko.html", b"NowFeed.html"
    )
    return _zip(
        {
            **sample(),
            "NowFeed.pyz": app(),
            "NowFeed.html": source("docs/renew-nowfeed.ko.html"),
            "README.ko.md": guide,
        }
    )


def main():
    cli.require(sys.argv[1:] in ([], ["--write"]))
    blob = bundle()
    if sys.argv[1:]:
        KIT.parent.mkdir(parents=True, exist_ok=True)
        with KIT.open("xb") as f:
            f.write(blob)
    for path in (KIT, ROOT / KIT.name):
        if path.exists():
            cli.require(path.read_bytes() == blob)
    print(KIT.name, len(blob), hashlib.sha256(blob).hexdigest())


if __name__ == "__main__":
    main()
