"""Generate the static browser comparison and portable branch reviewer."""

import argparse
import hashlib
import io
import json
import zipfile

from . import catch_renew_branch as branch
from . import catch_renew_broadcast as broadcast
from .catch_renew_delivery_kit import _zip
from .catch_renew_inbox_kit import source

ROOT = broadcast.ROOT
UI = ROOT / "docs/renew-broadcast.ko.html"
OUT = ROOT / "artifacts/OfferWatch-Broadcast.zip"
LIB = "tools/offerwatch_renew_branches.cjs"
EX = "examples/renew-broadcast/"
FILES = [
    LIB,
    EX + "prices.csv",
    "pilot/renew-broadcast.ko.md",
    *[f"docs/renew-{k}.ko.html" for k in ("week", "guard-live", "planned")],
]
rows = [
    ("균등 2회 + 이력", 2, "uniform", "seller"),
    ("공통 2회 + 이력", 2, "common", "seller"),
    ("요일별 2회 + 이력", 2, "weekday", "seller"),
    ("직접 2회", 2, "direct", "local"),
    ("직접 3회", 3, "direct", "local"),
    ("요일별 2회 · 한 개씩", 2, "weekday", "seller_one"),
]


def contents():
    data = broadcast.read()
    verified = broadcast.audit(data)
    cases = []
    for c, (goal, stats) in zip(data["main"]["cases"], verified, strict=True):
        changes = {
            m: [json.loads(r[2])[0] for r in v]
            for m, v in broadcast.recover(c).items()
            if m in broadcast.p.CHANNELS
        }
        cases.append(
            {
                "goal": goal,
                "scores": stats,
                "events": changes,
                "revoked": bool(c["revoked"]),
                "resume": any(x[3] for x in c["trace"]),
                "newSource": c["policy"] == "clone",
                "total": next((q[-1] for q in c["quotes"].values()), None),
                "codes": {m: c["logs"][m][-1][2] for m in broadcast.p.html.MODES},
                "left": c["end"] - c["at"],
            }
        )
    transfer = branch.verify()["samples"]
    stores = {}
    for store, d in branch.d.verify()["samples"].items():
        values = {}
        for title, budget, method, arm in rows:
            value = d["budgets"][str(budget)]["schedules"][method][arm]
            values[title] = [value[k] for k in ("hit", "timely", "closed")]
        stores[store] = {
            "counts": d["counts"],
            "rows": values,
            "overlap": d["overlap"],
            "transfer": transfer["1002_" + store]["total"]["arms"],
        }
    return {
        "csv": source(EX + "prices.csv").decode(),
        "totals": broadcast.summary(verified),
        "stores": stores,
        "cases": cases,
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
    for tag, s in values.items():
        key = "BROADCAST_" + tag
        broadcast.need(text.count(key) == 1 and "</script" not in s.lower())
        text = text.replace(key, s)
    return text.encode()


def build():
    intro = """# 비서가 연결을 잃은 사이

[실험과 지점별 비교](docs/renew-broadcast.ko.html)에서 연결과 이력을 바꿔 보세요. 인터넷 연결이나 별도 설치가 필요 없습니다.

[가격표 입력과 비서 연동](pilot/renew-broadcast.ko.md)에서 같은 CSV를 기기 안에서 직접 확인할 수 있습니다. 실습에서는 외부 요청이나 발송을 하지 않습니다.
"""
    return _zip(
        {
            "시작.ko.md": intro.encode(),
            "docs/" + UI.name: screen(),
            **{n: source(n) for n in FILES},
        }
    )


def verify(raw):
    broadcast.need(raw == build() and UI.read_bytes() == screen())
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        broadcast.need(z.testzip() is None)
    return hashlib.sha256(raw).hexdigest()


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--write", action="store_true")
    if cli.parse_args().write:
        UI.write_bytes(screen())
        OUT.parent.mkdir(exist_ok=True)
        OUT.write_bytes(build())
    print(OUT.name, verify(build()))
