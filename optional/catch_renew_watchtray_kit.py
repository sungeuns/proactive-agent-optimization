"""Ship only source, two local pages, synthetic shop inputs and a one-basket tool."""

import hashlib
import sys

from . import catch_renew_watchtray as lab
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source
from .catch_renew_nowfeed import need, qp

KIT = ROOT / "artifacts/OfferWatch-WatchTray.zip"

ENTRY = b"""import sys
from tools import offerwatch_renew_nowfeed_cli as merchant
from tools import offerwatch_renew_watchtray as tray
from tools import offerwatch_renew_watchtray_desk as desk
from tools import offerwatch_renew_watchtray_signal as signals

if sys.argv[1:2]==['trigger']:
    raise SystemExit(signals.main())

if sys.argv[1:2]==['build']:
    raise SystemExit(merchant.main())
if sys.argv[1:2] in (['show'],['try']):
    raise SystemExit(desk.main())
raise SystemExit(tray.main())
"""


def app():
    return _zip(
        {
            "__main__.py": ENTRY,
            "tools/__init__.py": b"",
            "watchtray.html": source("docs/renew-watchtray.ko.html"),
            "desk.js": source("tools/offerwatch_renew_watchtray_desk.js"),
            **{
                f"tools/offerwatch_renew_{name}.py": source(
                    f"tools/offerwatch_renew_{name}.py"
                )
                for name in (
                    "dailywatch",
                    "offercheck",
                    "offercheck_quote",
                    "quotepulse",
                    "nowfeed",
                    "nowfeed_drop",
                    "nowfeed_cli",
                    "feedresume",
                    "watchtray",
                    "watchtray_desk",
                    "watchtray_signal",
                )
            },
        }
    )


def files():
    data = lab.frozen()
    ledger = []
    for r in data["trials"]:
        for event in (r["base"], r["first"], *r["middle"]):
            ledger.append(event["q"])
    ledger.append(data["finish"]["q"])
    sample = data["trials"][0]
    guide = source("pilot/renew-watchtray.ko.md").replace(
        b"../docs/renew-watchtray", b"renew-watchtray"
    )
    return {
        "WatchTray.pyz": app(),
        "README.ko.md": guide,
        "renew-watchtray.ko.html": source("docs/renew-watchtray.ko.html"),
        "renew-watchtray-results.ko.html": source(
            "docs/renew-watchtray-results.ko.html"
        ),
        "store.jsonl": b"".join(
            qp.encode({"at": q["at"], "amount": q["quote"]["basket_minor"]}) + b"\n"
            for q in ledger
        ),
        "example-enroll.json": qp.encode(
            {"channel": lab.CHANNEL, "cap": lab.CAP, **sample["setup"]["event"]}
        )
        + b"\n",
        "example-check.json": qp.encode(sample["lost"]["probe"]["event"]) + b"\n",
    }


def bundle():
    return _zip(files())


def main():
    need(sys.argv[1:] in ([], ["--write"]))
    content = bundle()
    if sys.argv[1:]:
        KIT.parent.mkdir(exist_ok=True, parents=True)
        with KIT.open("xb") as f:
            f.write(content)
    for p in (KIT, ROOT / KIT.name):
        if p.exists():
            need(p.read_bytes() == content)
    print(KIT.name, len(content), hashlib.sha256(content).hexdigest())


if __name__ == "__main__":
    main()
