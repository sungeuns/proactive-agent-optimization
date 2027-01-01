"""Portable merchant data, agent, read-only MCP resource and local display receipt."""

import sys
from hashlib import sha256

from . import catch_renew_firstreturn as study
from . import catch_renew_firstreturn_host as host
from . import catch_renew_firstreturn_inbox as inbox
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-FirstReturn.zip"
SCRIPTS = {
    "Return.py": "",
    "Prices.py": "_array",
    "Inbox.py": "_inbox",
    "ReturnMCP.py": "_mcp",
    "Try.py": "_try",
}


def files():
    study.frozen()
    host.frozen()
    inbox.frozen()
    return {
        k: source(f"tools/offerwatch_renew_firstreturn{v}.py")
        for k, v in SCRIPTS.items()
    } | {
        "README.ko.md": source("pilot/renew-firstreturn.ko.md").replace(
            b"../docs/renew-firstreturn.ko.html", b"renew-firstreturn.ko.html"
        ),
        "firstreturn.json": source("examples/firstreturn.json"),
        "renew-firstreturn.ko.html": source("docs/renew-firstreturn.ko.html"),
        "observed.json": source("results/catch-renew-firstreturn.json"),
    }


def bundle():
    return _zip(files())


def main():
    if sys.argv[1:] not in ([], ["--write"]):
        raise SystemExit("unexpected arguments")
    data = bundle()
    if sys.argv[1:]:
        KIT.parent.mkdir(exist_ok=True, parents=True)
        with KIT.open("xb") as out:
            out.write(data)
    for path in (KIT, ROOT / KIT.name):
        if path.exists() and path.read_bytes() != data:
            raise ValueError("kit drift")
    print(KIT.name, len(data), sha256(data).hexdigest())


if __name__ == "__main__":
    main()
