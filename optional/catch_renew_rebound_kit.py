"""Build the offline delivery timeline and portable redacted sample grader."""

import argparse
import io
import json
import zipfile

from . import catch_renew_rebound as lab
from . import catch_renew_veto as veto
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import source

ROOT = lab.ROOT
UI = ROOT / "docs/renew-rebound.ko.html"
OUT = ROOT / "artifacts/OfferWatch-Withdrawal.zip"
EX = "examples/renew-rebound/"
FILES = [
    "pilot/renew-rebound.ko.md",
    "tools/offerwatch_renew_interval.py",
    "tools/offerwatch_renew_interval.cjs",
    "tools/offerwatch_renew_rebound.py",
    EX + "sample.json",
    *[f"docs/renew-{k}.ko.html" for k in ("vacancy", "acknowledge", "partition")],
]


def contents():
    cases = lab.verified()
    totals = lab.totals(cases)
    d = json.loads(lab.OUT.read_bytes())["main"]
    for row, c in zip(cases, d["cases"], strict=True):
        row["end"] = c["cleared"] - c["start"]
    c = d["cases"][11]
    data = lab.timeline(c, lab.trace(d, c, "watch", c["sku"]))
    lab.need(data == json.loads(source(EX + "sample.json")))
    return {
        "sample": data,
        "cases": cases,
        "totals": totals,
        "veto": veto.totals(veto.verified()),
    }


def screen():
    text = source(EX + "template.html").decode()
    for key, value in (
        ("REBOUND_DATA", json.dumps(contents(), separators=(",", ":"))),
        ("REBOUND_READER;", source("tools/offerwatch_renew_interval.cjs").decode()),
        ("REBOUND_UI;", source(EX + "ui.js").decode()),
    ):
        lab.need(text.count(key) == 1 and "</script" not in value.lower())
        text = text.replace(key, value)
    return text.encode()


def build():
    intro = """# 회수해야 하는 알림과 다시 보낼 알림 구별하기

압축을 푼 뒤 [오프라인 실습](docs/renew-rebound.ko.html)을 여세요. 상품이 보류된 동안 잘못 남은 화면과 나중에 다시 유효해진 화면을 비교할 수 있습니다. [내 기록 검사](pilot/renew-rebound.ko.md)에는 개인 정보와 화면 이미지가 필요 없습니다.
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
