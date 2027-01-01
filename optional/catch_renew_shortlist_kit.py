"""An offline browser lab and a local event verifier, with no customer traffic."""

import argparse
import io
import json
import zipfile

from . import catch_renew_lastcall as late
from . import catch_renew_shortlist as lab
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import source

ROOT = lab.ROOT
UI = ROOT / "docs/renew-shortlist.ko.html"
OUT = ROOT / "artifacts/OfferWatch-Shortlist.zip"
EX = "examples/renew-shortlist/"
LIB = "tools/offerwatch_renew_shortlist.cjs"
STOCK = "tools/offerwatch_renew_stock.cjs"
FILES = [
    LIB,
    STOCK,
    EX + "replay.json",
    "pilot/renew-shortlist.ko.md",
    *[
        f"docs/renew-{k}.ko.html"
        for k in (
            "contend",
            "overlap",
            "headroom",
            "quantities",
            "stockflags",
            "revise",
        )
    ],
]


def contents():
    data = lab.read()
    cases = lab.audit(data)
    for c, entry in zip(cases, data["main"]["cases"], strict=True):
        c["eligible"] = [sorted(lab.free(m)) for m in lab.s.states(c["j"])]
        c["left"] = entry["end"] - entry["shown"]
        for g, p in enumerate(c["users"]):
            for k, q in p["arms"].items():
                q["trace"] = [
                    [r[0] for r in collection]
                    for collection in entry["q"][str(g) + "-" + k]
                ]
    return {
        "cases": cases,
        "arms": lab.s.ARMS,
        "shared": lab.totals(cases),
        "separate": lab.totals(cases, False),
        "late": late.verify(),
    }


def screen():
    text = source(EX + "template.html").decode()
    values = {
        "DATA": json.dumps(
            contents(), ensure_ascii=False, separators=(",", ":")
        ).replace("<", "\\u003c"),
        "STOCK;": source(STOCK).decode(),
        "LIB;": source(LIB).decode(),
        "UI;": source(EX + "ui.js").decode(),
    }
    for tag, body in values.items():
        key = "SHORTLIST_" + tag
        lab.need(text.count(key) == 1 and "</script" not in body.lower())
        text = text.replace(key, body)
    return text.encode()


def build():
    intro = """# 최저가가 바뀌었을 때 개인 비서가 고르는 방법

[실험 열기](docs/renew-shortlist.ko.html)에서 재고가 풀리거나 다른 손님에게 잡힌 순간을 살펴보세요. 오프라인으로 작동합니다.

[비서용 기록 재생](pilot/renew-shortlist.ko.md)에서 이전 견적과 최신 견적이 거꾸로 도착하는 상황도 확인할 수 있습니다. 실주문, 예약, 실제 알림을 실행하지 않습니다.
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
