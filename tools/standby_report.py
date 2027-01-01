"""로컬 매장 기록에서 두 알림 경로의 화면 표시와 추가 비용을 짝지어 비교합니다."""

import argparse
import json
import sys
from pathlib import Path

MAX_BYTES = 4 * 1024 * 1024
MAX_MS = 366 * 24 * 60 * 60 * 1000
MIN_VISIBLE_MS = 500
MARGIN_MS = 60
ARMS = ("baseline", "candidate")
COSTS = ("save_ms", "idle_ms", "checks")
SOURCES = {"synthetic": "합성 예시", "lab": "실험실", "pilot": "매장 시험"}
ERRORS = {
    "wrong_amount": "총액 오류",
    "out_of_stock": "품절",
    "duplicate": "추가 표시",
    "withdrawn": "철회 후 표시",
    "late": "마감 이후 표시",
    "ineligible": "부적격 표시",
}
REASONS = {
    "unsafe": "표시 오류가 있어 두 경로를 점검해야 합니다.",
    "not_pilot": "매장 시험 자료가 아닙니다.",
    "unknown": "화면 관측이 누락됐습니다.",
    "no_gain": "제때 표시한 순증이 없습니다.",
    "margin": "후보의 성공 중 종료 여유가 60ms 미만인 건이 있습니다.",
    "cost_unknown": "저장 응답·대기·카트 확인 중 측정 누락이 있습니다.",
    "save_slower": "후보의 저장 응답 또는 짝별 추가 지연의 95백분위가 악화됐습니다.",
    "more_idle": "후보의 미사용 대기 시간이 늘었습니다.",
    "more_checks": "후보의 카트 확인 수가 늘었습니다.",
}
DECISIONS = {
    "stop": "중단 후 오류 조사",
    "hold": "보류",
    "review": "추가 검토 가능",
}


class Invalid(ValueError):
    """Validation errors carry no input text or paths."""


def _require(ok):
    if not ok:
        raise Invalid()


def _fields(obj, *keys):
    _require(type(obj) is dict and obj.keys() == set(keys))


def _number(value, limit=MAX_MS):
    _require(type(value) is int and 0 <= value <= limit)


def _unique(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs))
    return result


def _arm():
    return {
        "shows": 0,
        "on_time": 0,
        "buffered": 0,
        "short": 0,
        "unknown": 0,
        "absent": 0,
        "unknown_ineligible": 0,
        "unsafe": dict.fromkeys(ERRORS, 0),
    }


def _observe(tally, events, eligible, deadline):
    if events is None:
        tally["unknown" if eligible else "unknown_ineligible"] += 1
        return False
    _require(type(events) is list)
    if not events and eligible:
        tally["absent"] += 1
    tally["shows"] += len(events)
    errors = tally["unsafe"]
    errors["duplicate"] += max(0, len(events) - 1)
    for event in events:
        _fields(event, "first_ms", "last_ms", "amount_ok", "stock_ok", "withdrawn")
        first, last = event["first_ms"], event["last_ms"]
        _number(first)
        _number(last)
        _require(first <= last)
        _require(
            all(type(event[k]) is bool for k in ("amount_ok", "stock_ok", "withdrawn"))
        )
        faults = {
            "wrong_amount": not event["amount_ok"],
            "out_of_stock": not event["stock_ok"],
            "withdrawn": event["withdrawn"],
            "late": last >= deadline,
            "ineligible": not eligible,
        }
        for key, bad in faults.items():
            errors[key] += bad
        if len(events) == 1 and not any(faults.values()):
            if last - first < MIN_VISIBLE_MS:
                tally["short"] += 1
                return False
            tally["on_time"] += 1
            tally["buffered"] += last <= deadline - MARGIN_MS
            return True
    return False


def _p95(values):
    # Nearest rank ceil(.95*n). Never summarize only the complete subset.
    return None if None in values else sorted(values)[(95 * len(values) - 1) // 100]


def _delta(base, candidate):
    return None if base is None or candidate is None else candidate - base


def _costs(batches, results):
    for arm in ARMS:
        for batch in batches:
            _fields(batch[arm], *COSTS)
        measured = results[arm]["measured"] = {}
        for key in COSTS:
            values = [batch[arm][key] for batch in batches]
            for value in values:
                if value is not None:
                    _number(value, 10_000_000 if key == "checks" else MAX_MS)
            measured[key] = len(values) - values.count(None)
            if key == "save_ms":
                results[arm]["save_p95_ms"] = _p95(values)
            else:
                results[arm][key] = None if None in values else sum(values)
    paired = results["paired"]
    paired["save_delta_p95_ms"] = _p95(
        [
            _delta(batch["baseline"]["save_ms"], batch["candidate"]["save_ms"])
            for batch in batches
        ]
    )
    for key, dest in (("idle_ms", "idle_delta_ms"), ("checks", "checks_delta")):
        paired[dest] = _delta(results["baseline"][key], results["candidate"][key])


def _gate(results):
    base, new = (results[k] for k in ARMS)
    paired = results["paired"]
    reasons = []
    if any(any(arm["unsafe"].values()) for arm in (base, new)):
        reasons.append("unsafe")
    if results["source"] != "pilot":
        reasons.append("not_pilot")
    if any(arm["unknown"] or arm["unknown_ineligible"] for arm in (base, new)):
        reasons.append("unknown")
    if paired["net"] <= 0:
        reasons.append("no_gain")
    if new["on_time"] != new["buffered"]:
        reasons.append("margin")
    if any(
        paired[k] is None
        for k in ("save_delta_p95_ms", "idle_delta_ms", "checks_delta")
    ):
        reasons.append("cost_unknown")
    if paired["save_delta_p95_ms"] is not None and (
        paired["save_delta_p95_ms"] > 0 or new["save_p95_ms"] > base["save_p95_ms"]
    ):
        reasons.append("save_slower")
    if paired["idle_delta_ms"] is not None and paired["idle_delta_ms"] > 0:
        reasons.append("more_idle")
    if paired["checks_delta"] is not None and paired["checks_delta"] > 0:
        reasons.append("more_checks")
    status = "stop" if "unsafe" in reasons else "hold" if reasons else "review"
    return {"status": status, "reasons": reasons}


def report(data):
    """Validate a closed schema and return only aggregate counts and durations."""
    _fields(data, "source", "batches")
    _require(type(data["source"]) is str and data["source"] in SOURCES)
    batches = data["batches"]
    _require(type(batches) is list and batches)
    paired = dict.fromkeys(("gained", "lost", "both", "neither"), 0)
    results = {
        "source": data["source"],
        "batches": len(batches),
        "eligible": 0,
        "ineligible": 0,
        "baseline": _arm(),
        "candidate": _arm(),
        "paired": paired,
    }
    for batch in batches:
        _fields(batch, "deadline_ms", "pairs", *ARMS)
        deadline = batch["deadline_ms"]
        _number(deadline)
        _require(deadline > 0 and type(batch["pairs"]) is list and batch["pairs"])
        for pair in batch["pairs"]:
            _fields(pair, "eligible", *ARMS)
            eligible = pair["eligible"]
            _require(type(eligible) is bool)
            results["eligible" if eligible else "ineligible"] += 1
            left, right = (
                _observe(results[k], pair[k], eligible, deadline) for k in ARMS
            )
            if eligible:
                key = (("neither", "gained"), ("lost", "both"))[left][right]
                paired[key] += 1
    for arm in ARMS:
        results[arm]["missed"] = results["eligible"] - results[arm]["on_time"]
    net = paired["net"] = paired["gained"] - paired["lost"]
    paired["net_bounds"] = [
        net - results["baseline"]["unknown"],
        net + results["candidate"]["unknown"],
    ]
    _costs(batches, results)
    results["gate"] = _gate(results)
    return results


def _display(value):
    return "미측정" if value is None else str(value)


def korean(data):
    p = data["paired"]
    low, high = p["net_bounds"]
    lines = [
        f"{SOURCES[data['source']]} · 저장 {data['batches']}쌍 · 적격 {data['eligible']}쌍 · 부적격 {data['ineligible']}쌍",
        f"500ms 이상 표시 기준으로 새로 잡은 건 {p['gained']}, 놓친 건 {p['lost']}, 순증 {p['net']:+d}",
        f"두 경로 모두 성공 {p['both']}, 모두 미달 {p['neither']}. 미확인 결과에 따른 순증 범위 {low:+d}~{high:+d}",
    ]
    for arm, title in zip(ARMS, ("기존", "후보"), strict=True):
        a = data[arm]
        lines.extend(
            [
                f"\n{title} 경로 · 제때 표시 {a['on_time']}건, 그중 60ms 여유 {a['buffered']}건",
                f"적격 미달 {a['missed']}건 중 미확인 {a['unknown']}, 미표시 {a['absent']}, 짧은 표시 {a['short']}",
                f"전체 표시 {a['shows']}건 · 부적격 미확인 {a['unknown_ineligible']}건",
                " · ".join(f"{v} {a['unsafe'][k]}" for k, v in ERRORS.items()),
                f"저장 응답 p95(ms) {_display(a['save_p95_ms'])} · 미사용 대기(ms) {_display(a['idle_ms'])} · 카트 확인(회) {_display(a['checks'])}",
                "측정한 저장 쌍 수(응답/대기/확인) "
                + "/".join(str(a["measured"][k]) for k in COSTS),
            ]
        )
    gate = data["gate"]
    lines.extend(
        [
            f"\n후보 증감 · 짝별 저장 지연 p95(ms) {_display(p['save_delta_p95_ms'])} · 대기(ms) {_display(p['idle_delta_ms'])} · 확인(회) {_display(p['checks_delta'])}",
            f"판정은 {DECISIONS[gate['status']]}입니다. 실제 열람과 수익은 별도 검증이 필요합니다.",
        ]
    )
    lines.extend("- " + REASONS[reason] for reason in gate["reasons"])
    return "\n".join(lines)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "입력 파일 하나와 선택 인자 --json만 지정하세요.\n")


def main(argv=None):
    parser = _Parser(prog="standby_report.py", description=__doc__, allow_abbrev=False)
    parser.add_argument("path", type=Path, help="매장 내부의 JSON 파일")
    parser.add_argument(
        "--json", action="store_true", help="집계 결과를 JSON으로 출력합니다."
    )
    args = parser.parse_args(argv)
    try:
        _require(args.path.is_file())
        with args.path.open("rb") as f:
            raw = f.read(MAX_BYTES + 1)
        _require(len(raw) <= MAX_BYTES)
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
        result = report(data)
    except (OSError, ValueError, RecursionError):
        print(
            "입력을 확인하세요. 최대 4MiB인 UTF-8 JSON과 지정된 필드·형식만 허용합니다.",
            file=sys.stderr,
        )
        return 2
    print(json.dumps(result, sort_keys=True, indent=2) if args.json else korean(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
