"""Build the standalone correction lab while retaining the previous merchant commands."""

import sys
from hashlib import sha256

from . import catch_renew_firstgrant_kit as previous
from . import catch_renew_firstrecall as study
from . import catch_renew_firstrecall_examples as player
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

OUT = ROOT / "artifacts/OfferWatch-FirstRecall.zip"


def files():
    old = previous.files()
    old["GRANT.ko.md"] = old.pop("README.ko.md").replace(
        b"OfferWatch-FirstGrant.zip", OUT.name.encode()
    )
    old["grant-demo.json"] = old.pop("demo.json")
    old["grant-observed.json"] = old.pop("observed.json")
    player.check()
    for ext in ("_demo.py", ".py"):
        path = "tools/offerwatch_renew_firstrecall" + ext
        old[path] = source(path)
    return old | {
        "__main__.py": b"from tools.offerwatch_renew_firstrecall_demo import main\nraise SystemExit(main())\n",
        "README.ko.md": source("pilot/renew-firstrecall.ko.md")
        .replace(b"../docs/", b"")
        .replace(b"(renew-firstgrant.ko.md)", b"(GRANT.ko.md)"),
        "offerwatch-recall.js": (player.assets()["client"] + "\n").encode(),
        "service-worker-recall.js": source(
            "optional/catch_renew_firstrecall_notify.js"
        ),
        "renew-firstrecall.ko.html": source("docs/renew-firstrecall.ko.html"),
        "observed.json": previous.encode(study.check()),
        "priority.json": previous.encode(player.quick.check()),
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
            previous.need(path.read_bytes() == data)
    print(OUT.name, len(data), sha256(data).hexdigest())


if __name__ == "__main__":
    main()
