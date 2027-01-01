"""Offline UI, portable agent, paired fixtures and an explicitly attributed excerpt."""

import sys

from . import catch_renew_dailywatch_bundle as pair
from . import catch_renew_dailywatch_replay as common
from .catch_renew_dailywatch_prices import encode, load, need
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-DailyWatch.zip"


def app():
    parts = ("dailywatch", "dailywatch_bundle")
    return _zip(
        {
            "__main__.py": b"from tools.offerwatch_renew_dailywatch_bundle import run\nrun()\n",
            "tools/__init__.py": b"",
            **{
                f"tools/offerwatch_renew_{p}.py": source(
                    f"tools/offerwatch_renew_{p}.py"
                )
                for p in parts
            },
        }
    )


def bundle():
    _, reference, _, days = load()["cohorts"][-1]["pairs"][24]
    need(reference * 95 // 100 == 4075)
    hk = pair.csv(2026, days[2:9], 2)
    need(hk.count(b"\n") == 15)
    hk4 = b"".join(line.rsplit(b",", 1)[0] + b"\n" for line in hk.splitlines())
    need(common.tool.compare(common.tool.parse(hk4), 4075, 0, 1)["opportunities"] == 0)
    need(pair.tool.compare(pair.tool.parse(hk), 4075, 0, 1)["opportunities"] == 1)
    store = "Linen"
    skus = ["Queen", "Single"]
    values = [
        100000,
        106000,
        100000,
        98000,
        105000,
        96000,
        104000,
        100000,
        97000,
        99000,
        105000,
        102000,
        98000,
        105000,
        98000,
        100000,
    ]
    sample = common.csv(2026, [(96000, x) for x in values], store, skus).replace(
        b"2026-10-", b"2026-03-"
    )
    bundles = [192000, 184000, 184000, 186000, 192000, 183000, 184000]
    promo = pair.csv(
        2026, [(96000, 106000, t, 0) for t in bundles], 0, store, skus
    ).replace(b"2026-10-", b"2026-03-")
    watchers = {
        "shop": store,
        "skus": skus,
        "watches": [
            {"id": "local", "cap": 292000, "fee": 0, "repeat": True},
            {"id": "withFee", "cap": 292000, "fee": 3000, "repeat": True},
        ],
    }
    events = pair.tool.feed(pair.tool.parse(promo))
    guide = source("pilot/renew-dailywatch.ko.md").replace(
        b"../docs/renew-dailywatch.ko.html", "실습.html".encode()
    )
    return _zip(
        {
            "DailyWatch.pyz": app(),
            "실습.html": source("docs/renew-dailywatch.ko.html"),
            "사용법.ko.md": guide,
            "sample.csv": sample,
            "bundle.csv": promo,
            "profiles.json": encode(watchers),
            "daily.jsonl": b"".join(encode(row) + b"\n" for row in events),
            "hongkong-unit.csv": hk4,
            "hongkong-bundle.csv": hk,
            "SOURCE.txt": (
                common.SOURCE
                + "\n"
                + common.SITE
                + "\n2026-10-03 to 2026-10-09. HK cents. Codes replaced. Two-unit totals derived from public offers. Selected example.\n"
            ).encode(),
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
