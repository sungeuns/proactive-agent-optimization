"""Portable synthetic CSV, local merchant projection and offline agent replay."""

import json
import sys

from tools import offerwatch_renew_rulerelay_demo as demo

from . import catch_renew_rulerelay_repair as repair
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source
from .catch_renew_rulerelay import dropped, fb, qp

KIT = ROOT / "artifacts/OfferWatch-RuleRelay.zip"


def app():
    return _zip(
        {
            "__main__.py": b"from tools.offerwatch_renew_rulerelay_demo import run\nrun()\n",
            "tools/__init__.py": b"",
            **{
                f"tools/offerwatch_renew_{name}.py": source(
                    f"tools/offerwatch_renew_{name}.py"
                )
                for name in (
                    "dailywatch",
                    "offercheck",
                    "offercheck_quote",
                    "quotepulse",
                    "rulerelay",
                    "rulerelay_local",
                    "rulerelay_demo",
                )
            },
        }
    )


def sample():
    data = repair.frozen()
    lines = []
    path = []
    for row in data["records"]:
        packet = row["packet"]
        received = bool(packet and not dropped(row["t"]))
        lines.append(
            qp.encode(
                {
                    "now": row["now"],
                    "published": packet,
                    "received": received,
                    "t": row["t"],
                    "amount": fb.public(row["page"].encode()),
                }
            )
        )
        path.append(
            qp.encode({"now": row["now"], "packet": packet if received else None})
        )
    raw = b"\n".join(lines) + b"\n"
    expected = demo.compare(raw)
    for k, row in expected.items():
        need(row["reads"] == sum(k in e["chosen"] for e in data["records"][1:]))
        need(row["file_reads"] == data["cost"][k][2])
        need(row["entries"] == [e["t"] for e in data["records"] if k in e["show"]])
    first = data["records"][0]
    example = first["native"]["csv"].encode()
    packet = first["packet"]
    return {
        "store.csv": example,
        "first.json": qp.encode(packet) + b"\n",
        "trial.jsonl": raw,
        "events.jsonl": b"\n".join(path) + b"\n",
        "expected.json": qp.encode(expected) + b"\n",
    }


def bundle():
    files = sample()
    guide = source("pilot/renew-rulerelay.ko.md").replace(
        b"../docs/renew-rulerelay.ko.html", b"RuleRelay.html"
    )
    need(str(json.loads(files["first.json"])["issued"]).encode() in guide)
    return _zip(
        {
            **files,
            "RuleRelay.pyz": app(),
            "RuleRelay.html": source("docs/renew-rulerelay.ko.html"),
            "사용법.ko.md": guide,
            "Export.cjs": source("tools/offerwatch_renew_rulerelay_export.cjs"),
            "offerwatch_renew_rulefeed.js": source(
                "tools/offerwatch_renew_rulefeed.js"
            ),
            "offerwatch_renew_rulerelay.cjs": source(
                "tools/offerwatch_renew_rulerelay.cjs"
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
    for path in (KIT, ROOT / KIT.name):
        if path.exists():
            need(path.read_bytes() == blob)
    print(KIT.name, len(blob), sha(blob))
