"""A self-contained, offline exercise using the actual local trial prices and a toy log."""

import sys

from tools import offerwatch_renew_feedbridge_replay as calc

from . import catch_renew_feedbridge as b
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-FeedBridge.zip"


def app():
    files = {
        f"tools/offerwatch_renew_{s}.py": source(f"tools/offerwatch_renew_{s}.py")
        for s in (
            "dailywatch",
            "offercheck",
            "offercheck_quote",
            "quotepulse",
            "feedbridge",
            "feedbridge_replay",
        )
    }
    return _zip(
        {
            "__main__.py": b"from tools.offerwatch_renew_feedbridge_replay import run\nrun()\n",
            "tools/__init__.py": b"",
            **files,
        }
    )


def example():
    data = b.frozen()
    b.score(data)
    packets = []
    traces = [b.qp.encode({"sku": "A", "cap": 280000})]
    for r in data["records"]:
        tick = r["tick"]
        packet = {"now": r["now"], "updates": [] if tick in b.HIDDEN else r["rows"]}
        packets.append(b.qp.encode(packet))
        quote = b.codec.extract(r["quote"].encode(), "html" if tick % 2 else "json")
        traces.append(
            b.qp.encode(
                {
                    **packet,
                    "changed": bool(tick >= 0 and r["rows"]),
                    "amount": quote["quote"]["basket_minor"],
                }
            )
        )
    joined = b"\n".join(traces) + b"\n"
    result = calc.evaluate(joined)
    need(
        [(result[k]["checks"], len(result[k]["entries"])) for k in calc.NAMES[:3]]
        == [(24, 9), (24, 11), (27, 12)]
    )
    return {
        "schedule.jsonl": b"\n".join(packets) + b"\n",
        "trace.jsonl": joined,
        "expected.json": b.qp.encode(result) + b"\n",
    }


def bundle():
    return _zip(
        {
            **example(),
            "FeedBridge.pyz": app(),
            "실습.html": source("docs/renew-feedbridge.ko.html"),
            "사용법.ko.md": source("pilot/renew-feedbridge.ko.md").replace(
                b"../docs/renew-feedbridge.ko.html", "실습.html".encode()
            ),
        }
    )


if __name__ == "__main__":
    blob = bundle()
    if sys.argv[1:] == ["--write"]:
        with KIT.open("xb") as f:
            f.write(blob)
    else:
        need(not sys.argv[1:])
    for file in (KIT, ROOT / KIT.name):
        if file.exists():
            need(file.read_bytes() == blob)
    print(KIT.name, len(blob), sha(blob))
