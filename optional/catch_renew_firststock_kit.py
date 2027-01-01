"""Local seller price files, a public MCP resource and an agent-side replay."""

import json
import sys
from hashlib import sha256

from tools import offerwatch_renew_firststock_demo as demo

from . import catch_renew_firststock as study
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

OUT = ROOT / "artifacts/OfferWatch-FirstStock.zip"
trial = demo.trial
need = trial.need


def encode(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode()


def files():
    raw = trial.example()
    h = trial.read(raw)
    page = trial.page(h, "trial")
    need(demo.run() == "both")
    names = [
        "firstagain",
        "firstagain_cart",
        "firstwindow",
        "firstwindow_signal",
        "firstecho_public",
        "firstfleet",
        "firstfleet_public",
        "firstfleet_cart",
        *(
            "firststock" + suffix
            for suffix in ("", "_changes", "_trial", "_http", "_public", "_mcp")
        ),
    ]
    sources = ["tools/offerwatch_renew_" + k + ".py" for k in names] + [
        "tools/offerwatch_catch_origin_mcp.py",
        "tools/offerwatch_catch_bridge.py",
    ]
    return {
        "__main__.py": b"from tools.offerwatch_renew_firststock_trial import main\nraise SystemExit(main())\n",
        "tools/__init__.py": b"",
        **{p: source(p) for p in sources},
        "README.ko.md": source("pilot/renew-firststock.ko.md").replace(
            b"../docs/", b""
        ),
        "renew-firststock.ko.html": source("docs/renew-firststock.ko.html"),
        "shop.csv": raw,
        "changes_demo.py": source("tools/offerwatch_renew_firststock_demo.py"),
        "board.json": trial.public.text(page, "proof").encode(),
        "history.html": trial.public.text(page, "html").encode(),
        "history.json": trial.public.text(page, "json").encode(),
        "demo.json": encode(trial.compare(h, 100000, "either")),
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
