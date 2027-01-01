"""Diagnose one locally saved PriceBuddy v1.1.7 product. Never connect or alert."""

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

SAMPLE = Path(__file__).resolve().parents[1] / "examples/lantern/bridge-product.json"
MAX_BYTES = 4 * 1024 * 1024
STAMP = "%Y-%m-%d %H:%M:%S"


def need(ok):
    if not ok:
        raise ValueError("Invalid snapshot or binding")


def unique(pairs):
    obj = dict(pairs)
    need(len(obj) == len(pairs))
    return obj


def reject(_):
    raise ValueError("Invalid JSON number")


def ident(n):
    need(type(n) is int and 0 < n <= 2**53 - 1)
    return n


def whole(n):
    # Laravel may serialize decimal columns as strings. Never round a threshold.
    if type(n) is str:
        need(re.fullmatch(r"(?:0|[1-9][0-9]{0,11})(?:\.0{1,12})?", n))
        n = int(n.partition(".")[0])
    need(type(n) is int and 0 <= n < 10**12)
    return n


def stamp(raw):
    need(type(raw) is str and len(raw) == 19)
    # A PriceBuddy cache stamp has no offset. Compare wall times on one fixed clock.
    parsed = datetime.fromisoformat(raw)
    need(parsed.strftime(STAMP) == raw)
    return parsed


def inspect(data, *, owner, product, store, url_id, observed_at=None, max_age=300):
    """Return only local categories. A passed check still needs an independent quote."""
    need(type(data) is bytes and len(data) <= MAX_BYTES)
    need(type(max_age) is int and 0 <= max_age <= 86400)
    raw = json.loads(
        data.decode("utf-8-sig"),
        object_pairs_hook=unique,
        parse_constant=reject,
        parse_float=str,
    )
    need(type(raw) is dict and type(raw.get("data")) is dict)
    p = raw["data"]
    need(
        ident(p.get("user_id")) == ident(owner) and ident(p.get("id")) == ident(product)
    )
    need(type(p.get("paused")) is bool and p.get("status") in ("p", "a"))
    entries = p.get("price_cache")
    need(type(entries) is list)
    rows = {}
    for row in entries:
        need(type(row) is dict)
        key = ident(row.get("url_id"))
        need(key not in rows)
        rows[key] = row
    need(ident(url_id) in rows)
    item = rows[url_id]
    need(ident(item.get("store_id")) == ident(store))
    need(type(item.get("check_failed")) is bool)
    need(
        {
            "variant",
            "availability",
            "check_reason",
            "price_breakdown",
            "last_scrape",
            "last_checked",
            "currency",
            "price_factor",
            "price",
            "unit_price",
        }
        <= item.keys()
    )
    need(
        {
            "notify_price",
            "notify_percent",
            "notify_on_change",
            "notify_in_stock",
            "ignore_price_below",
            "ignore_price_above",
        }
        <= p.keys()
    )
    reasons = []
    if p["paused"] or p["status"] != "p":
        reasons.append("inactive")
    if item["check_failed"] or item["check_reason"] is not None:
        reasons.append("failed_check")
    if item["currency"] != "KRW" or any(
        k.startswith(("original_", "exchange_")) for k in item
    ):
        reasons.append("currency")
    if item["variant"] is not None:
        reasons.append("variant")
    if item["price_breakdown"] is not None:
        reasons.append("adjustments")
    if (
        type(item["price_factor"]) not in (int, str)
        or not re.fullmatch(r"1(?:\.0{1,12})?", str(item["price_factor"]))
        or item.get("unit_of_measure") is not None
        or p.get("unit_of_measure") is not None
    ):
        reasons.append("unit_basis")
    target = whole(p["notify_price"]) if p["notify_price"] is not None else 0
    if not target:
        reasons.append("no_fixed_target")
    if (
        p.get("notify_percent") is not None
        or p.get("notify_in_stock") is not False
        or p.get("notify_on_change") is not False
    ):
        reasons.append("other_alert_rules")
    relation = "not_compared"
    if not reasons:
        price = whole(item["price"])
        if not price or price != whole(item["unit_price"]):
            reasons.append("ambiguous_price")
        low = p.get("ignore_price_below")
        high = p.get("ignore_price_above")
        if (low is not None and price < whole(low)) or (
            high is not None and price > whole(high)
        ):
            reasons.append("outside_range")
        if not reasons:
            relation = "at_or_below" if price <= target else "above"
    if item["availability"] is None:
        reasons.append("unconfirmed_stock")
    elif item["availability"] != "in_stock":
        reasons.append("not_in_stock")
    times = [
        stamp(item[k]) for k in ("last_scrape", "last_checked") if item[k] is not None
    ]
    observed = stamp(observed_at) if observed_at is not None else None
    if len(times) != 2:
        reasons.append("missing_clock")
    elif observed is None:
        reasons.append("age_unknown")
    elif max(times) > observed:
        reasons.append("future_clock")
    elif (observed - min(times)).total_seconds() > max_age:
        reasons.append("old_record")
    return {
        "saved_price_vs_target": relation,
        "decision": "hold"
        if reasons
        else ("review_privately" if relation == "at_or_below" else "wait"),
        "reasons": reasons,
        "origin_verified": False,
        "display_authorized": False,
    }


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # Do not echo personal arguments or input paths on parse failures.
        raise ValueError("Invalid arguments")


def main(args):
    cli = Parser(description=__doc__, allow_abbrev=False)
    cli.add_argument("file", nargs="?", type=Path)
    for field in ("product", "url-id", "owner", "store"):
        cli.add_argument("--" + field, type=int)
    cli.add_argument("--observed-at", metavar="LOCAL_TIME")
    cli.add_argument("--max-age", type=int, metavar="SECONDS")
    try:
        opts = vars(cli.parse_args(args))
        file = opts.pop("file")
        opts = {k: v for k, v in opts.items() if v is not None}
        flags = [s.partition("=")[0] for s in args if s.startswith("--")]
        need(len(set(flags)) == len(flags))
        need("max_age" not in opts or "observed_at" in opts)
        ids = {"owner", "product", "store", "url_id"}
        if file is None:
            need(not ids.intersection(opts))
            opts.update(dict.fromkeys(ids, 1))
            file = SAMPLE
        need(ids <= opts.keys() and file.is_file())
        with file.open("rb") as stream:
            result = inspect(stream.read(MAX_BYTES + 1), **opts)
    except (OSError, ValueError, OverflowError, RecursionError):
        print(
            "파일 형식, 기대 식별자, 시각 및 지원 조건을 확인하세요.", file=sys.stderr
        )
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
