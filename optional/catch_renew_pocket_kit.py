"""Build the personal agent pilot from an explicit file list."""

import argparse
import base64
import json

from . import catch_renew_pocket as lab
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import source

APP = lab.ROOT / "artifacts/OfferWatch-Pocket.pyz"
UI = lab.ROOT / "docs/renew-pocket.ko.html"
EX = "examples/renew-pocket/"
MODULES = (
    "landed",
    "postage",
    "pocket",
    "pocket_demo",
    "pocket_woo",
    "pocket_mcp",
    "pocket_app",
)


def package():
    return _zip(
        {
            "__main__.py": b"from tools.offerwatch_renew_pocket_app import main\nraise SystemExit(main())\n",
            "tools/__init__.py": b"",
            **{
                name: source(name)
                for name in (
                    "tools/offerwatch_renew_" + module + ".py" for module in MODULES
                )
            },
        }
    )


def screen():
    from . import catch_renew_pocket_clock as measured

    ticks = measured.verified()
    sample = json.loads(measured.OUT.read_bytes())

    cases = lab.verified()
    app = package()
    db = {"cases": cases, "totals": lab.totals(cases), "sha": lab.sha(app)}
    db["ticks"] = ticks
    db["sample"] = sample["pixels"]
    db["version"] = sample["main"]["version"]
    text = source(EX + "template.html").decode()
    for token, content in (
        ("POCKET_DATA", json.dumps(db, separators=(",", ":"))),
        ("POCKET_FILE", base64.b64encode(app).decode()),
        ("POCKET_UI;", source(EX + "ui.js").decode()),
    ):
        lab.need(text.count(token) == 1 and "</script" not in content.lower())
        text = text.replace(token, content)
    return text.encode()


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--write", action="store_true")
    if cli.parse_args().write:
        APP.parent.mkdir(exist_ok=True)
        APP.write_bytes(package())
        UI.write_bytes(screen())
    lab.need(UI.read_bytes() == screen())
    print(APP.name, len(package()), lab.sha(package()))
