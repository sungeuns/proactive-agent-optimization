"""Build the local consumer, seller and agent trial from an explicit allowlist."""

import json
import sys
from hashlib import sha256

from tools import offerwatch_renew_firstinbox as client
from tools import offerwatch_renew_firstinbox_terms as rules

from . import catch_renew_firstinbox as study
from . import catch_renew_firstinbox_field as field
from . import catch_renew_firstinbox_store as store
from . import catch_renew_firstinbox_terms as terms
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

OUT = ROOT / "artifacts/OfferWatch-FirstInbox.zip"
need = study.need


def encode(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode()


def files():
    limits = terms.check()["budgets"]
    measured = store.frozen()
    local = field.frozen()
    summary = {
        "scope": "Separate local tests. Not delivery to real users.",
        "browser": study.check(),
        "selectiveCart": measured["chain"],
        "sixCalls": limits["6"],
        "nineCalls": limits["9"],
        "hermes": local,
        "demo": client.demo(),
    }
    through = 1900000000
    conditions = {
        "freeFrom": 100000,
        "delivery": 5000,
        "coupon": 3000,
        "through": through,
    }
    private = {
        "terms": conditions,
        "now": through + 1,
        "watches": [
            {"price": 100000, "prior": 102000, "limit": 100000, "coupon": True}
        ],
    }
    need(rules.shortlist(**private) == [0] and summary["demo"]["same_card"])
    return {
        "README.ko.md": source("pilot/renew-firstinbox.ko.md").replace(
            b"../docs/", b""
        ),
        "renew-firstinbox.ko.html": source("docs/renew-firstinbox.ko.html"),
        "renew-firstgrid-publish.ko.html": source(
            "docs/renew-firstgrid-publish.ko.html"
        ),
        "Publish.py": source("tools/offerwatch_renew_firstgrid.py"),
        "Read.py": source("tools/offerwatch_renew_firstgrid_read.py"),
        "Pages.py": source("tools/offerwatch_renew_firstgrid_split.py"),
        "Terms.py": source("tools/offerwatch_renew_firstinbox_terms.py"),
        "Inbox.py": source("tools/offerwatch_renew_firstinbox.py"),
        "conditions.json": encode(conditions),
        "private-example.json": encode(private),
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
