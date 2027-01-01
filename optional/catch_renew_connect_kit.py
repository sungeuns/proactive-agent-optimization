"""Small allow-listed offline Python zipapp, also carried by the static onboarding page."""

import base64
import sys
from hashlib import sha256

from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

OUT = ROOT / "artifacts/OfferWatch-Connect.zip"
PAGE = "docs/renew-connect.ko.html"


def files():
    names = [
        "offerwatch_renew_connect" + s
        for s in ("", "_agent", "_claim", "_cli", "_woo", "_pair")
    ]
    names += [
        "lantern_latch_pulse_csv",
        "offerwatch_catch_origin_mcp",
        "offerwatch_catch_bridge",
    ]
    paths = ["tools/" + s + ".py" for s in names]
    return {
        "__main__.py": b"from tools.offerwatch_renew_connect_cli import main\nraise SystemExit(main())\n",
        "README.ko.md": source("pilot/renew-connect.ko.md"),
        "tools/__init__.py": b"",
        **{p: source(p) for p in paths},
        **{
            "examples/" + s: source("examples/renew-connect/" + s)
            for s in (
                "native-seoul.csv",
                "native-seoul.json",
                "products.tsv",
                "watch.json",
            )
        },
    }


def bundle():
    return _zip(files())


def check():
    data = bundle()
    for path in (OUT, ROOT / OUT.name):
        if path.exists() and path.read_bytes() != data:
            raise ValueError(path.name)
    ui = source(PAGE)
    if (
        ui.count(base64.b64encode(data)) != 1
        or ui.count(sha256(data).hexdigest().encode()) != 1
    ):
        raise ValueError("stale download")
    return data


def main():
    if sys.argv[1:] not in ([], ["--write"]):
        raise SystemExit("unexpected arguments")
    data = check()
    if sys.argv[1:]:
        OUT.parent.mkdir(exist_ok=True, parents=True)
        with OUT.open("xb") as f:
            f.write(data)
    print(OUT.name, len(data), sha256(data).hexdigest())


if __name__ == "__main__":
    main()
