"""Portable merchant/agent replay with four diagnostics and a fixed input example."""

import argparse
import hashlib
import io
import zipfile

from . import catch_renew_baskets as lists
from . import catch_renew_baskets_gaps as missing
from . import catch_renew_bell as lab
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import source

OUT = lab.ROOT / "artifacts/OfferWatch-OneAlert.zip"
UI = lab.ROOT / "docs/renew-bell.ko.html"
FILES = [
    "tools/offerwatch_renew_bell.py",
    "examples/renew-bell/replay.py",
    "pilot/renew-bell.ko.md",
    "docs/renew-clear.ko.html",
    "docs/renew-minimum.ko.html",
    "docs/renew-markup.ko.html",
]


def contents():
    doc = lab.read()
    scores = lab.audit(doc)
    history = lists.read()["stores"]
    model = {
        "cases": [],
        "gaps": missing.read()["stores"],
        "history": {
            key: {g: stats["total"] for g, stats in v.items()}
            for key, v in history.items()
        },
    }
    for c, score in zip(doc["main"]["cases"], scores, strict=True):
        j = c[0]
        model["cases"].append(
            {
                "truth": lab.eligible(j),
                "results": score,
                "bytes": {k: r[2] for k, r in c[11][3].items()},
                "total": {k: q[-1] for k, q in c[12].items()},
            }
        )
    for n, k in [("before", "plain"), ("after", "marked")]:
        key = doc["main"]["cases"][0][13][k][1][-1][0]
        model[n] = doc["pixels"][key]
    return model


def screen():
    data = lab.pack(contents())
    template = source("examples/renew-bell/template.html")
    if template.count(b"BELL_RECORDS") != 1 or b"<" in data:
        raise ValueError("UI data")
    return template.replace(b"BELL_RECORDS", data)


def sample():
    c = lab.read()["main"]["cases"][0]
    ex = "examples/renew-bell/"
    rows = [[k, u, end, s, p] for k, u, _, _, end, s, p in c[8][-1]]
    files = {
        ex + k + ".html": lab.api.document(rows, k).encode() for k in lab.api.MODES
    }
    files[ex + "private-example.json"] = lab.pack(
        {
            "since": c[3],
            "at": c[11][1],
            "middle": [r[1] for r in c[6][-1]],
            "picks": c[11][2],
        }
    )
    return files


def build():
    start = """# 한 번만 알려 준다면 어떤 할인을 골라야 할까?

[가상 화면과 실제 가격표 비교](docs/renew-bell.ko.html)부터 열어 보세요. 한 상품만 재할인하는 조건에서 16회 모두 맞힐 수 있던 이유와 공개 가격표에서는 차이가 작아지는 이유를 비교합니다.

[개발자 실습 안내](pilot/renew-bell.ko.md)에는 판매자 HTML 4개와 같은 비서를 재생하는 방법이 있습니다. 모든 예제는 가상의 관심 목록을 사용하며 브라우저로 열어도 외부 요청과 발송은 없습니다.
"""
    return _zip(
        {
            "시작.ko.md": start.encode(),
            "docs/renew-bell.ko.html": screen(),
            **sample(),
            **{k: source(k) for k in FILES},
        }
    )


def verify(raw):
    if raw != build() or UI.read_bytes() != screen():
        raise ValueError("Mismatch")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if z.testzip() is not None:
            raise ValueError("Archive")
    return hashlib.sha256(raw).hexdigest()


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--write", action="store_true")
    args = cli.parse_args()
    if args.write:
        UI.write_bytes(screen())
        OUT.parent.mkdir(exist_ok=True)
        OUT.write_bytes(build())
    print(OUT.name, verify(OUT.read_bytes() if args.write else build()))
