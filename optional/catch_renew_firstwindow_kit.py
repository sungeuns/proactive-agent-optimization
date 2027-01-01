"""Build the self-contained, standard-library-only FirstWindow exercise."""

import json
import sys
from hashlib import sha256

from tools import offerwatch_renew_firstwindow_csv as csv
from tools import offerwatch_renew_firstwindow_replay as replay

from . import catch_renew_firstwindow as study
from . import catch_renew_firstwindow_drop as drop
from . import catch_renew_firstwindow_signal as signal
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

OUT = ROOT / "artifacts/OfferWatch-FirstWindow.zip"
need = study.need


def encode(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode()


def files():
    data = study.app.sample()
    csv_bytes = csv.export(data)
    need(csv.read(csv_bytes) == data)
    expected = replay.demo()
    need("recorded" in expected["hidden"] and "candidate" not in expected["twin"])
    counts = {
        "scope": "Offline lab only. No human recipients, remote accounts or orders.",
        "cart": study.check()["total"],
        "selective": signal.check()["total"],
        "drop": drop.check()["total"],
    }
    names = [
        "catch_origin_mcp",
        "catch_bridge",
        "renew_firstagain",
        "renew_firstagain_cart",
        *(
            "renew_firstwindow" + s
            for s in ("", "_signal", "_mcp", "_csv", "_drop", "_replay")
        ),
    ]
    tools = {
        f"tools/offerwatch_{s}.py": source(f"tools/offerwatch_{s}.py") for s in names
    }
    return {
        "__main__.py": b"from tools.offerwatch_renew_firstwindow_replay import main\nraise SystemExit(main())\n",
        "tools/__init__.py": b"",
        **tools,
        "README.ko.md": source("pilot/renew-firstwindow.ko.md").replace(
            b"../docs/", b""
        ),
        "renew-firstwindow.ko.html": source("docs/renew-firstwindow.ko.html"),
        "store.json": encode(data),
        "prices.csv": csv_bytes,
        "public.json": encode(signal.signal.publish(data)),
        "Seller.php": source(
            "woocommerce/offerwatch-firstwindow/offerwatch-firstwindow.php"
        ),
        "Public.php": source("woocommerce/offerwatch-firstwindow/public.php"),
        "observed.json": encode(counts),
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
