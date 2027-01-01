"""Regrade the local feed panels and generate the standalone merchant check."""

import argparse
import base64
import json

from optional.woo import updates, updates_repair
from optional.woo.screen import inspect

from .offer_updates import feed
from .slot_report import render
from .update_pack import files, fixture, package
from .woo_watch import load

ROOT = updates.ROOT
TEMPLATE = ROOT / "tools/updates-report.tpl"
OUTPUT = ROOT / "docs/updates-report.ko.html"
SAMPLE = ROOT / "examples/updates.json"
MAIN = (
    "HTML 상품 링크",
    "HTML과 JSON-LD",
    "RSS 상품 링크",
    "RSS 식별자 변경",
    "RSS 변경별 주소",
    "HTML 변경별 주소",
    "Atom 변경별 주소",
    "본문 전체 비교",
)
FOLLOW = (
    "매장 RSS 자동 탐색",
    "매장 RSS 직접 지정",
    "검증 후 자동 탐색",
    "검증한 RSS 지정",
    "검증한 Atom 지정",
    "정해진 두 시점",
    "일반 본문 비교",
    "검증한 본문 비교",
)
LABELS = {
    "price": "상품 가격 하락",
    "shipping": "배송 조건만 변경",
    "repeat": "같은 가격에 재할인",
    "stale_first": "첫 조회 지연",
    "stale_all": "내내 이전 정보",
    "early": "먼저 나온 할인 공지",
    "noise": "메뉴만 두 번 변경",
    "competing": "일반 소식 피드 우선",
    "near_miss": "무료 배송 1원 부족",
    "revoked": "알림 권한 철회",
    "stale": "기존 공개 정보 지연",
    "both_stale": "두 경로 모두 지연",
}


def panel(report, labels):
    raw = json.loads(report.read_bytes())
    trials = raw["trials"]
    scores = []
    for key, name in zip("abcdefgh", labels, strict=True):
        readings = []
        for t in trials:
            screen = t["screens"][key]
            start = t["rows"][t.get("start", 2)]["changed"] - t["base"]
            score = inspect(
                screen["samples"],
                start=start,
                end=t["end"] - t["base"],
                eligible=t["eligible"],
            )
            if score != screen["score"]:
                raise ValueError("Display evidence changed")
            cases = t["rows"]
            scans = [row["scans"][key] for row in cases]
            readings.append(
                {
                    "label": LABELS[t["case"]]
                    + (f" · {t['start']}번" if "start" in t else ""),
                    "valid": t["eligible"],
                    "ok": score["confirmed"],
                    "by": score["brackets"][0]["by"] - start
                    if score["confirmed"]
                    else None,
                    "quiet": score["outcome"] == "quiet" and not score["flags"],
                    "uncertain": not score["coverage"] or bool(score["flags"]),
                    "new": sum(s["new"] for s in scans),
                    "carts": sum(key in row["carts"] for row in cases),
                    "http": sum(len(s["http"]) for s in scans),
                }
            )
        scores.append({"name": name, "readings": readings})
    return scores


def generate():
    example = load(SAMPLE)
    rows = fixture(example)
    base = example["root"]
    cases = {}
    for choice in ("product", "guid", "event", "atom"):
        cases[choice] = [feed(base, [row], choice) for row in rows[1:3]]
    cases["history"] = [
        files(example | {"checks": example["checks"][:limit]})["rss.xml"]
        for limit in (2, 4)
    ]
    data = {
        "samples": cases,
        "zip": base64.b64encode(package(example)).decode(),
        "example": json.dumps(example, indent=2),
        "main": panel(updates.REPORT, MAIN),
        "repair": panel(updates_repair.REPORT, FOLLOW),
    }
    return render(TEMPLATE, "__DATA__", data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    body = generate()
    if args.check:
        if body != OUTPUT.read_bytes():
            raise SystemExit("Regenerate the update report")
    else:
        OUTPUT.write_bytes(body)
