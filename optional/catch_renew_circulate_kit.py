"""Offline aggregate calculator and four recorded trials."""

import argparse
import io
import json
import zipfile

from tools import offerwatch_renew_shared_cost as cost

from . import catch_renew_circulate as lab
from . import catch_renew_maskquote as small
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import source

ROOT = lab.ROOT
UI = ROOT / "docs/renew-circulate.ko.html"
OUT = ROOT / "artifacts/OfferWatch-SharedStock.zip"
EX = "examples/renew-circulate/"
FILES = [
    "tools/offerwatch_renew_shared_cost.py",
    EX + "costs.csv",
    "pilot/renew-circulate.ko.md",
    *[f"docs/renew-{k}.ko.html" for k in ("locality", "unhold", "takeover")],
]


def contents():
    data = lab.totals(lab.verified())
    for n, r in small.verify().items():
        x = data["batch" + str(n)]
        y = data["bits" + str(n)]
        lab.need(x["http"] == r["batch"] and x["listed"] == r["listed"])
        lab.need(x["correct"] == y["correct"] == r["correct"] == y["opportunities"])
        lab.need(y["internal"] == n * 32 * y["public"])
        x["compact"] = r["compact"]
    z = data["bits6"]
    lab.need(
        cost.read(source(EX + "costs.csv"))
        == cost.compare(
            data["batch6"]["compact"], z["shared"], z["wire"], 6 * z["public"], 32
        )
    )
    return data


def screen():
    text = source(EX + "template.html").decode()
    for key, value in (
        ("CIRCULATE_DATA", json.dumps(contents(), separators=(",", ":"))),
        ("CIRCULATE_UI;", source(EX + "ui.js").decode()),
    ):
        lab.need(text.count(key) == 1 and "</script" not in value.lower())
        text = text.replace(key, value)
    return text.encode()


def build():
    intro = """# 여러 비서의 재고 확인

[비서 수에 따른 비교](docs/renew-circulate.ko.html)에서 두 방식을 바꿔 보세요. [매장 합계로 계산하는 법](pilot/renew-circulate.ko.md)도 담았습니다. 파일을 모두 푼 뒤 열면 됩니다. 계정, 외부 접속이나 결제가 필요 없습니다.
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
