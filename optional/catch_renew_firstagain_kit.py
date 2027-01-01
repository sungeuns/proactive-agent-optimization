"""Build a local cart and agent reconnection exercise from an explicit allowlist."""

import json
import sys
from hashlib import sha256

from tools import offerwatch_renew_firstagain as agent
from tools import offerwatch_renew_firstagain_replay as replay
from tools import offerwatch_renew_firstagain_totals as totals

from . import catch_renew_firstagain as study
from . import catch_renew_firstagain_compact as compact
from . import catch_renew_firstagain_native as native
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

OUT = ROOT / "artifacts/OfferWatch-FirstAgain.zip"
need = study.need


def encode(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode()


def files():
    watch, first, last = agent.sample()
    prev = first["extensions"][agent.EXT]["rows"][0]
    snippet = last["extensions"][agent.EXT]
    short = last | {"extensions": {totals.EXT: totals.demo()["summary"]}}
    sample = {"watch": watch, "previous": prev, "cart": short}
    need(totals.review(**sample, now=short["checked_ms"]) == totals.demo()["outcome"])
    need(
        [r["action"] for r in replay.demo()["actions"]]
        == ["registered", "candidate", "recorded", "seen", "cancelled", "inactive"]
    )
    summary = {
        "scope": "Separate isolated WooCommerce tests. No human recipients.",
        "browser": study.check()["total"],
        "adapter": native.check(),
        "totals": compact.check()["total"],
    }
    return {
        "README.ko.md": source("pilot/renew-firstagain.ko.md").replace(
            b"../docs/", b""
        ),
        "renew-firstagain.ko.html": source("docs/renew-firstagain.ko.html"),
        "Again.py": source("tools/offerwatch_renew_firstagain.py"),
        "Cart.py": source("tools/offerwatch_renew_firstagain_cart.py"),
        "Totals.py": source("tools/offerwatch_renew_firstagain_totals.py"),
        "Replay.py": source("tools/offerwatch_renew_firstagain_replay.py"),
        "Seller.php": source(
            "woocommerce/offerwatch-firstagain/offerwatch-firstagain.php"
        ),
        "SellerTotals.php": compact.lab.variant().encode(),
        "Once.php": source("optional/catch_renew_firstagain_seller_once.php"),
        "enrollment.json": encode({"watch": watch, "cart": first}),
        "snippet.json": encode(snippet),
        "totals-example.json": encode(sample),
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
