"""Offline, single-item publication rehearsal. Emit an opt-in start hint, never a price."""

import argparse
import csv
import io
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

UTC = timezone.utc
LIMIT = 4 * 1024 * 1024
STAMP = re.compile(
    r"20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}"
    r"(?::[0-9]{2}(?:\.0{1,9})?)?(Z|[+-][0-9]{2}:?[0-9]{2})"
)
FORMATS = ("plain", "time", "markup", "json")
ID = re.compile("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,49}")


class Invalid(ValueError):
    """Fixed diagnostic messages only."""


def require(ok, reason="Check the exact item and its schedule."):
    if not ok:
        raise Invalid(reason)


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "Duplicate JSON field.")
    return result


def invalid_number(_):
    raise Invalid("Invalid number.")


def parse_time(value):
    require(isinstance(value, str))
    match = STAMP.fullmatch(value)
    require(match, "Use a precise ISO date and time with a UTC offset.")
    offset = match.group(1).replace(":", "")
    if offset != "Z":
        hh, mm = int(offset[1:3]), int(offset[3:])
        require(
            mm < 60 and hh * 60 + mm <= 14 * 60 and offset != "-0000", "Invalid offset."
        )
    try:
        return datetime.strptime(
            value.split(".")[0][:16]
            + (value[16:19] if value[16:17] == ":" else ":00")
            + offset,
            "%Y-%m-%dT%H:%M:%S%z",
        ).astimezone(UTC)
    except ValueError:
        raise Invalid("Invalid calendar or clock.") from None


def iso(t):
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def merchant(text, item, label, language, link):
    data = json.loads(text, object_pairs_hook=unique, parse_constant=invalid_number)
    require(
        isinstance(data, dict) and not data.get("nextPageToken"),
        "Use a single complete local scope.",
    )
    rows = data.get("products", [data])
    require(isinstance(rows, list) and all(isinstance(r, dict) for r in rows))
    candidates = [
        r
        for r in rows
        if r.get("offerId") == item
        and r.get("feedLabel") == label
        and r.get("contentLanguage") == language
    ]
    require(len(candidates) == 1, "Expected one exact ID, label and language.")
    attrs = candidates[0].get("productAttributes")
    require(isinstance(attrs, dict))
    if link is not None:
        require(
            attrs.get("link") == link, "Product URL differs from the approved listing."
        )
    span = attrs.get("salePriceEffectiveDate")
    require(isinstance(span, dict))
    first, last = parse_time(span.get("startTime")), parse_time(span.get("endTime"))
    embargo = attrs.get("disclosureDate")
    return (
        first,
        last,
        None
        if embargo is None and "disclosureDate" not in attrs
        else parse_time(embargo),
    )


def table(text, item, delimiter, link, label, language):
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    header = next(reader, [])
    require(
        len(set(header)) == len(header)
        and all(field and field == field.strip() for field in header)
    )
    require(
        {"id", "sale_price_effective_date"} <= set(header),
        "Missing ID or effective date column.",
    )
    selected = None
    for row in reader:
        require(len(row) == len(header), "Ragged input.")
        values = dict(zip(header, row))
        if values["id"] == item:
            require(selected is None, "Duplicate item in single-market table.")
            selected = values
    require(selected is not None, "No exact item in this table.")
    if link is not None:
        require(
            selected.get("link") == link,
            "Product URL differs from the approved listing.",
        )
        require(
            selected.get("feed_label", label) == label
            and selected.get("content_language", language) == language,
            "Unexpected language or feed label.",
        )
    parts = selected["sale_price_effective_date"].split("/")
    require(len(parts) == 2 and len(selected["sale_price_effective_date"]) <= 51)
    first, last = (parse_time(v.strip()) for v in parts)
    embargo = selected.get("disclosure_date")
    return first, last, parse_time(embargo) if embargo else None


def select(raw, kind, item, label, language, at, *, link=None):
    """Select a source identifier. It is not yet mapped to a storefront SKU."""
    require(
        isinstance(raw, bytes) and len(raw) <= LIMIT and b"\0" not in raw,
        "Expected up to 4 MiB of UTF-8.",
    )
    require(isinstance(item, str) and ID.fullmatch(item), "Use a single supported ID.")
    require(isinstance(label, str) and re.fullmatch("[A-Z0-9_-]{1,20}", label))
    require(isinstance(language, str) and re.fullmatch("[a-z]{2}", language))
    now = parse_time(at)
    try:
        text = raw.decode("utf-8-sig")
        if kind == "merchant":
            first, last, embargo = merchant(text, item, label, language, link)
        else:
            require(kind in ("csv", "tsv"))
            first, last, embargo = table(
                text, item, "," if kind == "csv" else "\t", link, label, language
            )
    except Invalid:
        raise
    except (ValueError, csv.Error, RecursionError, OverflowError):
        raise Invalid("Cannot decode schedule.") from None
    require(embargo is None or embargo <= now, "Disclosure date has not passed.")
    require(
        now < first < last and first <= now + timedelta(days=31),
        "Require a future start within 31 days and a later end.",
    )
    return {"sku": item, "validFrom": iso(first)}


def approved(raw, kind, binding, at):
    """Cross-check a merchant's independent single-variant record. Never fetch its link."""
    try:
        require(isinstance(binding, bytes) and len(binding) <= 8192)
        spec = json.loads(
            binding.decode("utf-8-sig"),
            object_pairs_hook=unique,
            parse_constant=invalid_number,
        )
        require(
            isinstance(spec, dict)
            and set(spec)
            == {
                "sku",
                "link",
                "offerId",
                "feedLabel",
                "contentLanguage",
                "savedStart",
                "publishStart",
            },
            "Expected a single approval record.",
        )
        require(
            spec["publishStart"] is True, "Start time is not approved for disclosure."
        )
        sku, link = spec["sku"], spec["link"]
        require(isinstance(sku, str) and ID.fullmatch(sku) and isinstance(link, str))
        require(link.isascii() and not re.search(r"[\x00-\x20\x7f\\#]", link))
        url = urlsplit(link)
        require(
            link.startswith("https://")
            and url.hostname
            and url.hostname == url.netloc
            and re.fullmatch("[a-z0-9][a-z0-9.-]*[a-z0-9]", url.hostname),
            "Expected a canonical HTTPS listing.",
        )
        record = select(
            raw,
            kind,
            spec["offerId"],
            spec["feedLabel"],
            spec["contentLanguage"],
            at,
            link=link,
        )
        require(
            record["validFrom"] == iso(parse_time(spec["savedStart"])),
            "Check the independent saved time.",
        )
        return {"sku": sku, "validFrom": record["validFrom"]}
    except Invalid:
        raise
    except (ValueError, RecursionError, OverflowError):
        raise Invalid("Cannot decode the approval record.") from None


def render(hint, style, korean=False):
    require(style in FORMATS and set(hint) == {"sku", "validFrom"})
    sku = hint["sku"]
    require(isinstance(sku, str) and ID.fullmatch(sku))
    start = parse_time(hint["validFrom"])
    stamp = iso(start)
    if style == "json":
        return json.dumps({"sku": sku, "validFrom": stamp}, separators=(",", ":"))
    if korean:
        wall = start.astimezone(timezone(timedelta(hours=9)))
        copy = wall.strftime("%Y년 %m월 %d일 %H시 %M분 %S초 (한국 시각)")
    else:
        copy = start.strftime("%Y-%m-%d %H:%M:%S UTC")
    if style == "time":
        copy = f'<time datetime="{stamp}">{copy}</time>'
    body = f"<p>{sku} 할인 시작 예정 · {copy}</p>"
    if style == "markup":
        obj = {
            "@context": "https://schema.org",
            "@type": "Offer",
            "sku": sku,
            "validFrom": stamp,
        }
        body += (
            '<script type="application/ld+json">'
            + json.dumps(obj, separators=(",", ":"))
            + "</script>"
        )
    return body


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("source", type=Path)
    parser.add_argument("--input", choices=["tsv", "csv", "merchant"], required=True)
    parser.add_argument(
        "--binding",
        type=Path,
        required=True,
        help="Independent listing, permission and verified saved time",
    )
    parser.add_argument("--at", default=iso(datetime.now(UTC)))
    parser.add_argument(
        "--preview",
        choices=FORMATS,
        help="Local draft for the single explicitly selected item",
    )
    parser.add_argument("--korean", action="store_true")
    args = parser.parse_args()
    try:
        with args.source.open("rb") as stream, args.binding.open("rb") as approved_file:
            hint = approved(
                stream.read(LIMIT + 1),
                args.input,
                approved_file.read(8193),
                args.at,
            )
        print(
            render(hint, args.preview, args.korean)
            if args.preview
            else "Matched the approved item and saved start. No data was published."
        )
    except Invalid as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except OSError:
        print("Cannot open local input.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
