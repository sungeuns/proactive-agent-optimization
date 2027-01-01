"""Build the portable KRW shipping worksheet and display evidence from lab runs."""

import argparse
import json

from optional.woo import workload, zone_trial
from optional.woo.screen import inspect

from .slot_report import render
from .zone_offer import STYLES, sentence

ROOT = zone_trial.ROOT
TEMPLATE = ROOT / "tools/zone-report.tpl"
OUTPUT = ROOT / "docs/zone-report.ko.html"
LABELS = {
    "stable": "안내 표현 유지",
    "reword": "한국어 안내 수정",
    "english": "영어 안내 수정",
    "first_stale": "첫 관측 지연",
    "all_stale": "행사 내내 이전 페이지",
    "near_miss": "무료 배송 기준에 1원 부족",
    "conflict": "요약과 본문 불일치",
}
COST = {
    "기존 장바구니만 확인": "direct_resume",
    "목록과 새 장바구니 매번": "list_always",
    "설정 별도 조회": "separate",
    "설정 포함 + 새 장바구니": "attached",
    "설정 포함 + 기존 장바구니": "attached_resume",
}


def summary(trial):
    zero = trial["origin"] * 1000
    start = trial["writes"][1][1] - zero
    end = trial["end"] - zero
    eligible = any(row["oracle"][2] <= 100000 for row in trial["rows"])
    rows = []
    for key in zone_trial.KEYS:
        screen = trial["screens"][key]
        score = inspect(screen["samples"], start=start, end=end, eligible=eligible)
        if screen["score"] != score:
            raise ValueError("Invalid recording")
        status = score["outcome"]
        if not score["coverage"]:
            status = "unknown"
        elif "visible_at_or_after_end" in score["flags"]:
            status = "linger"
        elif score["flags"]:
            status = "invalid"
        delay = (
            score["brackets"][0]["by"] - start if status in ("hit", "linger") else None
        )
        rows.append([sum(key in r["carts"] for r in trial["rows"]), status, delay])
    return {"label": LABELS[trial["case"]], "case": trial["case"], "rows": rows}


def templates():
    # Keep one set of sentence templates for the browser and Python experiments.
    return {
        style: [
            sentence(
                "REGION",
                {"before_coupon": flag, "minimum": 123456789, "fee": 234567891},
                style,
            )
            .replace("123,456,789", "MINIMUM")
            .replace("234,567,891", "FEE")
            for flag in (False, True)
        ]
        for style in STYLES
    }


def generate():
    samples = json.loads(zone_trial.REPORT.read_bytes())["trials"]
    text = json.loads(zone_trial.TEXT_REPORT.read_bytes())["trials"]
    raw = json.loads(workload.REPORT.read_bytes())
    costs = {
        mode: {label: raw["analysis"][mode][key] for label, key in COST.items()}
        for mode in ("fixed", "on_demand")
    }
    estimate = json.loads((ROOT / "results/woo-estimate.json").read_bytes())
    for mode, paths in costs.items():
        paths["쿠폰 확정 시 예상 총액 선별"] = estimate[mode]
    fetched = json.loads((ROOT / "results/fetch-zones.json").read_bytes())["samples"]
    examples = [fetched[i]["results"]["text"]["text"] for i in (98, 483)]
    return render(
        TEMPLATE,
        "__DATA__",
        {
            "direct": [summary(t) for t in samples],
            "text": [summary(t) for t in text],
            "cost": costs,
            "templates": templates(),
            "examples": examples,
        },
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    args = p.parse_args()
    result = generate()
    if args.check:
        if OUTPUT.read_bytes() != result:
            raise SystemExit("Stale shipping report")
    else:
        OUTPUT.write_bytes(result)
