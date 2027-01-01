"""Run a local shop's synthetic price limit through four message patterns."""

import io
import re

from tools.offerwatch_catch import crossing, label, need, number, price
from tools.offerwatch_catch_second import parse

LIMIT = 8 * 1024 * 1024


def decimal(s):
    need(re.fullmatch(r"0|[1-9][0-9]{0,11}", s))
    return int(s)


class LedgerError(ValueError):
    """A recoverable input error without the supplied data."""


def ledger(raw):
    need(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    text = raw.decode("utf-8-sig")
    entries = io.StringIO(text, newline=None)
    if next(entries, "").removesuffix("\n") != "hour,sku,total":
        raise LedgerError("CSV 1행에 hour,sku,total을 입력하세요.")
    names = {}
    board = {}
    blank = set()
    for i, line in enumerate(entries, 2):
        try:
            need(len(line) <= 80)
            h, sku, value = line.removesuffix("\n").split(",")
            t = decimal(h)
            number(t, 0, 167)
            current = board.setdefault(t, {})
            need(t not in blank)
            if not sku and not value:
                need(not current)
                blank.add(t)
                continue
            label(sku)
            need(names.setdefault(sku.lower(), sku) == sku)
            need(len(names) <= 2000 and sku not in current)
            amount = decimal(value)
            price(amount)
            current[sku] = amount
        except ValueError:
            raise LedgerError(
                f"CSV {i}행의 시각, 상품 코드, 중복과 금액을 확인하세요. 금액에 쉼표를 빼세요."
            ) from None
    if not names or not 4 <= len(board) <= 168 or max(board) != len(board) - 1:
        raise LedgerError(
            "상품을 하나 이상 넣고 0부터 4~168시간을 연속으로 작성하세요. 관측이 빈 시각은 시간,, 으로 남기세요."
        )
    return [board[i] for i in range(len(board))], len(names)


def evaluate(raw, cap, off, offer, details=None):
    price(cap)
    boards, count = ledger(raw)
    need(type(off) is list and len(off) == len(set(off)))
    for t in off:
        number(t, 2, len(boards) - 1)
    missing = set(off)
    result = {
        "hours": len(boards),
        "products": count,
        "eligible": 0,
        "missed_ticks": sorted(missing),
        "sent": False,
    }
    modes = ("instant", "bundle", "repeat", "twice")
    spent = {key: {"packets": 0, "bytes": 0, "rows": 0, "valid": 0} for key in modes}
    seen = {key: {} for key in modes}
    active = {}
    target = 0
    reachable = set()
    for t in range(2, len(boards)):
        board = boards[t]
        old = boards[t - 1]
        active = {
            sku: entry for sku, entry in active.items() if 0 < board.get(sku, 0) <= cap
        }
        for sku, total in board.items():
            if old.get(sku, 0) > cap >= total:
                active[sku] = t
                target += 1
                if details is not None:
                    details[sku, t] = {"total": total}
        if t not in missing:
            reachable.update(active.items())
            if details is not None:
                for item in active.items():
                    details[item].setdefault("first", t)
        for mode in modes:
            depth = 3 if mode == "twice" else 2
            packet = offer("Store", t, boards[max(1, t - depth) : t + 1], mode)
            if not packet:
                continue
            rows = parse(packet, "Store", t)
            tab = spent[mode]
            tab["packets"] += 1
            tab["rows"] += len(rows)
            tab["bytes"] += len(packet)
            if t in missing:
                continue
            for sku, series in rows.items():
                hit = crossing(series, t, cap, seen[mode].get(sku, 1))
                if hit:
                    need(hit == (active.get(sku), board[sku]))
                    seen[mode][sku] = hit[0]
                    tab["valid"] += 1
                    if details is not None:
                        details[sku, hit[0]][mode] = t
                        details[sku, hit[0]]["checkedTotal"] = hit[1]
    need(spent["instant"]["packets"] == spent["bundle"]["packets"])
    need(
        spent["instant"]["valid"]
        <= spent["bundle"]["valid"]
        <= spent["repeat"]["valid"]
        <= spent["twice"]["valid"]
        <= len(reachable)
        <= target
    )
    result["eligible"] = target
    result["reachable"] = len(reachable)
    if details is not None:
        for (sku, entry), info in details.items():
            if "first" in info:
                continue
            for end in range(entry + 1, len(boards)):
                if sku not in boards[end]:
                    info["reason"] = f"{end}시부터 가격 확인 불가"
                    break
                if boards[end][sku] > cap:
                    info["reason"] = f"{end}시에 한도 초과"
                    break
            else:
                info["reason"] = "기록 종료까지 연결되지 않음"
    return result | spent


def explain(raw, cap, off, offer):
    details = {}
    result = evaluate(raw, cap, off, offer, details)
    names = {
        "instant": "즉시",
        "bundle": "동봉",
        "repeat": "한 번 더",
        "twice": "두 번 더",
    }
    lines = [
        f"할인 {result['eligible']}건 중 연결될 때까지 이어진 기회 {result['reachable']}건"
    ]
    for key, title in names.items():
        costs = result[key]
        lines.append(
            f"{title} · 확인 {costs['valid']}건 · 발행 {costs['packets']}회 · 본문 {costs['bytes']:,}바이트"
        )
    if result["twice"]["valid"]:
        best = min(
            names,
            key=lambda k: (
                -result[k]["valid"],
                result[k]["packets"],
                result[k]["bytes"],
            ),
        )
        lines.append(
            f"이 기록에서 먼저 시험할 방식은 {names[best]}입니다. 확인 건수, 발행 횟수, 본문 크기 순으로 비교했습니다."
        )
    if result["reachable"] < result["eligible"]:
        lines.append(
            "할인 중에 한 번도 연결되지 않은 기회는 같은 경로로 복구할 수 없습니다."
        )
    for (sku, entry), info in sorted(details.items(), key=lambda x: (x[0][1], x[0][0])):
        prefix = f"{sku} · {entry}시 진입 · {info['total']:,}원"
        if "reason" in info:
            lines.append(f"{prefix} · 재연결 전까지 확인 불가 · {info['reason']}")
            continue
        checks = [
            f"{name} {info[k]}시" if k in info else f"{name} 누락"
            for k, name in names.items()
        ]
        if "checkedTotal" in info:
            prefix += f" · 확인가 {info['checkedTotal']:,}원"
        lines.append(prefix + " · " + " / ".join(checks))
        if "twice" not in info:
            lines.append(
                f"  {info['first']}시 복귀 때 두 번의 추가 발행이 이미 끝났습니다."
            )
        elif "bundle" not in info and "repeat" in info:
            lines.append("  다음 시각 매장에 새 하락이 없어 동봉할 기회가 없었습니다.")
        elif "repeat" not in info:
            lines.append("  첫 두 신호를 놓쳤고 세 번째 신호에서 확인했습니다.")
    return "\n".join(lines) + "\n"
