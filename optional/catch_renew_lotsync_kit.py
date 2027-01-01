"""Portable offline demo and a local MCP server with no package installation."""

import sys

from tools.offerwatch_renew_lotsync_client import encode

from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source
from .catch_renew_lotsync import load

KIT = ROOT / "artifacts/OfferWatch-LotSync.zip"
MAIN = b"""import sys
from tools import offerwatch_renew_lotsync_client as client
from tools import offerwatch_renew_lotsync_mcp as mcp
if sys.argv[1:2] == ["demo"]:
    try:
        if len(sys.argv)!=3:
            raise ValueError()
        for result in client.demo(sys.argv[0],sys.argv[2]):
            print(client.encode(result).decode("ascii"))
    except mcp.ERRORS:
        sys.exit("hold")
else:
    raise SystemExit(mcp.main())
"""
PARTS = (
    "catch_bridge",
    "catch_origin_mcp",
    "renew_twinbell",
    "renew_lotbell",
    "renew_lotsync",
    "renew_lotsync_client",
    "renew_lotsync_mcp",
)


def app():
    files = {"tools/__init__.py": b"", "__main__.py": MAIN}
    for part in PARTS:
        k = f"tools/offerwatch_{part}.py"
        files[k] = source(k)
    return _zip(files)


def sample():
    rows = [
        r["store"] for r in load("first")["rows"] if r["step"][0] == "repair-rule-01"
    ]
    need(len(rows) == 6)
    return b"".join(
        encode(
            {"observed": (r["after"] - rows[0]["after"]) // 1000, "local": r["seller"]}
        )
        + b"\n"
        for r in rows
    )


def profiles():
    return {
        "shop": "shop",
        "skus": ["OW-Q", "OW-S"],
        "watches": [
            {
                "id": f"w{a}{b}_{d}",
                "a": a,
                "b": b,
                "cap": (a + b) * 96000 + 4000 + d,
                "fee": 4000,
                "repeat": True,
            }
            for d in range(32)
            for a in (1, 2)
            for b in (1, 2)
        ],
    }


def bundle():
    return _zip(
        {
            "LotSync.pyz": app(),
            "sample.jsonl": sample(),
            "profiles.json": encode(profiles()),
            "group.py": source("tools/offerwatch_renew_lotsync_group.py"),
            "실습.html": source("docs/renew-lotsync.ko.html"),
            "사용법.ko.md": source("pilot/renew-lotsync.ko.md").replace(
                b"../docs/renew-lotsync.ko.html", "실습.html".encode()
            ),
        }
    )


if __name__ == "__main__":
    raw = bundle()
    if sys.argv[1:] == ["--write"]:
        with KIT.open("xb") as output:
            output.write(raw)
    for p in (KIT, ROOT / KIT.name):
        if p.exists():
            need(p.read_bytes() == raw)
    print(KIT.name, len(raw), sha(raw))
