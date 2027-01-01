"""Compare a manifest of locally saved single-product pages. No external requests."""

import argparse
import json
import os
import re
import runpy
import stat
from pathlib import Path

if __package__:
    from .offerwatch_renew_clock_page import MAX_BYTES, inspect_page, unique
else:
    here = Path(__file__).resolve()
    name = "page.py" if here.name == "batch.py" else "offerwatch_renew_clock_page.py"
    module = runpy.run_path(str(here.with_name(name)))
    MAX_BYTES, inspect_page, unique = (
        module[k] for k in ("MAX_BYTES", "inspect_page", "unique")
    )

MANIFEST_LIMIT = 1024 * 1024
TOTAL_LIMIT = 64 * 1024 * 1024
# The single-page checker deliberately returns a localized diagnostic. Only
# recognize the known first sentence(s), never return an unrecognized message.
PREFIXES = {
    "only_offer": "가격 일치. Offer에만 정확한 마감이 있습니다.",
    "only_html": "가격 일치. HTML에만 정확한 마감이 있습니다.",
    "missing": "가격 일치. 양쪽 모두 정확한 마감이 없습니다.",
    "mismatch": "가격 일치. 마감이 다릅니다.",
    "aligned": "가격과 마감 일치.",
    "price_mismatch": "가격이 다릅니다.",
}
ERROR = "목록 형식과 파일 경로, 링크 및 용량을 확인하세요."


def require(ok):
    if not ok:
        raise ValueError(ERROR)


def read_local(path, limit):
    # Check before opening (devices, pipes), then check the open descriptor too.
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= limit)
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_BINARY", 0)
    )
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        require(os.path.samestat(info, opened) and opened.st_nlink == 1)
        data = stream.read(limit + 1)
        require(len(data) == info.st_size)
        return data


def validate(row):
    require(type(row) is dict and row.keys() == {"sku", "file"})
    sku, name = row["sku"], row["file"]
    require(
        isinstance(sku, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", sku)
    )
    require(
        isinstance(name, str)
        and re.fullmatch(
            r"[a-z0-9][a-z0-9_.-]{0,175}\.html?", name, re.IGNORECASE | re.ASCII
        )
    )
    require(
        ".." not in name
        and not re.fullmatch(
            r"CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]", name.partition(".")[0].upper()
        )
    )


def classify(data, sku):
    try:
        verdict = inspect_page(data.decode("utf-8-sig"), sku)
    except (ValueError, OverflowError, RecursionError):
        return "unsupported"
    return next(
        (key for key, start in PREFIXES.items() if verdict.startswith(start)),
        "unsupported",
    )


def audit(manifest, summary=False):
    path = Path(manifest).absolute()
    require(path.resolve(strict=True) == path)
    payload = read_local(path, MANIFEST_LIMIT)
    rows = json.loads(payload.decode("utf-8-sig"), object_pairs_hook=unique)
    require(type(rows) is list and 1 <= len(rows) <= 1000)
    for row in rows:
        validate(row)
    counts = dict.fromkeys([*PREFIXES, "unsupported"], 0)
    results = []
    remaining = TOTAL_LIMIT
    for index, row in enumerate(rows, 1):
        target = path.with_name(row["file"])
        require(path != target)
        try:
            data = read_local(target, min(remaining, MAX_BYTES))
        except OSError:
            decision = "unsupported"
        else:
            remaining -= len(data)
            decision = classify(data, row["sku"])
        counts[decision] += 1
        if not summary:
            results.append({"index": index, "decision": decision})
    return counts if summary else {"counts": counts, "rows": results}


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, ERROR + "\n")


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args()
    try:
        output = audit(args.manifest, args.summary)
    except (ValueError, OSError, RuntimeError, OverflowError):
        parser.error(ERROR)
    print(json.dumps(output, separators=(",", ":")))


if __name__ == "__main__":
    main()
