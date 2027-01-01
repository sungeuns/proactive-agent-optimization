"""One machine. One synthetic shop, six independent policies and 156 PriceBuddy watches."""

import json
import sys
import tempfile
import time
from unittest.mock import patch

from tools import lantern_rollcall as receipt

from . import lantern_chime_wire as wire
from . import lantern_forecast_run as base
from .lantern_forecast_run import host, lab, need, now, recorded, wait, window

MODES = ("batch", "spread", "prior", "korean", "json", "fault")
ALL = tuple(f"LOC{i:02d}" for i in range(1, 27))
ACTIVE = tuple(s for s in ALL if s != "LOC04")
ORDER = tuple(
    sorted(ALL, key=lambda k: base.digest(f"rollcall-{ALL.index(k)}".encode()))
)
PRIOR = ORDER[:13] + ORDER[-1:] + ORDER[13:-1]
PHP = base.ROOT / "optional/lantern_rollcall_buddy.php"
ROUTE = """
if ($role==='rollcall' || ($role==='lead_woo' && $input['op']==='prepare')) {
    require __DIR__.'/../lantern_rollcall.php';exit(1);
}
"""
MIME = {"json": "application/json"}


def sources():
    return base.sources() | {
        path: base.digest((base.ROOT / path).read_bytes())
        for path in (
            "research/lantern-rollcall-plan.ko.md",
            "tools/lantern_rollcall.py",
            "optional/lantern_rollcall.php",
            "optional/lantern_rollcall_buddy.php",
            "optional/lantern_rollcall_run.py",
            "optional/lantern_chime_wire.py",
        )
    }


def pid(s):
    return ALL.index(s) + 10


def board(t, fault):
    if not fault:
        return [ORDER[t]]

    def when(i):
        if i in (2, 7, 12, 17, 22):
            return None
        if i in (4, 9, 14, 19, 24):
            return i + 1
        if i in (5, 10, 15, 20, 25):
            return i - 1
        return i

    return sorted(s for i, s in enumerate(ORDER) if when(i) == t)


def blind(mode, t):
    if mode == "batch":
        return list(ACTIVE) if t in (6, 19) else []
    need(mode in ("spread", "prior"))
    schedule = ALL if mode == "spread" else PRIOR
    return [s for s in ACTIVE if schedule.index(s) % 13 == t % 13]


def build(page):
    sku = page["sku"]
    need(sku in ALL and page["type"] == "simple" and page["stock"] is True)
    schema = page["schema"]
    need(schema["sku"] == sku and schema["@type"] == "Product")
    (offer,) = schema["offers"]
    need(
        offer["priceCurrency"] == "KRW"
        and offer["availability"] == "https://schema.org/InStock"
    )
    data = json.dumps(schema, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    need("<" not in data and "offerwatch-agenda" not in page["html"])
    return (
        '<html><head><script type="application/ld+json">'
        + data
        + "</script></head><body><h1>"
        + sku
        + "</h1>"
        + page["html"]
        + "</body></html>"
    ).encode()


def calibrate(screen, **_):
    blank = screen.stable()
    screen.templates = {blank: "blank"}
    for sku in ALL:
        for which in ("exact", "wrong", "exact"):
            ident = screen.send(sku + which)
            image = screen.stable(blank)
            label = sku if which == "exact" else sku + "-over"
            if label in screen.templates.values():
                need(screen.templates.get(image) == label)
            else:
                need(image not in screen.templates)
                screen.templates[image] = label
            screen.close(ident)
            need(screen.stable(image) == blank)
    screen.check()


def show(screen, sku, end):
    need(screen.state() == "blank")
    sent = now()
    screen.send(sku + "exact", timeout=720)
    samples = []
    while now() <= end + 100:
        samples.append([now(), screen.state(), now()])
        time.sleep(0.016)
    need(screen.state() == "blank")
    return [sent, samples]


def trial(ask, buddy, screens, pool, index, case):
    data = {"case": case, "reads": [], "stages": [], "scheduled": {}}
    jobs = []
    used = {k: [] for k in MODES[3:]}

    def event(s, job=None, start=None):
        return recorded(ask, "rollcall", id=pid(s), job=job, start=start)

    def cart(s):
        return recorded(ask, "lead_woo", op="cart", id=pid(s))

    def check(mode, s, row, period):
        row["cart"] = cart(s)
        at = row["decision"] = now()
        need(period)
        if host.eligible(
            row["cart"][1] | {"quantity": 1},
            s,
            row["db"]["price"],
            100000,
            now=at,
            start=period[0],
            end=period[1],
            allowed=s in ACTIVE,
            notified=row["db"]["notified"],
        ):
            row["screen"] = show(screens[mode], s, period[1])

    def scan(t, requests):
        want = sorted({s for group in requests.values() for s in group})
        pages = recorded(ask, "pages", ids=[pid(s) for s in want])
        need([p["sku"] for p in pages[1]] == want)
        table = {p["sku"]: p for p in pages[1]}
        rows = []
        data["reads"].append({"t": t, "pages": pages, "users": rows})
        order = MODES[t % 6 :] + MODES[: t % 6]
        # One price read per account per round before a second one for any policy.
        for turn in range(max(map(len, requests.values()))):
            for k in order:
                if turn >= len(requests[k]):
                    continue
                sku = requests[k][turn]
                key = k + "-" + sku
                body, proof = wire.fetch("product", build(table[sku]))
                reply = lab.exchange(buddy, [key, body.decode()])
                need(reply["key"] == key)
                row = {"db": reply, "wire": proof}
                rows.append(row)
                if reply["notified"]:
                    jobs.append(pool.submit(check, k, sku, row, window(table[sku])))

    scan(-1, {k: ALL for k in MODES})
    data["revoked"] = now()
    epoch = data["epoch"] = (now() // 1000 + 12) * 1000
    for t, s in enumerate(ORDER):
        if s not in ALL[:2]:
            data["scheduled"][s] = event(s, start=epoch // 1000 + t * 5)
    need(now() < epoch)
    for t, s in enumerate(ORDER):
        at = epoch + t * 5000
        stage = {"t": t, "branch": s, "receipts": {}}
        data["stages"].append(stage)
        wait(at)
        if s not in ALL[:2]:
            stage["start"] = event(s, "start")
        stage["control"] = cart(s)
        wait(at + 400)
        requests = {k: blind(k, t) for k in MODES[:3]}
        for k in MODES[3:]:
            kind = "html" if k == "korean" else "json"
            slot = at // 1000
            body = receipt.encode(
                "demo", slot, board(t, k == "fault"), kind=kind, approved=True
            )
            start = now()
            body, proof = wire.fetch(kind, body)
            published = receipt.decode(body, shop="demo", slot=slot, kind=kind)
            requests[k] = receipt.select(published, ACTIVE, used[k], 26 - len(used[k]))
            used[k].extend(requests[k])
            stage["receipts"][k] = [start, body.decode(), proof, now()]
        scan(t, requests)
        wait(at + 3000)
        if s not in ALL[:2]:
            stage["end"] = event(s, "end")
        wait(at + 4100)
        stage["after"] = cart(s)
        for job in jobs:
            job.result(timeout=3)
        jobs.clear()
        print(t, s, "ok", flush=True)
        if case == "smoke" and t == 2:
            break
    return data


def run(smoke=False):
    signature = sources()
    panels = {
        key + name: ("OfferWatch  /  " + key, "배송비 포함  " + cost + "원")
        for key in ALL
        for name, cost in (("exact", "100,000"), ("wrong", "100,001"))
    }
    with (
        patch.object(base, "PHP", PHP),
        patch.object(base, "ROUTE", ""),
        patch.object(base.woo, "ROLE", ROUTE + base.woo.ROLE),
        patch.object(base.woo, "PRICES", dict.fromkeys(ALL, 111000)),
        patch.object(base, "SKU", ALL[1]),
        patch.object(base, "MODES", MODES),
        patch.object(base, "CASES", {"smoke" if smoke else "rollcall": None}),
        patch.object(base, "trial", trial),
        patch.dict(wire.MIME, MIME),
        patch.object(base.display.Screen, "calibrate", calibrate),
        patch.dict(base.display.PANEL, panels),
    ):
        doc = base.run()
    need(signature == sources())
    return dict(doc, writer="rollcall", sources=signature)


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--smoke"]))
    doc = run(bool(sys.argv[1:]))
    with tempfile.NamedTemporaryFile(
        prefix="ow-rollcall-", suffix=".json", delete=False
    ) as f:
        f.write(
            (
                json.dumps(
                    doc, sort_keys=True, ensure_ascii=False, separators=(",", ":")
                )
                + "\n"
            ).encode()
        )
        print(f.name)
