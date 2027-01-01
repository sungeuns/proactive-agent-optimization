"""Build the offline shipping history and portable checkers."""

import argparse
import io
import json
import zipfile

from tools import offerwatch_renew_postage as postage

from . import catch_renew_landed as lab
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import source

ROOT = lab.ROOT
UI = ROOT / "docs/renew-landed.ko.html"
OUT = ROOT / "artifacts/OfferWatch-DeliveredCost.zip"
EX = "examples/renew-landed/"
FILES = [
    "pilot/renew-landed.ko.md",
    "tools/offerwatch_renew_postage.py",
    "tools/offerwatch_renew_postage.cjs",
    "tools/offerwatch_renew_landed.py",
    EX + "history.csv",
    EX + "watch.json",
    EX + "public.json",
    *[f"docs/renew-{k}.ko.html" for k in ("blindspot", "frontier", "lease")],
]


def contents():
    cases = lab.verified()
    totals = lab.totals(cases)
    csv = source(EX + "history.csv").decode()
    watch = source(EX + "watch.json").decode().strip()
    doc = postage.publish(csv)
    lab.need(doc == postage.read(source(EX + "public.json").decode()))
    lab.need(postage.check(doc, postage.read(watch))["total"] == 99000)
    return {"cases": cases, "totals": totals, "csv": csv, "watch": watch}


def screen():
    text = source(EX + "template.html").decode()
    for key, value in (
        ("LANDED_DATA", json.dumps(contents(), separators=(",", ":"))),
        ("LANDED_READER;", source("tools/offerwatch_renew_postage.cjs").decode()),
        ("LANDED_UI;", source(EX + "ui.js").decode()),
    ):
        lab.need(text.count(key) == 1 and "</script" not in value.lower())
        text = text.replace(key, value)
    return text.encode()


def build():
    intro = """# 배송비까지 합쳐서 다시 할인됐을 때만 알림 받기

[첫 실습](docs/renew-landed.ko.html)에서 배송 구역을 63122에서 04524로 바꿔 보세요. 두 지역은 같은 상품을 보는데 한 곳만 다시 알려야 합니다. [내 가격표 사용법](pilot/renew-landed.ko.md)을 따라 하면 공개 자료와 예산을 분리해서 시험할 수 있습니다.

[비서가 멈췄을 때](docs/renew-lease.ko.html) · [빠진 재고 소식](docs/renew-blindspot.ko.html) · [비공개 쿠폰](docs/renew-frontier.ko.html)
"""
    return _zip(
        {
            "시작.ko.md": intro.encode(),
            "docs/" + UI.name: screen(),
            **{n: source(n) for n in FILES},
        }
    )


def verify(raw):
    lab.need(raw == build() and UI.read_bytes() == screen())
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        lab.need(z.testzip() is None)
    return lab.sha(raw)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--write", action="store_true")
    if cli.parse_args().write:
        UI.write_bytes(screen())
        OUT.parent.mkdir(exist_ok=True)
        OUT.write_bytes(build())
    print(OUT.name, verify(build()))
