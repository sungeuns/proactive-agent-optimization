"""Standalone reviewer and local conversion demo. Only synthetic merchant inputs."""

import io
import sys

from tools import offerwatch_renew_dailywatch_bundle as dw
from tools import offerwatch_renew_offercheck as labels
from tools import offerwatch_renew_offercheck_quote as quote

from . import catch_renew_dailywatch_kit as daily
from . import catch_renew_offercheck_woo as woo
from .catch_renew_delivery_kit import _zip
from .catch_renew_dispatch import need, sha
from .catch_renew_inbox_kit import ROOT, source

KIT = ROOT / "artifacts/OfferWatch-OfferCheck.zip"


def app():
    return _zip(
        {
            "__main__.py": b"from tools.offerwatch_renew_offercheck_quote import run\nrun()\n",
            "tools/__init__.py": b"",
            **{
                f"tools/offerwatch_renew_{name}.py": source(
                    f"tools/offerwatch_renew_{name}.py"
                )
                for name in ("dailywatch", "offercheck", "offercheck_quote")
            },
        }
    )


def words():
    for i, offer in enumerate(
        [
            [],
            ["Buy 2 item(s) for $16.50", "$16.5任揀2件", "$16.5任拣2件"],
            ["Buy 2 at $16.50", "買2件$16.5", "买2件$16.8"],
            None,
            [],
            ["Buy 2 to save $3.00", "買2件慳$3", "买2件悭$3"],
        ],
        1,
    ):
        yield {
            "day": f"2026-12-{i:02}",
            "shop": "Demo",
            "skus": ["A", "B"],
            "price_minor": [950, 2390],
            "offers": [offer, []],
        }


def carts(rows):
    for i, row in enumerate(rows, 1):
        cart = row["carts"][0]
        a, b = cart["lines"]
        yield {
            "day": f"2026-12-{i:02}",
            "shop": "Lab",
            "skus": ["A", "B"],
            "price_minor": row["units"],
            "lines": [["A", a[0], a[2]], ["B", b[0], b[2]]],
            "basket_minor": cart["total"],
        }


def examples():
    fixtures = woo.frozen()
    woo.check(fixtures)
    files = {}
    for key, validation, events, cap, want in [
        ("demo", labels.inspect, words(), 4075, 2),
        ("cart", quote.inspect, carts(fixtures["shops"][0]["rows"]), 277001, 7),
    ]:
        raw = b"".join(labels.encode(e) + b"\n" for e in events)
        report = labels.read(io.BytesIO(raw), validate=validation)
        ids = [r["id"] for _, r in report if r["state"] == "review"]
        csv = labels.export(report, ids, validate=validation)
        parsed = dw.parse(csv)
        need(dw.compare(parsed, cap, 0, 1)["opportunities"] == want)
        if key == "cart":
            need(
                [parsed["two"][d] + b for d, _, b in parsed["days"]]
                == [r["carts"][1]["total"] for r in fixtures["shops"][1]["rows"]]
            )
        files[key + ".jsonl"] = raw
        files[key + "-approved.json"] = labels.encode(ids)
        files[key + ".csv"] = csv
    return files


def bundle():
    return _zip(
        {
            **examples(),
            "OfferCheck.pyz": app(),
            "DailyWatch.pyz": daily.app(),
            "renew-dailywatch.ko.html": source("docs/renew-dailywatch.ko.html"),
            "실습.html": source("docs/renew-offercheck.ko.html"),
            "사용법.ko.md": source("pilot/renew-offercheck.ko.md")
            .replace(b"../docs/renew-offercheck.ko.html", "실습.html".encode())
            .replace(b"../docs/renew-dailywatch.ko.html", b"renew-dailywatch.ko.html"),
        }
    )


if __name__ == "__main__":
    blob = bundle()
    if sys.argv[1:] == ["--write"]:
        with KIT.open("xb") as f:
            f.write(blob)
    for p in (KIT, ROOT / KIT.name):
        if p.exists():
            need(p.read_bytes() == blob)
    print(KIT.name, len(blob), sha(blob))
