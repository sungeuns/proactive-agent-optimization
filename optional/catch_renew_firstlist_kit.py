"""Make a portable local trial for one store or an agent combining private watches."""

import json
import sys
from hashlib import sha256

from tools import offerwatch_renew_firstlist_follow as client

from . import catch_renew_firstlist as study
from . import catch_renew_firstlist_audit as audit
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

OUT = ROOT / "artifacts/OfferWatch-FirstList.zip"
need = study.need


def encode(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode()


def files():
    data = study.check()
    simulated = audit.check()
    plugin = "offerwatch-firstlist/offerwatch-firstlist.php"
    demo = client.demo()
    need([e["check_cart"] for e in demo] == [[], [], [10], []])
    summary = {
        "scope": "Local display only. No external orders or messages.",
        "observed": data,
        "demo": demo,
        "modeled145Days": {
            "scope": "Pooled 300s schedule including new watches. Not real network usage.",
            "normal": simulated["none"]["methods"],
            "everyTenthListEventDropped": simulated["list"]["methods"],
            "everyTenthBothDropped": simulated["both"]["methods"],
        },
    }
    return {
        "README.ko.md": source("pilot/renew-firstlist.ko.md").replace(
            b"../docs/renew-firstlist.ko.html", b"renew-firstlist.ko.html"
        ),
        "renew-firstlist.ko.html": source("docs/renew-firstlist.ko.html"),
        "watch.json": source("examples/firstlist.json"),
        "Changes.py": source("tools/offerwatch_renew_firstlist.py"),
        "Follow.py": source("tools/offerwatch_renew_firstlist_follow.py"),
        "offerwatch-firstlist.zip": _zip({plugin: source("woocommerce/" + plugin)}),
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
