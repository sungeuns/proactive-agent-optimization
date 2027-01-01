"""Offline trace viewer and an editable cost comparison. No external assets."""

import argparse
import json

from optional.relay_evidence import LANES, REPORT, audit, verify

from .slot_report import ROOT, render

TEMPLATE = ROOT / "tools/relay-report.tpl"
OUTPUT = ROOT / "docs/relay.ko.html"
NAMES = (
    "HTML",
    "HTML + JSON-LD",
    "결제액 세 번",
    "예정 시각 활용",
    "상품 번호",
    "배송 변경 포함",
    "공개 가격 포함",
    "8초 확인 유지",
)
CASES_KO = {
    "normal": "정상",
    "earlier": "시작 앞당김",
    "later": "시작 연기",
    "added": "신규 등록",
    "delivery": "뒤늦은 무료 배송",
    "noise": "불필요한 변경 두 번",
    "lost": "시작 신호 유실",
    "cancel": "취소",
    "revoke": "동의 철회",
    "paid": "배송비 초과",
}


def event(tick, k):
    read = tick["reads"].get(k)
    if not read:
        return ""
    if k in tick["carts"]:
        return str(tick["carts"][k][1][2] // 1000)
    if "page" in read:
        return "문서"
    return {"above": "제외", "held": "보류", "idle": ""}[read["reason"]]


def payload(d):
    audit(d)
    rows = []
    for trial in d["trials"]:
        spec = trial["spec"]
        kind, planned, actual = spec
        stats = verify(trial, tuple(spec), d["bodies"])
        lanes = []
        for k in LANES:
            c = stats[k]
            sc = trial["screens"][k]["score"]
            flags = sc["flags"]
            label = (
                "기한 내"
                if sc["confirmed"]
                else "미확정"
                if not sc["coverage"]
                else "마감 후 잔류"
                if "visible_at_or_after_end" in flags
                else "무표시"
                if sc["outcome"] == "quiet"
                else "누락"
            )
            lanes.append(
                {
                    "c": c["carts"],
                    "p": c["pages"],
                    "o": c["connections"],
                    "b": c["body"],
                    "ok": c["confirmed"],
                    "inbox": c["received"],
                    "status": label,
                    "unknown": c["unknown"],
                    "steps": [event(r, k) for r in trial["rounds"]],
                    "first": sc["brackets"][0]["by"] if sc["brackets"] else None,
                }
            )
        rows.append(
            {
                "kind": kind,
                "title": CASES_KO[kind],
                "planned": planned,
                "actual": actual,
                "eligible": stats[LANES[0]]["eligible"],
                "lanes": lanes,
                "truth": [r["reference"][1][2] // 1000 for r in trial["rounds"]],
            }
        )
    return {"names": NAMES, "rows": rows}


def generate():
    return render(TEMPLATE, "__DATA__", payload(json.loads(REPORT.read_bytes())))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    args = cli.parse_args()
    raw = generate()
    if args.check:
        if OUTPUT.read_bytes() != raw:
            raise SystemExit("Relay report has changed")
    else:
        OUTPUT.write_bytes(raw)
