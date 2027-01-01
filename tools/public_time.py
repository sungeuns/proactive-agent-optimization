"""Build a local pair of one-item announcements from an approved seller record."""

import argparse
import io
import json
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from .sale_times import (
    LIMIT,
    Invalid,
    approved,
    iso,
    parse_time,
    render,
    require,
    unique,
)

TITLE = "할인 시작 안내"
NOTICE = "예정 시각입니다. 실제 가격과 배송비, 재고를 다시 확인하세요."


def documents(hint):
    render(hint, "json")  # validate the complete public shape before interpolation
    sku = hint["sku"]
    require(
        re.fullmatch(r"[a-zA-Z0-9]+(?:[_.-][a-zA-Z0-9]+)*", sku),
        "Use a plain ID that stays literal in Markdown.",
    )
    require(
        not re.search(r"www\.", sku, re.IGNORECASE),
        "Use an ID without a Markdown web link.",
    )
    when = iso(parse_time(hint["validFrom"]))
    line = f"{sku} 할인 시작 예정 · {when}"
    markdown = f"# {TITLE}\n\n{line}\n\n{NOTICE}\n"
    html = f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<title>{TITLE}</title></head><body><main><article>
<h1>{TITLE}</h1>
<p>{sku} 할인 시작 예정 · <time datetime="{when}">{when}</time></p>
<p>{NOTICE}</p>
</article></main></body></html>"""
    return {"notice.html": html, "notice.md": markdown}


def compare(hint, payload):
    """Check only an explicitly complete, unwrapped text or Markdown receipt."""
    pages = documents(hint)
    try:
        require(isinstance(payload, bytes) and len(payload) <= 8192)
        data = json.loads(payload.decode("utf-8-sig"), object_pairs_hook=unique)
        require(isinstance(data, dict) and set(data) == {"text", "truncated"})
        require(data["truncated"] is False and isinstance(data["text"], str))
    except (ValueError, RecursionError):
        raise Invalid("Expected a complete local reader receipt.") from None
    text = data["text"].replace("\r\n", "\n").removesuffix("\n")
    expected = pages["notice.md"].rstrip("\n")
    require(
        text in (expected, expected[2:], "#" + expected),
        "The reader output differs from the approved notice.",
    )


def package(raw, kind, binding, at):
    pages = documents(approved(raw, kind, binding, at))
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for filename, body in pages.items():
            info = zipfile.ZipInfo(filename)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, body.encode("utf-8"))
    return stream.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("source", type=Path)
    parser.add_argument("--input", choices=["merchant", "csv", "tsv"], required=True)
    parser.add_argument("--binding", type=Path, required=True)
    parser.add_argument("--at", default=iso(datetime.now(timezone.utc)))
    parser.add_argument(
        "output", nargs="?", type=Path, help="New local ZIP (never sent or published)"
    )
    parser.add_argument(
        "--receipt",
        type=Path,
        help="Instead compare a local extraction with the approved copy",
    )
    args = parser.parse_args()
    if (args.output is None) == (args.receipt is None):
        parser.error("Choose a ZIP output or --receipt.")
    try:
        with args.source.open("rb") as data, args.binding.open("rb") as approval:
            inputs = (data.read(LIMIT + 1), args.input, approval.read(8193), args.at)
        if args.receipt:
            hint = approved(*inputs)
            with args.receipt.open("rb") as receipt:
                compare(hint, receipt.read(8193))
            print(
                "Exact notice text matched. Origin and actual terms still need verification."
            )
            return 0
        blob = package(*inputs)
        with args.output.open("xb") as target:
            target.write(blob)
    except Invalid as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except OSError:
        print("Check the two inputs and use a new local output path.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
