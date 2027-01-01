"""Single-file companion for the seller and the device."""

import json
import sys
from hashlib import sha256

from tools import offerwatch_renew_firstrelay_cli as cli

from . import catch_renew_firstrelay as study
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

OUT = ROOT / "artifacts/OfferWatch-FirstRelay.zip"
need = cli.need


def encode(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode()


def files():
    doc = cli.demo()
    raw = cli.relay.encode(doc)
    need(raw == source("examples/renew-firstrelay/board.json"))
    names = [
        "firstagain",
        "firstagain_cart",
        "firstwindow",
        "firstwindow_signal",
        "firstecho_public",
        "firstfleet_public",
        "firststock_public",
        *(
            "firstrelay" + tag
            for tag in ("", "_market", "_watch", "_cli", "_html", "_pack", "_link")
        ),
        "firstdesk",
        "firstdesk_cart",
        "firstdesk_cli",
        "firstdesk_source",
    ]
    sources = ["tools/offerwatch_renew_" + k + ".py" for k in names] + [
        "tools/offerwatch_catch_origin_mcp.py",
        "tools/offerwatch_catch_bridge.py",
    ]
    return {
        "__main__.py": b"from tools.offerwatch_renew_firstrelay_link import main\nraise SystemExit(main())\n",
        "tools/__init__.py": b"",
        **{p: source(p) for p in sources},
        "README.ko.md": source("pilot/renew-firstrelay.ko.md").replace(
            b"../docs/", b""
        ),
        "renew-firstrelay.ko.html": source("docs/renew-firstrelay.ko.html"),
        cli.desk.DEMO: source(cli.desk.DEMO),
        "board.json": raw,
        "history.html": cli.tables.render(doc).encode(),
        "demo.json": encode(cli.relay.decisions(doc, 1, 100000, "either", 1900000030)),
        "observed.json": encode(study.check()),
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
