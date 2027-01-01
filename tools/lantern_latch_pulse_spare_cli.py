"""상품 10개의 가격표를 25회 재생해 추가 확인 일정을 비교합니다."""

import argparse
import json
import re
from importlib.resources import files
from pathlib import Path

from . import lantern_latch_pulse as p
from . import lantern_latch_pulse_local as local
from . import lantern_latch_pulse_spare as spare

BUDGETS = (1, 2, 4, 6, 8, 15)
MODEL = "spare-model.json"
MAX_BYTES = 16 * 1024 * 1024
CAUTION = (
    "이용자가 관심 상품과 알림에 명시적으로 동의한 경우만 가정합니다. "
    "다른 기기나 경로를 쓰려면 별도 동의가 필요합니다. "
    "확인 전에 끝난 기회도 전체와 누락 수에 포함하며 발견을 보장하지 않습니다. "
    "로컬 모의실험이며 개인 식별자를 저장하거나 알림을 발송하지 않습니다."
)
# Inclusive observed ranges, never the expiration dates of real offers.
INTERVALS = (
    ((6, 6), (10, 16), (20, 22)),
    ((6, 7), (10, 10)),
    ((8, 9), (13, 16), (23, 24)),
    ((10, 18), (21, 21)),
    ((11, 11), (14, 15)),
    ((12, 12), (19, 20)),
    ((12, 14), (22, 25)),
    ((12, 13), (19, 21)),
    ((16, 16), (18, 19)),
    (),
)


def examples():
    """A mixture of brief, sustained, concurrent and repeated entries."""
    for tick in range(1, 26):
        sheet = ["id,price,shipping,availability,observed_at"]
        at = f"2025-01-{tick:02}T09:00:00+09:00"
        for i, periods in enumerate(INTERVALS, 1):
            initial = 100000 + i * 1000
            active = any(start <= tick <= end for start, end in periods)
            total = initial * (94, 89, 80)[i % 3] // 100 if active else initial
            if i == 10 and tick == 9:
                total -= 1000  # A price drop with no new budget crossing.
            sheet.append(f"ITEM{i:02},{total - 3000} KRW,KR:::3000 KRW,in_stock,{at}")
        yield ("\n".join(sheet) + "\n").encode()


def load_model():
    """Archive and extracted kits carry their own frozen model."""
    code = Path(__file__)
    if not code.is_file() or code.with_name(MODEL).is_file():
        blob = files(__package__).joinpath(MODEL).read_bytes()
        return json.loads(blob, object_pairs_hook=p.f.unique)
    # Only a development checkout has a separate measured aggregate.
    from optional import lantern_latch_pulse_spare_field as field

    return field.read()["model"]


def catalogs(raws):
    rows = []
    last = size = 0
    for raw in raws:
        p.need(type(raw) is bytes and len(raw) <= p.importer.LIMIT)
        size += len(raw)
        p.need(len(rows) < 25 and size <= MAX_BYTES)
        at, prices, _, identity = local._read(raw)
        p.need(len(prices) == 10 and at > last)
        if not rows:
            keys, first = sorted(prices), identity
        p.need(sorted(prices) == keys and first == identity)
        rows.append(tuple(prices[k] for k in keys))
        last = at
    p.need(len(rows) == 25)
    caps = tuple(v * 95 // 100 for v in rows[0])
    p.need(all(caps))
    return rows, caps


def compare(raws, budget=4, blocked=(), model=None):
    from . import lantern_latch_pulse_spare_policy as policy

    p.need(type(budget) is int and budget in BUDGETS)
    p.need(type(blocked) in (tuple, list) and len(blocked) <= len(spare.OPTIONAL))
    p.need(all(type(t) is int and t in spare.OPTIONAL for t in blocked))
    p.need(len(set(blocked)) == len(blocked))
    unavailable = tuple(sorted(blocked))
    rows, caps = catalogs(raws)
    model = load_model() if model is None else model
    result = policy.compare(rows, caps, model, budget, unavailable)
    return {
        "observations": len(rows),
        "products": len(caps),
        "cap_percent": 95,
        "primary": list(spare.PRIMARY),
        "budget": budget,
        "blocked": list(unavailable),
        **result,
        "opt_in_required": True,
        "may_display": False,
        "sent": False,
    }


def demo(budget=4, blocked=(), model=None):
    return compare(examples(), budget, blocked, model)


def exports(paths):
    for path in paths:
        p.need(path.is_file())
        with path.open("rb") as book:
            yield book.read(p.importer.LIMIT + 1)


def unavailable(value):
    if value is None:
        return ()
    p.need(re.fullmatch(r"[1-9][0-9]?(?:,[1-9][0-9]?){0,14}", value))
    return tuple(map(int, value.split(",")))


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # Do not echo invalid arguments, local paths or seller data.
        self.exit(
            2,
            "실행을 보류했습니다. --help에서 가격표 수와 순서, 한도, 추가 확인 번호를 확인하세요.\n",
        )


def main():
    parser = _Parser(description=__doc__, epilog=CAUTION, allow_abbrev=False)
    cmds = parser.add_subparsers(required=True, dest="command")
    sample = cmds.add_parser(
        "demo", help="합성 예제로 비교", epilog=CAUTION, allow_abbrev=False
    )
    run = cmds.add_parser(
        "compare",
        help="내 CSV 또는 TSV 가격표로 비교",
        epilog=CAUTION,
        allow_abbrev=False,
    )
    for cmd in (sample, run):
        cmd.add_argument(
            "--budget",
            choices=tuple(map(str, BUDGETS)),
            default="4",
            help="시도할 수 있는 추가 확인 횟수 (기본 4회)",
        )
        cmd.add_argument(
            "--blocked",
            metavar="8,12",
            help="추가 확인에 실패할 관측 번호를 쉼표로 구분",
        )
    run.add_argument(
        "files", type=Path, nargs="+", help="오래된 순서의 전체 가격표 25개"
    )
    args = parser.parse_args()
    try:
        if args.command == "compare":
            p.need(len(args.files) == 25)
        raws = examples() if args.command == "demo" else exports(args.files)
        result = compare(raws, int(args.budget), unavailable(args.blocked))
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (
        KeyError,
        IndexError,
        ValueError,
        TypeError,
        OverflowError,
        RecursionError,
        ImportError,
        OSError,
    ):
        parser.error("invalid")


if __name__ == "__main__":
    main()
