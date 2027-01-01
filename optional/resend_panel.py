"""Prespecified coupons, arrivals and public page replicas for the resumption trial."""

from tools import resend

from .perk_panel import CEILING, ROOT, SKU, doc, value
from .variant_panel import utc

RESULT = ROOT / "results/resend-woo.json"
PROGRESS = ROOT / "artifacts/resend-progress.json"
SAMPLE = ROOT / "examples/resend/measured.json"
KEYS = ("first", "last", "typed", "revision", "page", "merge", "retry", "all")
PLAN = tuple(
    (kind, route)
    for route in ("ok", "reverse", "lost", "lag", "both")
    for kind in ("add", "swap", "better", "close")
) + (
    ("stable", "ok"),
    ("add", "twice"),
    ("swap", "error"),
    ("add", "outage"),
    ("spent", "ok"),
    ("deny", "ok"),
    ("revoked", "ok"),
    ("absent", "ok"),
)
SECONDS = 4


def rows(kind):
    a, b = {
        "add": ("", "a"),
        "swap": ("a", "b"),
        "better": ("b", "ab"),
        "close": ("a", ""),
        "stable": ("a", "a"),
        "spent": ("b", "ab"),
        "deny": ("b", "ab"),
        "revoked": ("", "a"),
        "absent": ("", ""),
    }[kind]

    def coupons(state):
        amounts = [
            20000,
            15000,
            11500,
            12000,
            13000,
            18000,
            13500,
            19700,
            17000,
            14000,
            17500,
            16000,
        ]
        return [
            value(x, free=(i == 1 and "a" in state or i == 2 and "b" in state))
            | {"code": f"perk{i:02d}"}
            for i, x in enumerate(amounts, 1)
        ]

    return coupons(a), coupons(b)


def campaign(n):
    return f"LAMP-{n + 1:03d}"


def notice(case, deadline):
    a, b = rows(case[0])
    return [doc(v, deadline) for v in ([a] if a == b else [a, b])]


def channel(case):
    kind, route = case
    if kind in ("stable", "absent"):
        return [], 1
    later = {
        "reverse": [2, 1],
        "twice": [2, 2],
        "lost": [],
        "both": [],
        "outage": [],
    }.get(route, [2])
    page = 0 if route in ("outage", "error") else 1 if route in ("lag", "both") else 2
    return later, page


def grant(n, case, epoch):
    names = [x["code"] for x in rows(case[0])[0]]
    return {
        "campaign": campaign(n),
        "resume": utc(epoch),
        "revoked": case[0] == "revoked",
        "approval": {
            "synthetic_approved": True,
            "sku": SKU,
            "ceiling": CEILING,
            "expires": utc(epoch + 500),
            "allowed": names[1:] if case[0] == "deny" else names,
        },
    }


def mail(n, key, docs, i):
    return resend.render(campaign(n), i, docs[i - 1], key == "typed")


def candidates(k, local, observed, at):
    if k == "all":
        return local["approval"]["allowed"]
    choices = resend.plan(local, at, [observed])
    return [r["code"] for r in choices["candidates"][: 2 if k == "retry" else 1]]
