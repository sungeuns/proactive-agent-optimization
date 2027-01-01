"""Read a public sale timing hint offline. Never grant a watch or trust the quoted price."""

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

MAXIMUM = 1024 * 1024
SKU = r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}"
DATE = r"20[0-9]{2}-[0-9]{2}-[0-9]{2}"
TIME = r"(?:[01][0-9]|2[0-3]):[0-5][0-9]"
NOTE = re.compile(
    rf"SKU ({SKU}) · ({DATE}) · Start ({TIME}) · End ({TIME}) · KST · 할인가 ([1-9][0-9]{{0,17}})원 \(KRW\)"
)
KST = timezone(timedelta(hours=9))


def parse(text, sku, markers=None):
    """Accept a single canonical, dated KST notice. End is exclusive."""
    match = NOTE.fullmatch(text)
    if not match or match[1] != sku:
        return None
    _, date, start, end, amount = match.groups()
    if start >= end:
        return None
    try:
        times = [
            datetime.fromisoformat(f"{date}T{v}:00").replace(tzinfo=KST)
            for v in (start, end)
        ]
    except ValueError:
        return None
    if markers is not None:
        # Bind each datetime to precisely its visible HH:MM, even if the
        # concatenated paragraph would also match with empty or moved tags.
        expected = []
        for group, instant in enumerate(times, start=3):
            expected.append((match.start(group), instant.isoformat()))
            expected.append((match.end(group), None))
        if markers != expected:
            return None
    return {
        "sku": sku,
        "start": int(times[0].timestamp()),
        "end_exclusive": int(times[1].timestamp()),
        "listed_krw": amount,
        "kind": "timing_hint",
    }


class Description(HTMLParser):
    """Narrow contract for the default WooCommerce product description tab."""

    def __init__(self):
        super().__init__()
        self.inside = False
        self.seen = 0
        self.tags = []
        self.candidate = None
        self.rows = []

    def handle_starttag(self, tag, attrs):
        if ("id", "tab-description") in attrs:
            # Only the tested WooCommerce tab attributes. This cannot check
            # the surrounding page's CSS or the visibility of its ancestors.
            keys = {key for key, _ in attrs}
            if (
                tag != "div"
                or self.inside
                or len(keys) != len(attrs)
                or keys - {"id", "class", "role", "aria-labelledby"}
            ):
                raise ValueError("Invalid description")
            self.inside = True
            self.seen += 1
            return
        if not self.inside:
            return
        if tag in (
            "hr",
            "br",
            "img",
            "wbr",
            "source",
            "input",
            "link",
            "meta",
        ):
            if self.candidate is not None:
                self.candidate[2] = False
            return
        if tag == "p" and not self.tags:
            self.candidate = ["", [], not attrs]
        elif self.candidate is not None:
            if (
                self.tags == ["p"]
                and tag == "time"
                and len(attrs) == 1
                and attrs[0][0] == "datetime"
            ):
                self.candidate[1].append((len(self.candidate[0]), attrs[0][1]))
            else:
                self.candidate[2] = False
        self.tags.append(tag)

    def handle_data(self, data):
        if self.candidate is not None:
            self.candidate[0] += data

    def handle_endtag(self, tag):
        if not self.inside:
            return
        if not self.tags and tag == "div":
            self.inside = False
            return
        if not self.tags or self.tags.pop() != tag:
            raise ValueError("Unrecognized product structure")
        if tag == "time" and self.candidate is not None:
            self.candidate[1].append((len(self.candidate[0]), None))
        if not self.tags and self.candidate is not None:
            self.rows.append(self.candidate)
            self.candidate = None


def read_hint(raw, sku, *, markdown=False):
    if len(raw) > MAXIMUM or not re.fullmatch(SKU, sku):
        return None
    try:
        source = raw.decode("utf-8-sig")
        if markdown:
            rows = [(line.strip(), None, True) for line in source.splitlines()]
        else:
            page = Description()
            page.feed(source)
            page.close()
            if page.seen != 1 or page.inside:
                return None
            rows = page.rows
        matches = [
            (text, markers, ok)
            for text, markers, ok in rows
            if text.lstrip().startswith(f"SKU {sku} · ")
        ]
        if len(matches) != 1 or not matches[0][2]:
            return None
        text, markers, _ = matches[0]
        return parse(text, sku, markers)
    except (ValueError, UnicodeError, AssertionError):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("file", help="Saved product HTML or - for standard input")
    parser.add_argument("--sku", required=True)
    parser.add_argument(
        "--markdown",
        action="store_true",
        help="Preview an already extracted, untrusted text channel",
    )
    args = parser.parse_args()
    try:
        if args.file == "-":
            raw = sys.stdin.buffer.read(MAXIMUM + 1)
        else:
            with Path(args.file).open("rb") as f:
                raw = f.read(MAXIMUM + 1)
    except OSError:
        parser.exit(2, "Cannot read the saved input.\n")
    result = read_hint(raw, args.sku, markdown=args.markdown)
    print(json.dumps(result))
    return 0 if result is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())
