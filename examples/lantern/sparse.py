"""Generate two local merchant change lists and run a private reader over each."""

import argparse
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.lantern_sparse import Publisher, choose, load, save
from tools.lantern_sparse_batch import reconcile, snapshot


def read(path):
    with path.open("rb") as stream:
        return stream.read(120001).decode("utf-8")


def run(old, new, observed, watch, capacity, stamp):
    if watch not in snapshot(old):
        raise ValueError("Unknown local watch")
    first = Publisher("demo", "one", capacity).issue(stamp - 1)
    events, rebuilt, repaired = reconcile(
        old, new, observed, baseline=first, at=stamp, capacity=capacity
    )
    print("매장 원본과 비교해 보완한 공개 변경", len(repaired), "건")
    for label, card in (("저장 이벤트", events), ("원본 대조", rebuilt)):
        print(label)
        for fmt in ("html", "json"):
            body = card.render(fmt)
            print(body)
            with closing(sqlite3.connect(":memory:")) as db:
                save(db, "local", None, first)
                decision = choose(
                    "range",
                    watch,
                    load(db, "local"),
                    body,
                    fmt,
                    now=stamp,
                    permitted=True,
                )
                print("현재 카트 확인 필요" if decision.check else "추가 조회 생략")
    print(
        "모의 시각으로 확인했습니다. 문서를 인터넷에 게시하거나 알림을 보내지 않았습니다."
    )


if __name__ == "__main__":
    base = Path(__file__).resolve().parent
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--before", type=Path, default=base / "sparse-before.csv")
    cli.add_argument("--after", type=Path, default=base / "sparse-after.csv")
    cli.add_argument(
        "--observed",
        default="lamp",
        help="Comma-separated public event aliases, in order, or empty",
    )
    cli.add_argument("--watch", default="tea")
    cli.add_argument("--capacity", type=int, default=2)
    args = cli.parse_args()
    try:
        run(
            read(args.before),
            read(args.after),
            args.observed.split(",") if args.observed else [],
            args.watch,
            args.capacity,
            1798400000000,
        )
    except (OSError, ValueError):
        cli.error("공개 목록, 허용 항목, 행사 별칭과 보관 수를 확인하세요.")
