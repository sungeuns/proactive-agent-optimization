"""Offline merchant preflight. One projected limit-only update, no publication."""

import argparse
import csv
import re
import sys
import time
from datetime import datetime
from pathlib import Path

if __package__:
    from . import lantern_rescue as timer
else:  # The extracted offline kit can run with python3 -I.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_rescue as timer


CURRENT = "shop,ID,post_status,discount_type,limit_usage_to_x_items,expires_at"
CHANGE = "shop,ID,status,operation,limit_usage_to_x_items,scheduled_at"
APPROVAL = "shop,ID,approved,old_limit,new_limit,scheduled_at,revisit_at,expires_at"
LIMIT = "limit_usage_to_x_items"
INSTANT = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:Z|[+-](?:(?:0[0-9]|1[0-3]):[0-5][0-9]|14:00))"
)


class Hold(Exception):
    """No approved upcoming expansion. Do not emit or reuse a prior line."""


def row(path, columns):
    """Read only one narrow local projection. Reject extra columns and records."""
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError
    with path.open("rb") as stream:
        data = stream.read(4097)
    if len(data) > 4096:
        raise ValueError
    text = data.decode("utf-8-sig")
    if not re.fullmatch(r"[ -~]+\r?\n[ -~]+(?:\r?\n)?", text):
        raise ValueError
    head, values = csv.reader(text.splitlines(), strict=True)
    if head != columns.split(","):
        raise ValueError
    return dict(zip(head, values, strict=True))


def number(value):
    if not re.fullmatch(r"[1-9][0-9]{0,18}", value) or int(value) >= 2**63:
        raise ValueError
    return int(value)


def target(value):
    # Seller-verified label only. Raw 0, null and blanks are never inferred.
    return None if value == "unlimited" else number(value)


def millis(value):
    if not INSTANT.fullmatch(value) or value.endswith("-00:00"):
        raise ValueError
    date = datetime.fromisoformat(value.replace("Z", "+00:00"))
    ms = int(date.timestamp()) * 1000
    if not timer.integer(ms):
        raise ValueError
    return ms


def advice(current, change, approval, *, now=None, fmt="html"):
    """Compare three trusted local projections. An explicit now is for replay."""
    if fmt not in ("html", "json"):
        raise ValueError
    source = row(current, CURRENT)
    job = row(change, CHANGE)
    grant = row(approval, APPROVAL)
    for item in (source, job, grant):
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", item["shop"]):
            raise ValueError
        number(item["ID"])
    if not all(source[k] == job[k] == grant[k] for k in ("shop", "ID")):
        raise Hold("매장과 쿠폰이 일치하지 않습니다.")
    if grant["approved"] != "yes":
        raise Hold("판매자의 공개 승인을 확인하세요.")
    if source["post_status"] != "publish" or source["discount_type"] != "fixed_product":
        raise Hold("게시 중인 상품별 정액 쿠폰만 지원합니다.")
    if job["status"] != "scheduled" or job["operation"] != "limit_only":
        raise Hold("할인 개수만 갱신하는 유효한 예약을 확인하세요.")
    old, new = number(source[LIMIT]), target(job[LIMIT])
    if (old, new) != (number(grant["old_limit"]), target(grant["new_limit"])):
        raise Hold("변경 전후 개수가 승인한 값과 다릅니다.")
    if new is not None and new <= old:
        raise Hold("할인 개수가 늘지 않습니다.")
    start, end = millis(job["scheduled_at"]), millis(source["expires_at"])
    if (start, end) != (millis(grant["scheduled_at"]), millis(grant["expires_at"])):
        raise Hold("예약 또는 만료 시각이 승인한 값과 다릅니다.")
    revisit = millis(grant["revisit_at"])
    clock = time.time_ns() // 1_000_000 if now is None else millis(now)
    if not clock < start <= revisit <= end - 600:
        raise Hold("현재·예약·재확인·만료 시각의 순서와 남은 시간을 확인하세요.")
    return timer.HTML.format(at=revisit) if fmt == "html" else timer.JSON % revisit


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # Never echo raw arguments, file names or source rows in diagnostics.
        self.exit(2, "입력 형식을 확인하세요. 사용법은 --help를 참고하세요.\n")


def main(argv=None):
    parser = Parser(
        prog="lantern_rescue_merchant.py",
        description="쿠폰 할인 개수 확대 예약을 대조하고 재확인 안내 한 줄을 만듭니다.",
        allow_abbrev=False,
    )
    parser.add_argument("current", help="현재 쿠폰 CSV")
    parser.add_argument("change", help="한도 변경 예약 CSV")
    parser.add_argument("approval", help="판매자 승인 CSV")
    parser.add_argument("--format", action="append", choices=("html", "json"))
    parser.add_argument(
        "--now", action="append", help="재현용 기준 시각, UTC 또는 시차 필수"
    )
    args = parser.parse_args(argv)
    if any(len(values or []) > 1 for values in (args.format, args.now)):
        parser.error("duplicate")
    try:
        line = advice(
            args.current,
            args.change,
            args.approval,
            fmt=(args.format or ["html"])[0],
            now=(args.now or [None])[0],
        )
    except Hold as reason:
        print("보류합니다.", reason, file=sys.stderr)
        return 1
    except (ValueError, OSError, OverflowError, csv.Error):
        print("입력 파일, 열 구성, 개수와 시간대 표기를 확인하세요.", file=sys.stderr)
        return 2
    sys.stdout.buffer.write((line + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
