"""Offline shipping workbook and the complete basket companion."""

import sys
from hashlib import sha256

from tools import offerwatch_renew_firstcover as app
from tools import offerwatch_renew_firstcover_budget as budget

from . import catch_renew_firstbasket_kit as previous
from . import catch_renew_firstcover as study
from . import catch_renew_firstcover_gap as gap
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

OUT = ROOT / "artifacts/OfferWatch-FirstCover.zip"
need, encode = app.need, previous.encode


def files():
    entries = previous.files()
    entries["BASKET.ko.md"] = entries.pop("README.ko.md")
    entries["basket-demo.json"] = entries.pop("demo.json")
    entries["basket-observed.json"] = entries.pop("observed.json")
    for tag in ("", "_gap", "_budget"):
        path = "tools/offerwatch_renew_firstcover" + tag + ".py"
        entries[path] = source(path)
    board = app.cli.demo()
    groups = source("examples/renew-firstcover/groups.csv")
    return entries | {
        "__main__.py": b"import sys\nfrom tools.offerwatch_renew_firstcover_budget import main\nif len(sys.argv)==1: sys.argv.append('compare')\nraise SystemExit(main())\n",
        "README.ko.md": source("pilot/renew-firstcover.ko.md")
        .replace(b"../docs/", b"")
        .replace(b"(renew-firstbasket.ko.md)", b"(BASKET.ko.md)"),
        "renew-firstcover.ko.html": source("docs/renew-firstcover.ko.html"),
        "demo.json": encode(app.support(60000, 50000, 110001, 5000, 1000, "none")),
        "coupon.json": encode(budget.gap.compare(110001, 110001, 3000, False)),
        "groups.csv": groups,
        "reserve.json": encode(budget.audit(groups)),
        "terms.html": app.declaration(board, True),
        "terms.json": app.declaration(board),
        "observed.json": encode(study.check()),
        "coupon-observed.json": encode(gap.check()),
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
