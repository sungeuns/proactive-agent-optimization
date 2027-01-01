"""A local WooCommerce reader with independent seller and personal state."""

import json
import sys
from hashlib import sha256

from tools import offerwatch_renew_firstdesk_cli as cli

from . import catch_renew_firstdesk as study
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

OUT = ROOT / "artifacts/OfferWatch-FirstDesk.zip"
need = cli.need


def encode(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode()


def files():
    snapshots = cli.demo()
    at = list(range(1900000000, 1900000040, 10))
    demo = cli.desk.compare(snapshots, 5000, 1900000120, at, 100000, "either")
    state = None
    for rows, t in zip(snapshots, at, strict=True):
        state = cli.desk.project(state, "trial", rows, 5000, t, 1900000120, t * 1000)
    names = [
        "firstagain",
        "firstagain_cart",
        "firstwindow",
        "firstwindow_signal",
        "firstecho_public",
        "firstfleet_public",
        "firststock_public",
        "firststock_mcp",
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
        "__main__.py": b"from tools.offerwatch_renew_firstdesk_cli import main\nraise SystemExit(main())\n",
        "tools/__init__.py": b"",
        **{p: source(p) for p in sources},
        "README.ko.md": source("pilot/renew-firstdesk.ko.md").replace(b"../docs/", b""),
        "renew-firstdesk.ko.html": source("docs/renew-firstdesk.ko.html"),
        cli.DEMO: source(cli.DEMO),
        "board.json": cli.public.text(state["page"], "proof").encode(),
        "demo.json": encode(demo),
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
