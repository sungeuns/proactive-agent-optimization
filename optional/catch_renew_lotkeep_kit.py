"""An offline pilot distributable whose seller and reader can restart independently."""

import sys

from tools import offerwatch_renew_lotkeep as keep

from . import catch_renew_lotsync_kit as prior
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-LotKeep.zip"
MAIN = (
    b"from tools.offerwatch_renew_lotkeep_mcp import main\nraise SystemExit(main())\n"
)
SCOPE = keep.identity("shop", ["OW-Q", "OW-S"], "local1")
CONFIG = {
    "shop": "shop",
    "skus": ["OW-Q", "OW-S"],
    "watches": [
        {"id": "one", "a": 2, "b": 1, "fee": 4000, "cap": 292000, "repeat": True}
    ],
}


def app():
    files = {"tools/__init__.py": b"", "__main__.py": MAIN}
    for part in (
        *prior.PARTS,
        "renew_lotsync_group",
        "renew_lotkeep",
        "renew_lotkeep_mcp",
    ):
        key = f"tools/offerwatch_{part}.py"
        files[key] = source(key)
    return _zip(files)


def sample():
    from . import catch_renew_lotkeep as research

    doc = research.load("first")
    stores = [r["store"] for r in doc["rows"] if r["step"][:2] == ["rule", 0]]
    need(len(stores) == 4)
    return {
        "profile": CONFIG,
        "rows": [
            {
                "observed": (r["after"] - stores[0]["after"]) // 1000,
                "local": r["seller"],
            }
            for r in stores
        ],
    }


def history(rows):
    state = keep.create(SCOPE)
    return b"".join(keep.encode(keep.publish(state, row)) + b"\n" for row in rows)


def bundle():
    data = sample()
    return _zip(
        {
            "LotKeep.pyz": app(),
            "start.py": source("tools/offerwatch_renew_lotkeep_demo.py"),
            "cost.py": source("tools/offerwatch_renew_lotkeep_cost.py"),
            "sample.json": keep.encode(data),
            "history.jsonl": history(data["rows"]),
            "profiles.json": keep.encode(CONFIG),
            "open.json": keep.encode(data["rows"][0]["local"]),
            "even.json": keep.encode(data["rows"][1]["local"]),
            "실습.html": source("docs/renew-lotkeep.ko.html"),
            "사용법.ko.md": source("pilot/renew-lotkeep.ko.md").replace(
                b"../docs/renew-lotkeep.ko.html", "실습.html".encode()
            ),
        }
    )


if __name__ == "__main__":
    raw = bundle()
    if sys.argv[1:] == ["--write"]:
        with KIT.open("xb") as f:
            f.write(raw)
    for p in (KIT, ROOT / KIT.name):
        if p.exists():
            need(p.read_bytes() == raw)
    print(KIT.name, len(raw), sha(raw))
