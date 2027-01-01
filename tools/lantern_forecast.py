"""Price-check hints only, for a trusted host reading its bound product block."""

import json
import re
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
UTC = timezone.utc
FORM = "%Y년 %m월 %d일 %H시 %M분 %S초"
ISO = "%Y-%m-%dT%H:%M:%SZ"
LEAD = "다음 가격 확인 예정 · 한국 시각 "
LABEL = r"[0-9]{4}년 [0-9]{2}월 [0-9]{2}일 [0-9]{2}시 [0-9]{2}분 [0-9]{2}초"
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,47}")
ZULU = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z"


def need(ok):
    if not ok:
        raise ValueError("Check the product, permission and time fields")


def number(v):
    need(type(v) is int and 0 <= v <= 2**53 - 1)
    return v


def valid_sku(sku):
    need(type(sku) is str and ID.fullmatch(sku))


def stamp(s):
    need(type(s) is str and re.fullmatch(ZULU, s))
    t = datetime.strptime(s, ISO).replace(tzinfo=UTC)
    need(2000 <= t.year <= 2100)
    return t


def block(sku, at, mode, *, approved):
    """No future price, end, audience or URL. Pass only a seller-approved time."""
    valid_sku(sku)
    need(mode in ("plain", "time", "json"))
    if approved is not True or at is None:
        return ""
    label = stamp(at).astimezone(KST).strftime(FORM)
    extra = ""
    if mode == "time":
        label = f'<time datetime="{at}">{label}</time>'
    if mode == "json":
        values = json.dumps({"sku": sku, "check_at": at}, separators=(",", ":"))
        extra = f'<script type="application/json" class="price-check">{values}</script>'
    return f'<p class="price-check" data-sku="{sku}">{LEAD}{label}</p>' + extra


def hint(fragment, sku, *, korean=False):
    """A deliberately narrow reader. A returned timestamp is never permission."""
    valid_sku(sku)
    need(type(fragment) is str and len(fragment) <= 600)
    if not fragment:
        return None
    base = f'<p class="price-check" data-sku="{sku}">{LEAD}'
    need(fragment.startswith(base))
    text = fragment[len(base) :]
    simple = re.fullmatch(rf"({LABEL})</p>", text)
    if simple:
        if not korean:
            return None
        dt = datetime.strptime(simple[1], FORM).replace(tzinfo=KST)
        mode, at = "plain", dt.astimezone(UTC).strftime(ISO)
    elif text.startswith("<time "):
        m = re.fullmatch(rf'<time datetime="({ZULU})">{LABEL}</time></p>', text)
        need(m)
        mode, at = "time", m[1]
    else:
        tag = '<script type="application/json" class="price-check">'
        raw, sep, script = text.partition(tag)
        need(
            sep and re.fullmatch(rf"{LABEL}</p>", raw) and script.endswith("</script>")
        )
        data = json.loads(script[:-9])
        need(type(data) is dict and data.get("sku") == sku)
        mode, at = "json", data.get("check_at")
    need(at is not None and fragment == block(sku, at, mode, approved=True))
    return int(stamp(at).timestamp()) * 1000


def schedule(epoch, observed, due, used, *, policy="normal", allowed=True):
    """Two checks after enrollment during a 14 s trial. No timers are executed."""
    number(epoch)
    number(observed)
    need(type(used) is int and 0 <= used <= 2)
    need(policy in ("normal", "early", "refresh"))
    if allowed is not True or used == 2:
        return None
    ends = number(epoch + 14000)
    planned = None
    if due is not None and observed < number(due) < ends - 500:
        planned = due + 500
    if policy == "early":
        target = epoch + (2500 if not used else 8500)
    elif used:
        target = planned if planned is not None else epoch + 10500
    else:
        target = min(epoch + (1500 if policy == "refresh" else 4500), planned or ends)
    return target if observed < target < ends else None


def eligible(cart, sku, amount, ceiling, *, now, start, end, allowed, notified):
    """Host must check origin, user binding and freshness before invoking this."""
    valid_sku(sku)
    if allowed is not True or notified is not True or type(cart) is not dict:
        return False
    need(number(start) < number(end) and number(now) >= 0)
    need(number(ceiling) > 0 and number(amount) > 0)
    fields = ("unit", "shipping", "fee", "tax", "total")
    need(all(number(cart.get(k)) >= 0 for k in fields))
    return (
        cart.get("status") == "added"
        and cart.get("sku") == sku
        and type(cart.get("quantity")) is int
        and cart["quantity"] == 1
        and cart.get("currency") == "KRW"
        and type(cart.get("decimals")) is int
        and cart["decimals"] == 0
        and cart["unit"] == amount
        and cart["total"] == sum(cart[k] for k in fields[:-1])
        and cart["total"] <= ceiling
        and start <= now
        and now + 900 < end
    )
