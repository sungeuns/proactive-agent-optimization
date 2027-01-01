"""Make a portable local trial for one store or an agent combining private watches."""

import json
import sys
from hashlib import sha256

from tools import offerwatch_renew_firstgrid_split as client

from . import catch_renew_firstgrid as study
from . import catch_renew_firstgrid_budget as budget
from . import catch_renew_firstgrid_bytes as bodies
from . import catch_renew_firstgrid_extract as extracted
from . import catch_renew_firstgrid_latest as newest
from . import catch_renew_firstgrid_resume as resume
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

OUT = ROOT / "artifacts/OfferWatch-FirstGrid.zip"
need = study.need


def encode(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode()


def files():
    data = study.check()
    simulation = budget.frozen()
    pages = newest.check()
    tools = extracted.verify()
    demo = client.demo()
    need([len(r["check_cart"]) for r in demo] == [0, 1, 0])
    summary = {
        "scope": "Separate local trials, tool reads and simulations. No orders or external messages.",
        "observed": data,
        "httpBodies": bodies.check(),
        "reopenedDatabase": resume.replay(json.loads(study.RAW.read_bytes())),
        "demo": demo,
        "latest": pages["cases"]["100-253"],
        "firstRead": tools["unseen"]["totals"],
        "pooledSimulation": {
            k: v["1"] for k, v in simulation["comparisons"]["1"].items()
        },
        "recentPrices": simulation["distinct"]["price"]["scores"]["100"]["caps"]["3"],
    }
    rows = extracted.lab.offers(24)
    store = {"asof": max(r["start"] for r in rows), "store": "trial", "public": rows}
    need(store["asof"] < min(r["stop"] for r in rows))
    sample = {"run": "trial", "asof": store["asof"], "floor": 0, "public": rows}
    watch = {
        "store": "trial",
        "items": [
            {"id": rows[0]["id"], "sku": rows[0]["sku"], "cap": 110000, "enabled": True}
        ],
    }
    return {
        "README.ko.md": source("pilot/renew-firstgrid.ko.md").replace(
            b"../docs/renew-firstgrid", b"renew-firstgrid"
        ),
        "renew-firstgrid.ko.html": source("docs/renew-firstgrid.ko.html"),
        "renew-firstgrid-publish.ko.html": source(
            "docs/renew-firstgrid-publish.ko.html"
        ),
        "watch.json": encode(watch),
        "rows.json": encode(rows),
        "offers.jsonld": client.grid.graph(rows).encode(),
        "merchant.json": encode(store),
        "events.json": encode(sample),
        "Publish.py": source("tools/offerwatch_renew_firstgrid.py"),
        "Read.py": source("tools/offerwatch_renew_firstgrid_read.py"),
        "Pages.py": source("tools/offerwatch_renew_firstgrid_split.py"),
        "Latest.py": source("tools/offerwatch_renew_firstgrid_latest.py"),
        "observed.json": encode(summary),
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
