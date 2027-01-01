"""RateShift. Offline KRW prototype, one shop, default guest, one item per quote.
Only accept trusted seller files. State digests detect a different price table,
not who issued a notice. No cart response or local choice is ever published.
"""

import hashlib
import json
import re
from dataclasses import dataclass

SCOPE = "KR-KRW-guest-1"
KEY = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,47}"
LIMIT = 10**9


def require(check):
    if not check:
        raise ValueError("Unsupported or inconsistent rate notice")


def number(n):
    return type(n) is int and 0 <= n <= LIMIT


def canonical(value):
    return json.dumps(
        value, ensure_ascii=True, separators=(",", ":"), sort_keys=True
    ).encode()


@dataclass(frozen=True)
class Sheet:
    store: str
    area: str
    revision: int
    fee: int
    free: int
    prices: tuple

    def __post_init__(self):
        require(
            all(
                type(v) is str and re.fullmatch(KEY, v) for v in (self.store, self.area)
            )
        )
        require(all(number(v) for v in (self.revision, self.free, self.fee)))
        require(type(self.prices) is tuple and 0 < len(self.prices) <= 50000)
        last = ""
        for row in self.prices:
            require(type(row) is tuple and len(row) == 2)
            k, p = row
            require(
                type(k) is str
                and re.fullmatch(KEY, k)
                and k > last
                and number(p)
                and p > 0
            )
            last = k

    def total(self, sku):
        value = dict(self.prices)[sku]
        return value + (self.fee if value < self.free else 0)

    def marker(self):
        content = [
            SCOPE,
            self.store,
            self.area,
            self.revision,
            self.fee,
            self.free,
            self.prices,
        ]
        return hashlib.sha256(canonical(content)).hexdigest()[:24]


def packet(old, current, expiry, *, full=False):
    require(
        number(current.revision)
        and type(expiry) is int
        and 0 < expiry < 10**14
        and type(full) is bool
    )
    require(
        (old.store, old.area) == (current.store, current.area)
        and old.revision < current.revision
    )
    a, b = dict(old.prices), dict(current.prices)
    require(a.keys() == b.keys())
    return {
        "scope": SCOPE,
        "store": current.store,
        "area": current.area,
        "revision": current.revision,
        "fee": current.fee,
        "free": current.free,
        "base": "full" if full else old.marker(),
        "marker": current.marker(),
        "until": expiry,
        "rows": {k: p for k, p in b.items() if full or a[k] != p},
    }


def publish(notice, fmt):
    if fmt == "json":
        return canonical(notice)
    require(fmt == "html")
    fields = [
        notice[k]
        for k in (
            "scope",
            "store",
            "area",
            "revision",
            "fee",
            "free",
            "base",
            "marker",
            "until",
        )
    ]
    head = "<article><p>{} 매장 {} 지역 {} 판 {} 배송비 {}원 무료기준 {}원 이전 {} 현재 {} 종료 {}ms</p><table>".format(
        *fields
    )
    return (
        head
        + "".join(
            f"<tr><td>{sku}</td><td>{p}원</td></tr>"
            for sku, p in sorted(notice["rows"].items())
        )
        + "</table></article>"
    ).encode()


def unpack(raw, fmt):
    require(type(raw) is bytes and 0 < len(raw) <= 6000000)
    if fmt == "json":
        d = json.loads(raw)
        require(
            type(d) is dict
            and set(d)
            == {
                "scope",
                "store",
                "area",
                "revision",
                "fee",
                "free",
                "base",
                "marker",
                "until",
                "rows",
            }
            and type(d["rows"]) is dict
        )
    else:
        require(fmt == "html")
        s = raw.decode()
        header, sep, body = s.partition("</p><table>")
        require(sep)
        m = re.fullmatch(
            r"<article><p>(\S+) 매장 (\S+) 지역 (\S+) 판 (\d+) 배송비 (\d+)원 무료기준 (\d+)원 이전 (\S+) 현재 (\S+) 종료 (\d+)ms",
            header,
        )
        require(m)
        scope, store, area, n, fee, free, base, marker, expiry = m.groups()
        d = {
            "scope": scope,
            "store": store,
            "area": area,
            "revision": int(n),
            "fee": int(fee),
            "free": int(free),
            "base": base,
            "marker": marker,
            "until": int(expiry),
            "rows": {
                k: int(v)
                for k, v in re.findall(
                    r"<tr><td>([^<]+)</td><td>(\d+)원</td></tr>", body
                )
            },
        }
    require(raw == publish(d, fmt))
    return d


class Refresh(ValueError):
    """Missed an update. Fetch a current complete sheet from the same shop."""


def accept(old, raw, fmt, now):
    d = unpack(raw, fmt)
    require(d["scope"] == SCOPE and d["store"] == old.store and d["area"] == old.area)
    require(
        type(now) is int and type(d["until"]) is int and 0 <= now < d["until"] < 10**14
    )
    require(number(d["revision"]) and d["revision"] > old.revision)
    before = dict(old.prices)
    require(d["rows"].keys() <= before.keys())
    if d["base"] == "full":
        require(d["rows"].keys() == before.keys())
    elif d["base"] != old.marker():
        raise Refresh("Wrong base revision")
    updated = Sheet(
        old.store,
        old.area,
        d["revision"],
        d["fee"],
        d["free"],
        tuple(sorted((before | d["rows"]).items())),
    )
    require(updated.marker() == d["marker"])
    return updated, d["until"]


def eligible(old, new, sku, cap):
    require(
        number(cap)
        and (old.store, old.area) == (new.store, new.area)
        and new.revision > old.revision
    )
    return old.total(sku) > cap >= new.total(sku)


def confirm(old, new, sku, cap, bill, now, until, *, consent, seen):
    """Caller has already bound the cart to this SKU, region, currency and guest."""
    require(
        type(bill) is dict
        and set(bill) == {"status", "unit", "shipping", "fee", "total"}
    )
    require(
        all(number(x) for x in bill.values())
        and bill["status"] == 201
        and bill["unit"] > 0
    )
    require(bill["total"] == bill["unit"] + bill["shipping"] + bill["fee"])
    require(type(now) is type(until) is int and 0 <= now and until > 0)
    return (
        consent is True
        and seen is False
        and now < until
        and eligible(old, new, sku, cap)
        and bill["total"] <= cap
    )
