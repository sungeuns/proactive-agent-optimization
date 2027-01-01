"""Read a seller-approved time hint. No network access or notification permission."""

import argparse
import json
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.lantern_forecast import block, hint, stamp


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("file", type=Path, nargs="?")
    parser.add_argument("--sku")
    parser.add_argument("--now")
    parser.add_argument("--korean", action="store_true")
    args = parser.parse_args()
    try:
        if args.file is None:
            if args.sku is not None or args.now is not None:
                raise ValueError("Ambiguous example")
            sku = "LEAD-B"
            now = stamp("2030-05-12T05:00:00Z")
            raw = block(sku, "2030-05-12T06:00:00Z", "time", approved=True)
        else:
            if not args.file.is_file():
                raise ValueError("Expected file")
            now = stamp(args.now)
            sku = args.sku
            with args.file.open("rb") as f:
                data = f.read(2049)
            if len(data) > 2048:
                raise ValueError("Large input")
            raw = data.decode("utf-8").removesuffix("\n")
        at = hint(raw, sku, korean=args.korean)
        if at is not None and at <= int(now.timestamp()) * 1000:
            at = None
    except (OSError, ValueError, OverflowError):
        parser.exit(2, "시각과 상품이 일치하는 공지 조각 하나를 사용하세요.\n")
    print(json.dumps({"candidate_utc_ms": at, "execute": False, "notify": False}))


if __name__ == "__main__":
    main()
