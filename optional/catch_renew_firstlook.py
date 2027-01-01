"""Audit dated listings, distinguishing an anonymous clock from an offer match."""

import hashlib
import json
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

from tools import offerwatch_renew_firstlook as pilot

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "artifacts" / "ow-firstlook"
SOURCES = ROOT / "results" / "catch-renew-firstlook-sources.json"
OUT = ROOT / "results" / "catch-renew-firstlook.json"
SOURCE_PIN = "17cfc7c041f64ac376371fc2847d44427f262888d59734b2ef141cc19fbcd660"
PIN = "dfd9b12c7e9ad6d47676c07baec91b29824b9a5290202f1b872afd6bc7448cb2"
DAY = 86400000
HOUR = 3600000
LAG = 60000


def check(ok):
    if not ok:
        raise ValueError("inconsistent published offer trace")


def millis(ts):
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


FIRST = millis("2026-08-20")
ANCHOR = millis("2026-08-17")
LIMIT = millis("2026-12-25")


class Sell(NamedTuple):
    identity: str
    name: str
    start: int
    end: int
    paid: bool

    @property
    def key(self):
        return self.identity, self.start, self.end

    @property
    def named(self):
        return bool(self.name.strip()) and "mystery game" not in self.name.casefold()


def gb(path, t, quality):
    sql = """SELECT g.epic_id,g.name,p.start_date,p.end_date,g.currency_code,
     g.original_price_cents,g.discount_price_cents,g.last_checked,p.status
     FROM promotions AS p JOIN games AS g ON p.game_id=g.id
     WHERE p.platform='PC' AND p.start_date >= '2026-08-13' """
    live, future = [], []
    with closing(
        sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    ) as db:
        db.execute("pragma trusted_schema=off")
        for key, name, start, end, currency, reg, price, updated, state in db.execute(
            sql
        ):
            s, e = millis(start), millis(end)
            if not key or not name or e <= t:
                continue
            item = Sell(key, name, s, e, (reg or 0) > 0)
            if s > t:
                if state == "upcoming":
                    future.append(item)
                continue
            if (
                state != "current"
                or currency != "GBP"
                or price != 0
                or not updated
                or not s <= millis(updated) <= t
            ):
                quality["excludedCurrent"] += 1
                if currency != "GBP":
                    quality["noCurrency"] += 1
                if price != 0:
                    quality["notZero"] += 1
                if not updated or not s <= millis(updated) <= t:
                    quality["stale"] += 1
                continue
            if item.named:
                live.append(item)
    return live, future


def us(path, t, quality):
    live, future = [], []
    try:
        data = json.loads(path.read_bytes())
    except json.JSONDecodeError:
        quality["invalidJSON"] += 1
        return live, future
    check(isinstance(data, list))
    for row in data:
        p = row["price"]["totalPrice"]
        if p["currencyCode"] != "USD" or not row["id"]:
            continue
        for state, ls in (
            ("promotionalOffers", live),
            ("upcomingPromotionalOffers", future),
        ):
            for group in (row["promotions"] or {}).get(state, []):
                for q in group["promotionalOffers"]:
                    if q["discountSetting"] != {
                        "discountType": "PERCENTAGE",
                        "discountPercentage": 0,
                    }:
                        continue
                    s, e = millis(q["startDate"]), millis(q["endDate"])
                    item = Sell(row["id"], row["title"], s, e, p["originalPrice"] > 0)
                    if ls is future and t < s < e:
                        ls.append(item)
                    if (
                        ls is live
                        and s <= t < e
                        and p["discountPrice"] == 0
                        and item.named
                    ):
                        ls.append(item)
    return live, future


def source():
    check(hashlib.sha256(SOURCES.read_bytes()).hexdigest() == SOURCE_PIN)
    return json.loads(SOURCES.read_bytes())


def read(region, src):
    quality = Counter()
    series = []
    for stamp, commit, digest in src:
        if digest is None:
            quality["rename"] += 1
            continue
        path = RAW / (commit + ".json" if region == "USD" else stamp[:10] + ".db")
        check(hashlib.sha256(path.read_bytes()).hexdigest() == digest)
        now = millis(stamp)
        live, previews = (us if region == "USD" else gb)(path, now, quality)
        if live or previews:
            series.append((now, live, previews))
        else:
            quality["empty"] += 1
    quality["usable"] = len(series)
    return series, dict(quality)


def thu(s):
    # 08:00 Pacific. Only Aug through Dec 2026, switching on Nov 1.
    change = millis("2026-11-01")
    for i in range(23):
        v = FIRST + i * 7 * DAY
        t = v + (15 if v < change else 16) * HOUR
        if s <= t:
            return t - s
    raise ValueError("outside analysis period")


def summarize(series):
    seen = set()
    rows = []
    last = None
    previous = []
    announced = []
    expected = set()
    for t, active, preview in series:
        check((last is None or last < t) and t < LIMIT)
        for item in active:
            s, e = item.start, item.end
            check(s <= t < e and item.named)
            if item.key in seen or s < FIRST:
                continue
            seen.add(item.key)
            named = any(
                p.key == item.key and p.named and p.name == item.name for p in announced
            )
            by_id = any(p.key == item.key for p in announced)
            slot = any(p.start == s for p in announced)
            end = any(p.end == s for p in previous)
            rows.append(
                {
                    "window": e - s,
                    "observed": t - s,
                    "daily": (-s) % DAY,
                    "weekly": (ANCHOR - s) % (7 * DAY),
                    "fortnight": (ANCHOR - s) % (14 * DAY),
                    "thursday": thu(s),
                    "identified": 0 if named else "-",
                    "idOnly": 0 if by_id else "-",
                    "slot": 0 if slot else "-",
                    "rotation": 0 if end else "-",
                    "instant": 0,
                    "paid": item.paid,
                }
            )
        for p in preview:
            check(t < p.start < p.end)
            if FIRST <= p.start < LIMIT:
                expected.add(p.key)
        previous = active
        announced = preview
        last = t
    return (
        rows,
        seen,
        {
            "announced": len(expected),
            "laterObserved": len(expected & seen),
            "unconfirmed": len(expected - seen),
        },
    )


def csv(rows):
    return (
        pilot.HEADER + "\n" + "".join(",".join(map(str, r)) + "\n" for r in rows)
    ).encode("ascii")


def uniform_ms(duration, period, lag, reserve):
    return max(0, min(period, duration - lag - max(1, reserve) + 1))


def compare(rows):
    methods = [
        "daily",
        "weekly",
        "fortnight",
        "thursday",
        "identified",
        "idOnly",
        "slot",
        "rotation",
        "observed",
        "instant",
    ]
    out = {"n": len(rows)}
    for rem in (0, HOUR, DAY):
        values = {}
        for k in methods:
            values[k] = sum(
                r[k] != "-"
                and r[k] + LAG < r["window"]
                and r[k] + LAG + rem <= r["window"]
                for r in rows
            )
        out[str(rem // HOUR)] = values
        out["phase" + str(rem // HOUR)] = {
            str(d): sum(uniform_ms(r["window"], d * DAY, LAG, rem) for r in rows)
            for d in (1, 7, 14)
        }
    return out


def analyze():
    out = {}
    sets = {}
    for region, src in source().items():
        series, quality = read(region, src)
        rows, seen, matched = summarize(series)
        sets[region] = seen
        out[region] = {
            "quality": quality,
            "match": matched,
            "all": compare(rows),
            "short": compare([r for r in rows if r["window"] <= 2 * DAY]),
            "paid": compare([r for r in rows if r["paid"]]),
            "long": compare([r for r in rows if r["window"] > 2 * DAY]),
            "delaySeconds": sorted(r["observed"] // 1000 for r in rows),
        }
        if region == "GB":
            out["calculator"] = sorted(
                ([r["window"], r["thursday"], r["slot"]] for r in rows), key=str
            )
            out["score"] = pilot.score(csv(out["calculator"]), LAG, 0)
    out["both"] = len(sets["USD"] & sets["GB"])
    return out


def verify(data):
    check(pilot.score(csv(data["calculator"]), LAG, 0) == data["score"])
    for r in ["GB", "USD"]:
        check(data[r]["all"]["n"] == data[r]["short"]["n"] + data[r]["long"]["n"])
        for h in ("0", "1", "24"):
            for method, v in data[r]["all"][h].items():
                check(v == data[r]["short"][h][method] + data[r]["long"][h][method])
                check(0 <= v <= data[r]["all"]["n"])
            check(data[r]["all"][h]["identified"] <= data[r]["all"][h]["slot"])
    check(data["score"]["signal"] == data["GB"]["all"]["0"]["slot"])
    check(data["score"]["check"] == data["GB"]["all"]["0"]["thursday"])
    return data


def frozen():
    source()
    raw = OUT.read_bytes()
    check(hashlib.sha256(raw).hexdigest() == PIN)
    return verify(json.loads(raw))


if __name__ == "__main__":
    check(sys.argv[1:] in ([], ["--raw"]))
    data = frozen()
    if sys.argv[1:]:
        check(data == analyze())
    print(
        json.dumps(
            {r: data[r]["all"]["0"] for r in ("GB", "USD")} | {"score": data["score"]}
        )
    )
