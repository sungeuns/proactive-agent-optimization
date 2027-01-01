"""Audit scheduled drops against independent fixed-time, shipping-inclusive quotes."""

import argparse
import json
import re
import sys
from datetime import UTC, date, datetime
from pathlib import Path

CALENDAR = "shop,sku,zone,announced_utc,scheduled_day_utc"
PRICES = "shop,sku,zone,observed_utc,total_krw"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,47}")
BYTES = 16 * 1024 * 1024
STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
REVIEW = {
    "noSchedule": "관측 파일 · 예고를 찾지 못한 인하",
    "scope": "예고 파일 · 관측에 없는 매장·상품·구역",
    "missingToday": "예고 파일 · 당일 금액 누락",
    "missingPrevious": "예고 파일 · 전날 금액 누락",
    "missingBoth": "예고 파일 · 양일 금액 누락",
    "offTarget": "예고 파일 · 5% 인하 미달",
    "shortLead": "예고 파일 · 인하했으나 120시간 미확보",
    "partialWindow": "예고 파일 · 120시간 전 예고 적중, 직전 닷새 관측 부족",
}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def read_file(path):
    check(path.is_file(), "두 입력 모두 일반 CSV 파일이어야 합니다.")
    with path.open("rb") as stream:
        return stream.read(BYTES + 1)


def rows(raw, header):
    label = "예고" if header == CALENDAR else "관측"
    check(0 < len(raw) <= BYTES, f"{label} 파일은 1바이트에서 16MiB까지 허용합니다.")
    text = raw.decode("utf-8-sig").replace("\r\n", "\n").removesuffix("\n")
    names, *lines = text.split("\n", 100001)
    check(names == header, f"{label} 헤더가 다릅니다. {header}")
    check(len(lines) <= 100000, f"{label} 파일은 10만 행까지 허용합니다.")
    for i, line in enumerate(lines, 2):
        loc = f"{label} {i}행"
        fields = line.split(",", 5)
        check(len(fields) == 5, loc + "에 다섯 열이 필요합니다.")
        shop, sku, zone, stamp, value = fields
        check(
            NAME.fullmatch(shop)
            and NAME.fullmatch(sku)
            and re.fullmatch("[0-9]{5}", zone),
            loc + "의 매장·상품 코드나 5자리 배송 구역을 확인하세요.",
        )
        try:
            # Exact UTC seconds. Do not round a late notice up to a whole day.
            check(STAMP.fullmatch(stamp), "stamp")
            instant = datetime.fromisoformat(stamp)
            check(instant.isoformat().replace("+00:00", "Z") == stamp, "stamp")
            if header == CALENDAR:
                day = date.fromisoformat(value)
                if day.isoformat() != value:
                    raise ValueError
                item = day.toordinal()
            else:
                check(re.fullmatch("[1-9][0-9]{0,8}", value), "total")
                item = int(value)
        except ValueError:
            raise ValueError(
                loc + "의 UTC 시각, 날짜 또는 원 단위 금액을 확인하세요."
            ) from None
        yield (shop, sku, zone), instant, item, i


def ratio(n, d):
    return {"count": n, "total": d, "percent": round(100 * n / d, 4) if d else None}


def audit(calendar, observations, shop=None, *, review=False):
    check(shop is None or NAME.fullmatch(shop), "매장 코드를 확인하세요.")
    signals = {}
    clocks = {}
    quotes = {}
    spans = {}
    issues = {k: [] for k in REVIEW}
    positions = {}
    calendar_rows = price_rows = 0
    for scope, stamp, day, line in rows(calendar, CALENDAR):
        if shop is None or scope[0] == shop:
            calendar_rows += 1
            key = (scope, day)
            signals[key] = min(signals.get(key, (stamp, line)), (stamp, line))
    for scope, stamp, value, line in rows(observations, PRICES):
        if shop is not None and scope[0] != shop:
            continue
        price_rows += 1
        loc = f"관측 {line}행"
        check(
            clocks.setdefault(scope, stamp.time()) == stamp.time(),
            loc + "의 관측 시각이 다른 날과 다릅니다.",
        )
        day = stamp.toordinal()
        first, last = spans.get(scope, (day, day))
        spans[scope] = (min(day, first), max(day, last))
        key = (scope, day)
        if review:
            positions.setdefault(key, line)
        check(
            quotes.setdefault(key, value) == value,
            loc + "이 같은 날짜의 기존 관측액과 다릅니다.",
        )
    if shop is not None:
        check(signals or quotes, "입력에 해당 매장 코드가 없습니다.")
    unknown = {"scope": 0, "missingToday": 0, "missingPrevious": 0, "missingBoth": 0}
    for (scope, day), (_, line) in signals.items():
        if scope not in clocks:
            issue = "scope"
        elif (scope, day) not in quotes:
            issue = "missingToday" if (scope, day - 1) in quotes else "missingBoth"
        elif (scope, day - 1) not in quotes:
            issue = "missingPrevious"
        else:
            continue
        unknown[issue] += 1
        if review:
            issues[issue].append(line)

    thresholds = (5, 4, 1)
    match = {n: 0 for n in thresholds}
    extra = match.copy()
    complete = match.copy()
    drops = others = notices = misses = late = absent = 0
    for (scope, day), value in quotes.items():
        prev = quotes.get((scope, day - 1))
        if prev is None:
            continue
        drop = 100 * value <= 95 * prev
        drops += drop
        others += not drop
        signal = signals.get((scope, day))
        if signal is None:
            absent += drop
            if review and drop:
                issues["noSchedule"].append(positions[scope, day])
            continue
        notices += 1
        misses += not drop
        observed = datetime.combine(date.fromordinal(day), clocks[scope], UTC)
        announced, line = signal
        lead = (observed - announced).days
        late += drop and lead < 1
        if review:
            if not drop:
                issues["offTarget"].append(line)
            elif lead < 5:
                issues["shortLead"].append(line)
        for n in thresholds:
            if lead >= n:
                if drop:
                    match[n] += 1
                    covered = all((scope, day - j) in quotes for j in range(1, n + 1))
                    complete[n] += covered
                    if review and n == 5 and not covered:
                        issues["partialWindow"].append(line)
                else:
                    extra[n] += 1
    check(
        notices + sum(unknown.values()) == len(signals)
        and drops == match[1] + late + absent,
        "집계가 일치하지 않습니다.",
    )
    result = {
        "scopesObserved": len(clocks),
        "observations": len(quotes),
        "duplicateObservations": price_rows - len(quotes),
        "schedules": len(signals),
        "repeatedSchedules": calendar_rows - len(signals),
        "unknown": unknown,
        "pairs": drops + others,
        "missingPairsInSpan": sum(last - first for first, last in spans.values())
        - drops
        - others,
        "drops": drops,
        "offTarget": ratio(misses, notices),
        "noSchedule": absent,
        "lessThanOneDayOrLate": late,
        "leadDays": {
            str(n): {
                "coverage": ratio(match[n], drops),
                "extra": ratio(extra[n], others),
                "precision": ratio(match[n], match[n] + extra[n]),
                "observedWindow": ratio(complete[n], match[n]),
            }
            for n in thresholds
        },
    }
    if review:
        result["reviewRows"] = {
            key: sorted(lines)[:20] for key, lines in issues.items() if lines
        }
    return result


def display(metric):
    if not metric["total"]:
        return "해당 없음 (0/0)"
    return f"{metric['percent']:.2f}% ({metric['count']}/{metric['total']})"


def report(data):
    unknown = data["unknown"]
    lines = [
        f"배송 포함액 기준 · 연속 관측 {data['pairs']}쌍 중 5% 이상 인하 {data['drops']}건",
        f"조합별 첫 관측과 마지막 관측 사이에 가격을 비교할 수 없는 날짜 쌍 {data['missingPairsInSpan']}개",
        f"인하 중 예고 없음 {data['noSchedule']}건, 24시간 미만 또는 사후 기록 {data['lessThanOneDayOrLate']}건",
    ]
    for days, item in data["leadDays"].items():
        lines.append(
            f"{days}일 이상 앞선 예고 · 인하 중 사전 예고 {display(item['coverage'])}"
            f" · 비대상 중 예고 {display(item['extra'])}"
            f" · 확인한 예고 중 적중 {display(item['precision'])}"
            f" · 적중 중 직전 {days}일 모두 관측 {display(item['observedWindow'])}"
        )
    lines.extend(
        [
            f"시점 무관 · 확인한 일정 중 5% 인하 미달 {display(data['offTarget'])}",
            (
                f"미확인 일정 {sum(unknown.values())}건 · 매장·상품·구역 조합 없음 {unknown['scope']}건"
                f", 당일 누락 {unknown['missingToday']}건, 전날 누락 {unknown['missingPrevious']}건"
                f", 양일 누락 {unknown['missingBoth']}건"
            ),
            f"중복 통합 · 예고 {data['repeatedSchedules']}건, 관측 {data['duplicateObservations']}건",
            "미확인 일정은 적중률에서 제외했습니다. 고객 알림 발송이나 주문은 없습니다.",
        ]
    )
    if data.get("reviewRows"):
        lines.append("확인할 행 번호 · 헤더가 1행이며 항목별 첫 20건까지 표시합니다.")
        for key, refs in data["reviewRows"].items():
            lines.append(REVIEW[key] + " → " + ", ".join(map(str, refs)))
    return "\n".join(lines)


def self_test():
    signals = (CALENDAR + "\nDemo,X,63122,2024-02-25T09:00:00Z,2024-03-01\n").encode()
    quotes = (
        PRICES
        + "\nDemo,X,63122,2024-02-29T09:00:00Z,100000\nDemo,X,63122,2024-03-01T09:00:00Z,95000\n"
    ).encode()
    result = audit(signals, quotes)
    check(
        result["leadDays"]["5"]["coverage"] == ratio(1, 1)
        and result["leadDays"]["5"]["observedWindow"] == ratio(0, 1),
        "기본 대조 오류",
    )
    later = audit(signals.replace(b"00Z", b"01Z"), quotes)
    check(
        later["leadDays"]["5"]["coverage"] == ratio(0, 1)
        and later["leadDays"]["4"]["coverage"] == ratio(1, 1),
        "예고 시각 오류",
    )
    check(
        audit(signals, quotes.replace(b"95000", b"95001"))["offTarget"] == ratio(1, 1),
        "금액 오류",
    )
    check(
        audit(signals.replace(b"63122", b"04524"), quotes)["unknown"]["scope"] == 1,
        "범위 오류",
    )


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="사전 할인 예고와 날짜별 배송 포함액을 기기에서 대조합니다."
    )
    parser.add_argument("calendar", nargs="?", type=Path)
    parser.add_argument("observations", nargs="?", type=Path)
    parser.add_argument("--shop", help="확인할 한 매장의 코드")
    parser.add_argument("--json", action="store_true", help="결과를 JSON으로 출력")
    parser.add_argument(
        "--review",
        action="store_true",
        help="확인할 CSV 행 번호를 항목별 20개까지 추가",
    )
    parser.add_argument("--self-test", action="store_true", help="내장 예제로 점검")
    args = parser.parse_args(argv)
    try:
        if args.self_test:
            if (
                args.calendar
                or args.observations
                or args.shop is not None
                or args.review
            ):
                parser.error("--self-test는 파일과 매장 선택 없이 실행하세요.")
            self_test()
            print('{"ok":true}' if args.json else "내장 점검 통과")
        else:
            if not args.calendar or not args.observations:
                parser.error("예고 CSV와 관측 CSV를 지정하세요.")
            data = audit(
                read_file(args.calendar),
                read_file(args.observations),
                args.shop,
                review=args.review,
            )
            print(json.dumps(data, sort_keys=True) if args.json else report(data))
        return 0
    except (OSError, UnicodeError):
        print("입력 파일 경로와 UTF-8 인코딩을 확인하세요.", file=sys.stderr)
    except ValueError as error:
        print(error, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
