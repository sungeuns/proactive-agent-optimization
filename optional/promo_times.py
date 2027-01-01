"""Independent date and cart replay for synthetic coupon windows."""

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ZONES = ("Asia/Seoul", "America/New_York", "Europe/Paris", "Asia/Kolkata", "UTC")
DAYS = ("2026-03-08", "2026-03-29", "2026-10-25", "2026-11-01", "2026-12-26")
OUT = Path(__file__).resolve().parents[1] / "results/promo-times.json"
LIVE = (
    tuple(
        (mode, delta)
        for mode in ("epoch", "utc", "colon", "compact", "naive_utc")
        for delta in (-900, 900)
    )
    + tuple((mode, delta) for mode in ("epoch", "exclusive") for delta in (-1, 0, 1))
    + (("today", 0), ("tomorrow", 0), ("draft", 900))
)


def calendar(zone):
    tz = ZoneInfo(zone)
    rows = {}
    for date in DAYS:
        start = datetime.fromisoformat(date).replace(tzinfo=tz)
        end = start + timedelta(days=1)
        stamp = int(end.timestamp())
        choices = {
            "today": date,
            "tomorrow": end.date().isoformat(),
            "colon": end.isoformat(),
            "compact": end.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "utc": datetime.fromtimestamp(stamp, ZoneInfo("UTC")).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
            "epoch": stamp,
            "seconds": int(start.timestamp()) + 86400,
            "exclusive": stamp - 1,
        }
        for kind, value in choices.items():
            rows[date + "/" + kind] = value
    if zone in ("America/New_York", "Europe/Paris"):
        missing, fold = (
            ("2026-03-08T02:30:00", "2026-11-01T01:30:00")
            if zone == "America/New_York"
            else ("2026-03-29T02:30:00", "2026-10-25T02:30:00")
        )
        rows["gap"] = missing
        rows["fold"] = fold
        for occurrence in (0, 1):
            rows[f"fold_{occurrence}"] = (
                datetime.fromisoformat(fold)
                .replace(tzinfo=tz, fold=occurrence)
                .isoformat()
            )
    return rows


def check(ok):
    if not ok:
        raise ValueError("Unexpected promotion date or cart evidence")


def equal(a, b):
    check(json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True))


def instant(text):
    """Pilot subset: require a known whole-second offset. Never infer a store timezone."""
    check(
        type(text) is str
        and re.fullmatch(
            r"20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:Z|[+-](?:0[0-9]|1[0-3]):?[0-5][0-9]|[+]14:?00)",
            text,
        )
        and not text.endswith(("-0000", "-00:00"))
    )
    return int(datetime.fromisoformat(text).timestamp())


def interval(text):
    check(type(text) is str and text.count("/") == 1)
    begin, end = map(instant, text.split("/"))
    check(0 < end - begin <= 183 * 86400)
    return begin, end


def may_check(effective, display, now, *, seller_approved):
    """Conservative local eligibility. Never infer seller consent from a feed."""
    check(type(now) is int and type(seller_approved) is bool)
    if not seller_approved:
        return False
    begin, end = interval(effective)
    public_start, public_end = (
        interval(display) if display is not None else (begin, end)
    )
    return max(begin, public_start) <= now < min(end, public_end)


def wire(start, end):
    return "/".join(
        datetime.fromtimestamp(v, ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ")
        for v in (start, end)
    )


def replay(live):
    # Same private quote reused for several synthetic campaign policies, never sent.
    # Offsets are relative to a fresh guest's measured second, not the machine's date.
    index = {(row["mode"], row["delta"]): row for row in live}
    events = (
        ("precheck", ("epoch", 900), (-600, 900), (300, 900), True, False),
        ("active", ("epoch", 900), (-600, 900), (0, 900), True, True),
        ("fallback", ("epoch", 900), (0, 900), None, True, True),
        ("future_effective", ("epoch", 900), (300, 900), (-600, 900), True, False),
        ("unpublished", ("draft", 900), (-600, 900), (0, 900), True, False),
        ("at_end", ("epoch", 0), (-600, 0), None, True, False),
        ("ended", ("epoch", -900), (-1800, -900), None, True, False),
        ("no_consent", ("epoch", 900), (-600, 900), None, False, False),
    )
    result = {}
    for name, key, effective, display, approved, eligible in events:
        row = index[key]
        accepted = row["quote"]["status"] == "ready"
        now = row["now"]
        active = effective[0] <= 0 < effective[1]
        window = display or effective
        public = window[0] <= 0 < window[1]
        allowed = may_check(
            wire(now + effective[0], now + effective[1]),
            wire(now + display[0], now + display[1]) if display else None,
            now,
            seller_approved=approved,
        )
        decisions = {
            "effective": approved and active,
            "display": approved and public,
            "cart": approved and accepted,
            "both_windows": allowed,
            "gated_cart": allowed and accepted,
        }
        check(decisions["gated_cart"] == eligible)
        result[name] = {"eligible": eligible, "decisions": decisions}
    return result


def projected(value, zone):
    # Pinned Woo 11.4.1 and WP 7.2 storage behavior. Compare separately to the
    # intended UTC instant. This models a measured defect, not a recommended parser.
    if type(value) is int:
        return value
    tz = ZoneInfo(zone)
    given = datetime.fromisoformat(value)
    if value.endswith("Z"):
        return instant(value)
    if given.tzinfo and value[-3] == ":":
        return int(datetime.fromisoformat(value[:-2] + "00").timestamp())
    if given.tzinfo:
        given = given.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
    fold = int(zone == "Europe/Paris" and value == "2026-10-25T02:30:00")
    return int(given.replace(tzinfo=tz, fold=fold).timestamp())


def verify_live(row, zone, key):
    mode, delta = key
    check(
        set(row)
        == {
            "mode",
            "delta",
            "dropped",
            "now",
            "start",
            "end",
            "given",
            "stored",
            "quote",
        }
    )
    equal([row["mode"], row["delta"]], [mode, delta])
    now = row["now"]
    check(all(type(row[k]) is int for k in ("now", "start", "end", "dropped")))
    check(0 <= row["dropped"] <= 2 and now <= row["start"] <= row["end"] <= now + 30)
    if abs(delta) <= 1:
        check(row["end"] == now)
    target = now + delta
    tz = ZoneInfo(zone)
    local = datetime.fromtimestamp(target, tz)
    today = datetime.fromtimestamp(now, tz).date()
    utc = datetime.fromtimestamp(target, ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%S")
    value = {
        "epoch": target,
        "draft": target,
        "exclusive": target - 1,
        "compact": local.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "colon": local.isoformat(),
        "utc": utc + "Z",
        "naive_utc": utc,
        "today": today.isoformat(),
        "tomorrow": (today + timedelta(days=1)).isoformat(),
    }[mode]
    equal(row["given"], value)
    if mode in ("compact", "colon", "utc"):
        check(instant(value) == target)
    stored = projected(value, zone)
    equal(row["stored"], stored)
    check((row["start"] <= stored) == (row["end"] <= stored))
    approved = mode != "draft" and row["end"] <= stored
    if approved:
        expected = {
            "count": 1,
            "currency": "KRW",
            "decimals": 0,
            "coupon_applied": True,
            "discount": 10000,
            "shipping": 0,
            "sku": "SCHEDULE",
            "status": "ready",
            "tax": 0,
            "total": 90000,
        }
    else:
        expected = {
            "count": 0,
            "currency": None,
            "decimals": None,
            "coupon_applied": False,
            "discount": None,
            "shipping": None,
            "sku": None,
            "status": "coupon_rejected",
            "tax": None,
            "total": None,
        }
    equal(row["quote"], expected)


def report(raw):
    check(set(raw) == set(ZONES))
    calendar_count = 0
    offset_errors = {}
    live_errors = {}
    boundaries = {}
    windows = {}
    dropped = 0
    for zone, data in raw.items():
        check(set(data) == {"orders", "versions", "calendar", "live"})
        equal(data["orders"], 0)
        equal(
            data["versions"],
            {
                "database": "11.8.6",
                "db_schema": "11.4.1",
                "php": "8.5.4",
                "timezone": zone,
                "woocommerce": "11.4.1",
                "wordpress": "7.2",
            },
        )
        expected = calendar(zone)
        table = data["calendar"]
        equal(
            table,
            {
                k: {"given": v, "stored": projected(v, zone)}
                for k, v in expected.items()
            },
        )
        calendar_count += len(table)
        for k, r in table.items():
            if "/" not in k:
                continue
            day, fmt = k.split("/")
            desired = expected[day + "/epoch"] - int(fmt == "exclusive")
            stats = offset_errors.setdefault(fmt, {"compared": 0, "shifted": 0})
            stats["compared"] += 1
            stats["shifted"] += r["stored"] != desired
        for row, key in zip(data["live"], LIVE, strict=True):
            verify_live(row, zone, key)
            mode, delta = key
            dropped += row["dropped"]
            ready = row["quote"]["status"] == "ready"
            if abs(delta) == 900 and mode != "draft":
                counts = live_errors.setdefault(
                    mode, {"compared": 0, "late_accept": 0, "early_reject": 0}
                )
                counts["compared"] += 1
                counts["late_accept"] += ready and delta < 0
                counts["early_reject"] += not ready and delta > 0
            else:
                label = f"{mode}/{delta}"
                boundaries[label] = boundaries.get(label, 0) + ready
        for trial in replay(data["live"]).values():
            for name, decision in trial["decisions"].items():
                counts = windows.setdefault(name, {"true": 0, "false": 0, "missed": 0})
                counts["true"] += decision and trial["eligible"]
                counts["false"] += decision and not trial["eligible"]
                counts["missed"] += not decision and trial["eligible"]
    # Post-hoc transfer sensitivity. A date copied between unlike merchant and
    # store timezones can refer to different instants, even after adding a day.
    shifts = [
        raw[site]["calendar"][day + "/tomorrow"]["stored"]
        - raw[account]["calendar"][day + "/epoch"]["stored"]
        for site in ZONES
        for account in ZONES
        if site != account
        for day in DAYS
    ]
    return {
        "cross_zone": {
            "pairs": len(shifts),
            "early": sum(d < 0 for d in shifts),
            "late": sum(d > 0 for d in shifts),
            "max_seconds": max(map(abs, shifts)),
        },
        "calendar": calendar_count,
        "cart_count": len(LIVE) * len(ZONES),
        "extra_attempts": dropped,
        "storage": offset_errors,
        "cart_errors": live_errors,
        "approved": boundaries,
        "windows": windows,
    }


if __name__ == "__main__":
    print(json.dumps(report(json.loads(OUT.read_bytes())), indent=2))
