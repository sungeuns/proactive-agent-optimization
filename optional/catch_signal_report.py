"""Render and check every experimental table from the two audited hours."""

import argparse
from collections import Counter
from datetime import datetime, timezone

from . import catch_signal_portal as portal
from .lantern_latch_pulse_http import ROOT, need

REPORT = ROOT / "research/catch-signal.ko.md"
LABEL = {
    "cold": "직접 조회",
    "poll": "번호 조회",
    "event": "기본 구독",
    "echo": "반복 구독",
}
CONDITION = {"1": "1대", "10": "10대", "one": "기본", "ready": "준비"}
LAGS = (0, 50, 100, 200, 400, 800, 1200)


def label(name):
    method, case = name.split("-")
    return LABEL[method] + " " + CONDITION[case]


def table(header, rows):
    def line(row):
        need(len(row) == len(header))
        return "| " + " | ".join(str(x) for x in row) + " |"

    return "\n".join(
        [
            line(header),
            line(["---"] + ["---:"] * (len(header) - 1)),
            *(line(row) for row in rows),
        ]
    )


def number(value):
    if value is None:
        return "—"
    return f"{value:,}"


def limit(check):
    if not check["match"]:
        return "표시 기준 미달"
    return (
        "100배 통과"
        if check["hundred"]
        else "10배 통과"
        if check["ten"]
        else "비용 기준 미달"
    )


def describe(improved):
    source = portal.audit.read(improved)
    data = portal.summaries(source, improved)
    orders = portal.ORDERS
    keys = orders["ready"] if improved else orders["solo"] + orders["ten"]
    groups = data["groups"]
    checks = data["checks"]
    need(set(groups) == set(keys))
    summary, faults, costs, lag, targets = [], [], [], [], []
    totals = Counter()
    for key in keys:
        g = groups[key]
        title = label(key)
        values = [x for row in g["runs"] for x in row]
        totals.update(
            {
                k: g[k]
                for k in (
                    "timely",
                    "opportunities",
                    "samples",
                    "unknown",
                    "recovered",
                    "shown",
                    "wrong",
                    "duplicates",
                    "unsafe",
                    "coverage",
                    "bytes",
                    "bad",
                    "errors",
                )
            }
        )
        totals["devices"] += len(g["runs"][0])
        summary.append(
            [
                title,
                f"{g['timely']}/{g['opportunities']}",
                number(g["bytes"]),
                number(g["sync"]),
                number(g["busy"]),
                number(g["median_ms"]),
                number(g["p95_ms"]),
                number(g["strict_clear"]),
            ]
        )
        before = sum(x["status"] == "too_late" and not x["timely"] for x in values)
        after = sum(x["status"] == "late" and not x["timely"] for x in values)
        faults.append(
            [
                title,
                *[g["counts"][i] for i in (3, 7, 11)],
                before,
                after,
                len(values) - g["timely"] - before - after,
                number(g["bad"]),
                f"{g['unconfirmed_min']}~{g['unconfirmed_max']}",
            ]
        )
        costs.append(
            [
                title,
                number(g["connections"]),
                g["peak"],
                number(g["frames"]),
                number(g["revision"]),
                number(g["check"]),
                f"{g['cpu_us'] / 1000:,.1f}",
                f"{g['client_us'] / 1000:,.1f}",
                f"{g.get('prepare_us', 0) / 1000:,.2f}",
                number(g.get("compressed_max", 0)),
            ]
        )
        counts = [sum(x["boundary"] > d for x in values) for d in LAGS]
        need(counts[0] == g["timely"] and counts == sorted(counts, reverse=True))
        lag.append(
            [
                title,
                *counts,
                min((x["boundary"] for x in values if x["timely"]), default="—"),
            ]
        )
        if key in checks:
            for test, group in (
                ("최고 표시 대조군", checks),
                ("같은 준비 조건", data["matched"]),
            ):
                if key not in group:
                    continue
                result = group[key]
                targets.append(
                    [
                        title + " · " + test,
                        result["best_count"],
                        number(result["best_bytes"]),
                        f"{result['best_bytes'] / g['bytes']:.3f}",
                        f"{result['best_bytes'] // 10:,}",
                        f"{result['best_bytes'] // 100:,}",
                        limit(result),
                    ]
                )
    stamp = datetime.fromtimestamp(source["start"] // 1000, timezone.utc).strftime(
        "%H시 %M분 %S초"
    )
    log = portal.audit.staged.FILE if improved else portal.audit.run.FILE
    return {
        "results": table(
            [
                "방식",
                "기한 내 표시",
                "양방향 TLS B",
                "Sync",
                "503",
                "첫 화면 중앙값 ms",
                "첫 화면 p95 ms",
                "미판독 없는 통과",
            ],
            summary,
        ),
        "faults": table(
            [
                "방식",
                "4회차",
                "8회차",
                "12회차",
                "선점 지연",
                "검산 지연",
                "다른 미달",
                "400",
                "미확인 범위",
            ],
            faults,
        ),
        "cost": table(
            [
                "방식",
                "연결",
                "최대 동시",
                "SSE 번호",
                "번호 GET",
                "검산 요청",
                "서버 CPU ms",
                "비서 CPU ms",
                "응답 준비 CPU ms",
                "최대 압축 B",
            ],
            costs,
        ),
        "goals": table(
            [
                "비교",
                "비교 기준 표시",
                "기준 B",
                "기준 ÷ 구독",
                "10배 예산 B",
                "100배 예산 B",
                "결과",
            ],
            targets,
        ),
        "lag": table(["방식", *[f"{d}ms" for d in LAGS], "첫 미달 ms"], lag),
        "record": (
            f"UTC {stamp} 시작. 기기 {totals['devices']}대의 {totals['opportunities']}건 중 "
            f"{totals['timely']}건 통과. 최종 이력을 받은 기기는 {totals['recovered']}대였다. "
            f"화면 표본 {totals['samples']:,}개, 판독 불명 {totals['unknown']}개, "
            f"다른 금액 표본 {totals['wrong']}개, 중복 {totals['duplicates']}건, "
            f"기한 내 소거를 확인하지 못한 표시 {totals['unsafe']}건이었다. "
            f"최대 표본 간격은 {max(g['gap_ms'] for g in groups.values())}ms였다. "
            f"양방향 TLS 합계 {totals['bytes']:,} B, 공개 이력 {len(source['journal'].encode()):,} B, "
            f"상태 신호 발행 스레드 CPU {source['pulses']['cpu_us'] / 1000:,.2f}ms. "
            f"[측정 기록](../results/measured/{log.name})은 {log.stat().st_size:,} B다."
        ),
    }


def render(text):
    for prefix, ready in (("initial", False), ("staged", True)):
        for key, value in describe(ready).items():
            left = f"<!-- {prefix}-{key} -->"
            right = f"<!-- /{prefix}-{key} -->"
            need(text.count(left) == text.count(right) == 1)
            start, tail = text.split(left)
            _, end = tail.split(right)
            text = start + left + "\n\n" + value + "\n\n" + right + end
    return text


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true")
    original = REPORT.read_text()
    updated = render(original)
    if parser.parse_args().refresh and original != updated:
        need(REPORT.resolve() == REPORT)
        REPORT.write_text(updated)
    need(REPORT.read_text() == updated)
    print("Signal tables match both recorded studies")
