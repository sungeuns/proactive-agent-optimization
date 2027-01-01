"""Offline schedule comparison for a single anonymous block of public KRW totals."""

import argparse
import json
import re
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

streamer = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("stream.py"))))
fg = streamer.fg
require = fg.require
HEADER = "seq,at,sku,unit,shipping,fee,stock,held"
LIMIT = 8 * 1024 * 1024


def read(raw, deadline):
    require(
        type(raw) is bytes
        and 0 < len(raw) <= LIMIT
        and b"\r" not in raw.replace(b"\r\n", b"\n")
    )
    head, *lines = raw.decode("ascii").splitlines()
    require(head == HEADER and lines)
    ledger = []
    for line in lines:
        sid, t, code, *parts = line.split(",")
        require(
            len(parts) == 5
            and all(re.fullmatch(r"0|[1-9][0-9]{0,14}", s) for s in [sid, t, *parts])
        )
        edition, at = fg.number(int(sid)), fg.number(int(t))
        unit, ship, fee, stock, held = map(int, parts)
        require(
            0 < unit <= unit + ship + fee <= 3000000000 and held <= stock <= 3000000000
        )
        if not ledger or edition != ledger[-1][0]:
            require(
                len(ledger) < 10000
                and (
                    not ledger or (edition == ledger[-1][0] + 1 and at > ledger[-1][1])
                )
            )
            ledger.append((edition, at, {}))
        last = ledger[-1][2]
        require(at == ledger[-1][1] and len(last) < 64 and fg.label(code) not in last)
        last[code] = unit + ship + fee if stock > held else None
    require(len(ledger) >= 2)
    codes = tuple(ledger[0][2])
    market = fg.Market("local", "Z", "G", codes, ledger[-1][1] + deadline)
    require(all(tuple(values) == codes for _, _, values in ledger))
    return [fg.Quote(market, k, t, tuple(values.values())) for k, t, values in ledger]


def compare(raw, *, poll=60, deadline=60, heartbeat=120, headers=24, schedule=False):
    require(
        all(
            type(i) is int and 1 <= i <= 86400
            for i in (poll, deadline, heartbeat, headers)
        )
    )
    require(type(schedule) is bool)
    seq = read(raw, 1000 * deadline)
    start = seq[0].at
    stop = seq[-1].market.until
    step = poll * 1000
    # The first registration includes the common setup, later GETs pay headers.
    missed = 0
    payload = 384
    aligned = 384
    prev = None
    pings = 0
    for i, q in enumerate(seq):
        boundary = seq[i + 1].at if i + 1 < len(seq) else stop
        pings += (boundary - q.at - 1) // (heartbeat * 1000)
        aligned += len(fg.payload(q, seq[i - 1] if i else None)) + headers * int(i > 0)
        tick = start + ((q.at - start + step - 1) // step) * step
        if tick < boundary:
            payload += len(fg.payload(q, prev))
            prev = q
        if tick >= min(boundary, q.at + 1000 * deadline):
            missed += 1
    ticks = (stop - 1 - start) // step + 1
    totals = {"poll": payload + (ticks - 1) * headers, "scheduled": aligned}
    for mode in streamer.MODES:
        totals[mode] = (
            384
            + sum(map(len, streamer.stream(seq, mode)))
            + pings * len(streamer.cast.PING)
        )
    allowed = [
        k
        for k in totals
        if (k != "poll" or not missed) and (k != "scheduled" or schedule)
    ]
    return {
        "editions": len(seq),
        "items": len(seq[0].totals),
        "polls": ticks,
        "pollMissed": missed,
        "idleSignals": pings,
        "declaredSchedule": schedule,
        "estimatedBytes": totals,
        "smallestTimely": min(allowed, key=totals.get),
    }


def main():
    parser = argparse.ArgumentParser(
        description="기한 내 모든 가격판을 관측하는 방식별 전송량 추정"
    )
    for name, default in (
        ("poll", 60),
        ("deadline", 60),
        ("heartbeat", 120),
        ("headers", 24),
    ):
        parser.add_argument("--" + name, type=int, default=default)
    parser.add_argument(
        "--schedule",
        action="store_true",
        help="모든 발행 시각을 미리 알 수 있을 때만 사용",
    )
    args = parser.parse_args()
    try:
        result = compare(sys.stdin.buffer.read(LIMIT + 1), **vars(args))
    except ValueError:
        parser.exit(2, "공개 가격표 형식, 순서, 값 또는 비교 조건을 확인하세요.\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
