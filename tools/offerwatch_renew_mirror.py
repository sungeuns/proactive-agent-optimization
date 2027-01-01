"""Render a local seller price snapshot or an ordered journal. No network access."""

import argparse
import csv
import io
import json
import re
import sys
from pathlib import Path

HEADER = ("revision", "rows", "sku", "total_krw", "until_ms", "available")
MAX_BYTES = 1_048_576
MAX_ROWS = 10_000
MAX_TIME = 253_402_300_799_999
SKU = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}")
HEAD = '<!doctype html><html lang="ko"><meta charset="utf-8"><title>매장 demo</title><h1>매장 demo</h1>'


def sample():
    rows = [",".join(HEADER)]
    rows.extend(f"1,12,RP-{n:02},100000,0,1" for n in range(1, 13))
    rows.extend(("2,1,RP-02,105000,0,1", "3,1,RP-02,100000,1798627781000,1"))
    return ("\n".join(rows) + "\n").encode("ascii")


def number(raw, minimum, maximum, field):
    if (
        not re.fullmatch(r"0|[1-9][0-9]{0,14}", raw)
        or not minimum <= int(raw) <= maximum
    ):
        raise ValueError(f"{field} 정수 범위를 확인하세요.")
    return int(raw)


def records(raw):
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("비어 있거나 1 MiB를 넘는 입력입니다.")
    try:
        data = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("UTF-8 CSV만 읽을 수 있습니다.") from None
    try:
        src = csv.reader(io.StringIO(data, newline=""), strict=True)
        if tuple(next(src, ())) != HEADER:
            raise ValueError("예시 CSV와 같은 열 이름과 순서가 필요합니다.")
        groups = []
        count = 0
        for line, fields in enumerate(src, 2):
            if line > MAX_ROWS + 1:
                raise ValueError("가격 행은 최대 10,000개입니다.")
            if len(fields) != len(HEADER):
                raise ValueError(f"{line}행의 열 수를 확인하세요.")
            rev = number(fields[0], 1, MAX_ROWS, "revision")
            size = number(fields[1], 1, MAX_ROWS, "rows")
            sku = fields[2]
            if not SKU.fullmatch(sku):
                raise ValueError(f"{line}행의 상품 코드를 확인하세요.")
            if rev == len(groups) + 1:
                if groups and len(groups[-1]) != count:
                    raise ValueError(f"{rev - 1}차 가격표가 불완전합니다.")
                groups.append({})
                count = size
            elif rev != len(groups):
                raise ValueError(f"{line}행 앞에서 순번이 빠졌거나 뒤바뀌었습니다.")
            if count != size or len(groups[-1]) >= size or sku in groups[-1]:
                raise ValueError(f"{line}행의 행 수 또는 중복 상품을 확인하세요.")
            if rev > 1 and sku not in groups[0]:
                raise ValueError(f"{line}행의 상품은 최초 가격표에 없습니다.")
            groups[-1][sku] = {
                "sku": sku,
                "price": number(fields[3], 1, 999_999_999, "total_krw"),
                "until": number(fields[4], 0, MAX_TIME, "until_ms"),
                "available": bool(number(fields[5], 0, 1, "available")),
            }
        if not groups or len(groups[-1]) != count:
            raise ValueError("마지막 가격표의 행이 부족합니다.")
        return groups
    except csv.Error:
        raise ValueError("CSV 따옴표와 필드 길이를 확인하세요.") from None


def _page(base, revision, changes):
    return {
        "shop": "demo",
        "base": base,
        "revision": revision,
        "products": [changes[sku] for sku in sorted(changes)],
    }


def _section(page):
    lead = f"<p>기준 {page['base']} · 순번 {page['revision']}</p>"
    rows = []
    for item in page["products"]:
        status = "판매 가능" if item["available"] else "품절"
        rows.append(
            "<p>{sku} · {price}원 · 마감 {until}ms · {status}</p>".format(
                **item, status=status
            )
        )
    return "<section>" + lead + "".join(rows) + "</section>"


def publish(raw, fmt="json", *, since=None, expect=None):
    """None starts fresh at the latest confirmed snapshot. Zero replays the archive."""
    if fmt not in ("html", "json"):
        raise ValueError("html 또는 json을 선택하세요.")
    groups = records(raw)
    last = len(groups)
    if expect is not None and (type(expect) is not int or expect != last):
        raise ValueError("마지막 순번이 예상값과 다릅니다.")
    if since is None:
        current = {}
        for group in groups:
            current.update(group)
        pages = [_page(0, last, current)]
    else:
        if type(since) is not int or not 0 <= since <= last:
            raise ValueError("요청한 기준 순번을 확인할 수 없습니다.")
        if since == last:
            return b""
        pages = [_page(i, i + 1, groups[i]) for i in range(since, last)]
    if fmt == "json":
        return json.dumps(pages, ensure_ascii=False, separators=(",", ":")).encode()
    return (HEAD + "".join(map(_section, pages)) + "</html>").encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "input", nargs="?", help="CSV path or - for stdin. Omit for synthetic data."
    )
    parser.add_argument(
        "--sample-csv", action="store_true", help="Export synthetic CSV."
    )
    parser.add_argument("--format", choices=("html", "json"), default="json")
    parser.add_argument(
        "--since", type=int, help="Last confirmed revision. Omit for a fresh baseline."
    )
    parser.add_argument(
        "--expect", type=int, help="Require this final source revision."
    )
    parser.add_argument(
        "--output", type=Path, help="New file only. Defaults to stdout."
    )
    args = parser.parse_args()
    if args.sample_csv and any(
        x is not None for x in (args.since, args.expect, args.input)
    ):
        parser.error("예시 내보내기는 실제 입력이나 순번 지정과 함께 쓸 수 없습니다.")
    try:
        if args.sample_csv:
            result = sample()
        else:
            if args.input is None:
                raw = sample()
            elif args.input == "-":
                raw = sys.stdin.buffer.read(MAX_BYTES + 1)
            else:
                with Path(args.input).open("rb") as stream:
                    raw = stream.read(MAX_BYTES + 1)
            result = publish(raw, args.format, since=args.since, expect=args.expect)
        if args.output is None:
            sys.stdout.buffer.write(result)
        else:
            with args.output.open("xb") as out:
                out.write(result)
    except ValueError as exc:
        parser.error(str(exc))
    except FileExistsError:
        parser.error("출력 파일이 이미 있습니다. 새 파일 이름을 선택하세요.")
    except OSError:
        parser.error("로컬 파일을 열거나 쓸 수 없습니다.")


if __name__ == "__main__":
    main()
