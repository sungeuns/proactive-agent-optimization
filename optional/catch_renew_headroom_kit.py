"""Build the portable, network-free hold and cart reviewer."""

import argparse
import io
import json
import zipfile

from . import catch_renew_extend as extension
from . import catch_renew_headroom as lab
from . import catch_renew_headroom_cost as costs
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import source

ROOT = lab.ROOT
UI = ROOT / "docs/renew-headroom.ko.html"
OUT = ROOT / "artifacts/OfferWatch-Headroom.zip"
EX = "examples/renew-headroom/"
LIB = "tools/offerwatch_renew_stock.cjs"
FILES = [
    EX + "stock.csv",
    LIB,
    "pilot/renew-headroom.ko.md",
    *[f"docs/renew-{k}.ko.html" for k in ("stockflags", "quantities", "revise")],
]


def contents():
    record = lab.read()
    cases = lab.audit(record)
    for sample, c in zip(cases, record["main"]["cases"], strict=True):
        sample["totals"] = {m: [r[0] for r in rows] for m, rows in c["traces"].items()}
        sample["ends"] = c["end"] - c["at"]
        sample["carts"] = [r[5][-1] for r in c["verify"]]
    return {
        "csv": source(EX + "stock.csv").decode(),
        "cases": cases,
        "lanes": lab.w.LANES,
        "stats": lab.summary(cases),
        "cost": costs.verify(),
        "extension": extension.verify(),
    }


def screen():
    text = source(EX + "template.html").decode()
    values = {
        "DATA": json.dumps(
            contents(), ensure_ascii=False, separators=(",", ":")
        ).replace("<", "\\u003c"),
        "LIB;": source(LIB).decode(),
        "UI;": source(EX + "ui.js").decode(),
    }
    for tag, body in values.items():
        key = "HEADROOM_" + tag
        lab.need(text.count(key) == 1 and "</script" not in body.lower())
        text = text.replace(key, body)
    return text.encode()


def build():
    intro = """# 할인 중인 마지막 한 개

[재고 보류 실험과 입력 실습](docs/renew-headroom.ko.html)을 브라우저에서 여세요. 연결이나 계정 없이 사용할 수 있습니다. 다른 화면과 함께 docs 폴더에 두세요.

같은 형식의 자료를 다루는 비서 개발자는 [오프라인 검토 방법](pilot/renew-headroom.ko.md)도 확인할 수 있습니다. 실제 장바구니, 주문, 발송과 연결되어 있지 않습니다.
"""
    return _zip(
        {
            "시작.ko.md": intro.encode(),
            "docs/" + UI.name: screen(),
            **{k: source(k) for k in FILES},
        }
    )


def verify(raw):
    lab.need(raw == build() and UI.read_bytes() == screen())
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        lab.need(archive.testzip() is None)
    return lab.sha(raw)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--write", action="store_true")
    if cli.parse_args().write:
        UI.write_bytes(screen())
        OUT.parent.mkdir(exist_ok=True)
        OUT.write_bytes(build())
    print(OUT.name, verify(build()))
