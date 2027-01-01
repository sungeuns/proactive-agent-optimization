"""Build an offline storefront and agent trial. No tokens or personal data."""

import argparse
import base64
import json

from . import catch_renew_clerk as shop
from . import catch_renew_paired as pairs
from . import catch_renew_show as lab
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import source
from .catch_renew_pocket_kit import MODULES

APP = lab.ROOT / "artifacts/OfferWatch-Show.pyz"
KIT = APP.with_name("OfferWatch-Showcase.zip")
UI = lab.ROOT / "docs/renew-show.ko.html"
EX = "examples/renew-show/"
BROWSER = "tools/offerwatch_renew_show_browser.js"


def package():
    return _zip(
        {
            "__main__.py": b"from tools.offerwatch_renew_show_app import main\nraise SystemExit(main())\n",
            "tools/__init__.py": b"",
            **{
                s: source(s)
                for s in (
                    "tools/offerwatch_renew_" + m + ".py"
                    for m in (*MODULES, "show", "show_app")
                )
            },
        }
    )


def prices():
    return {k: shop.prefix(v, 4) for k, v in shop.read()["raw"]["csv"].items()}


def screen():
    cases = lab.verified()
    app = package()
    db = {
        "cases": cases,
        "totals": lab.totals(cases),
        "sha": lab.sha(app),
        "csv": prices(),
        "pairs": pairs.verified(),
    }
    text = source(EX + "template.html").decode()
    for token, content in (
        ("SHOW_DATA", json.dumps(db, separators=(",", ":"))),
        ("SHOW_FILE", base64.b64encode(app).decode()),
        ("SHOW_PROFILE;", source(EX + "profile.js").decode()),
        ("SHOW_OBSERVER;", source(BROWSER).decode()),
        ("SHOW_UI;", source(EX + "ui.js").decode()),
    ):
        lab.need(text.count(token) == 1 and "</script" not in content.lower())
        text = text.replace(token, content)
    return text.encode()


def bundle():
    names = [
        BROWSER,
        "tools/offerwatch_renew_clerk.py",
        "tools/offerwatch_renew_clerk.php",
        "pilot/renew-clerk.ko.md",
        "pilot/renew-show.ko.md",
    ]
    return _zip(
        {
            APP.name: package(),
            UI.name: screen(),
            **{k: source(k) for k in names},
            **{k + ".csv": v.encode() for k, v in prices().items()},
        }
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--write", action="store_true")
    if cli.parse_args().write:
        APP.parent.mkdir(exist_ok=True)
        APP.write_bytes(package())
        UI.write_bytes(screen())
        KIT.write_bytes(bundle())
    lab.need(UI.read_bytes() == screen())
    for data in (package(), bundle()):
        print(len(data), lab.sha(data))
