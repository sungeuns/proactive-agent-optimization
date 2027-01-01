"""One completely known original notice, then a shipping-only edit."""

from tools import resend

from . import resend_lag as lag
from .resend_panel import mail

KEYS = ("first", "face", "two", "largest", "all", "manual", "html", "typed")
FOLLOW = ("manual", "html", "typed")
CASES = tuple(("add", n, 0) for n in range(1, 13)) + (
    ("absent", 0, 0),
    ("revoked", 7, 0),
    ("deny", 1, 0),
)
REPORT = lag.OUT.with_name("promo-woo.json")
STEP = lag.STEP.with_name("promo-progress.json")


def pick(key, local, record, at):
    if key == "first" and record[1] == 2:
        return []
    if key in ("face", "two"):
        return lag.pick("largest", local, record, at)[: 1 if key == "face" else 2]
    return lag.pick(key, local, record, at)


PAIRED = REPORT.with_name("promo-paired.json")
PSTEP = STEP.with_name("promo-paired-progress.json")
UNKNOWN = "Free delivery ?</p>"


def masked(body):
    return body.replace("Free delivery no</p>", UNKNOWN).replace(
        "Free delivery yes</p>", UNKNOWN
    )


def message(n, key, docs, v, paired):
    body = mail(n, key, docs, v)
    return masked(body) if paired and v == 2 and key not in FOLLOW else body


def decode(key, body, paired):
    if not (paired and key not in FOLLOW and UNKNOWN in body):
        return resend.parse(body, key == "typed")
    # Borrow the canonical syntax parser. Never rank a missing flag as false.
    campaign, v, doc = resend.parse(
        body.replace(UNKNOWN, "Free delivery no</p>"), False
    )
    if v != 2 or masked(resend.render(campaign, v, doc)) != body:
        raise ValueError("Invalid masked fixture")
    for c in doc["coupons"]:
        c["free"] = None
    return campaign, v, doc
