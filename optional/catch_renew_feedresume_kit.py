"""Build an offline kit from the measured, private-profile fixture."""

import hashlib
import sys

from tools import offerwatch_renew_feedresume_demo as demo

from . import catch_renew_feedresume as lab
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import ROOT, source
from .catch_renew_nowfeed import CAP, CHANNEL, need, qp

KIT = ROOT / "artifacts/OfferWatch-FeedResume.zip"


def app():
    return _zip(
        {
            "__main__.py": b"from tools.offerwatch_renew_feedresume_demo import main\nraise SystemExit(main())\n",
            "tools/__init__.py": b"",
            **{
                f"tools/offerwatch_renew_{k}.py": source(
                    f"tools/offerwatch_renew_{k}.py"
                )
                for k in (
                    "dailywatch",
                    "offercheck",
                    "offercheck_quote",
                    "quotepulse",
                    "nowfeed",
                    "nowfeed_drop",
                    "nowfeed_cli",
                    "feedresume",
                    "feedresume_demo",
                )
            },
        }
    )


def example():
    sample = lab.frozen()
    rows = []
    ledger = []
    for r in sample["trials"]:
        if r["cut"] == "saved":
            rows.append(
                {
                    "route": r["route"],
                    "start": {**r["setup"]["event"], "channel": CHANNEL, "cap": CAP},
                    "offer": r["lost"]["probe"]["event"],
                    "back": r["back"]["probe"]["event"],
                }
            )
        for item in [r["base"], r["first"], *r["middle"]]:
            ledger.append(
                {"at": item["q"]["at"], "amount": item["q"]["quote"]["basket_minor"]}
            )
    last = sample["finish"]["q"]
    ledger.append({"at": last["at"], "amount": last["quote"]["basket_minor"]})
    raw = qp.encode(rows) + b"\n"
    expected = demo.replay(raw)
    need(
        {r["route"]: r["action"] for r in expected}
        == {
            "same": "recover",
            "lower": "recover",
            "inside": "recover",
            "end": "closed",
            "return": "new",
            "other": "new",
        }
    )
    return {
        "demo.json": raw,
        "expected.json": qp.encode(expected) + b"\n",
        "store.jsonl": demo.merchant.jsonl(ledger),
    }


def bundle():
    return _zip(
        {
            "FeedResume.pyz": app(),
            "FeedResume.html": source("docs/renew-feedresume.ko.html"),
            "README.ko.md": source("pilot/renew-feedresume.ko.md").replace(
                b"../docs/renew-feedresume.ko.html", b"FeedResume.html"
            ),
            **example(),
        }
    )


def main():
    need(sys.argv[1:] in ([], ["--write"]))
    payload = bundle()
    if sys.argv[1:]:
        KIT.parent.mkdir(exist_ok=True, parents=True)
        with KIT.open("xb") as f:
            f.write(payload)
    for p in (KIT, ROOT / KIT.name):
        if p.exists():
            need(p.read_bytes() == payload)
    print(KIT.name, len(payload), hashlib.sha256(payload).hexdigest())


if __name__ == "__main__":
    main()
