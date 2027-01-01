"""Native PriceBuddy shipping reads using a disposable WooCommerce shop."""

import json
import sys
import tempfile
from contextlib import contextmanager
from unittest.mock import patch

from tools import lantern_terms as terms
from tools.lantern_terms import MODES

from . import lantern_catchup_wire as channel
from . import lantern_rollcall_run as shared
from .lantern_rollcall_run import (
    ACTIVE,
    ALL,
    base,
    build,
    calibrate,
    host,
    lab,
    need,
    now,
    pid,
    recorded,
    show,
    wait,
)

DURATION = 5000
PHP = base.ROOT / "optional/lantern_terms_buddy.php"
NORMAL = (3000, 120000)
PRICES = {s: (97500 if i in (3, 19, 20) else 100000) for i, s in enumerate(ALL, 1)}


def sources():
    return shared.sources() | {
        p: base.digest((base.ROOT / p).read_bytes())
        for p in (
            "research/lantern-terms-plan.ko.md",
            "tools/lantern_terms.py",
            "optional/lantern_catchup_wire.py",
            "optional/lantern_terms_run.py",
            "optional/lantern_terms_buddy.php",
        )
    }


def profiles():
    profiles = {}
    for k in MODES:
        for s in ALL:
            profiles[k + "-" + s] = terms.store(
                f"tea{len(profiles) + 1}.example.com", k
            )
    return profiles


def promo(n):
    if n in (1, 2, 3, 5, 6):
        return {1: (3000, 100001), 2: (1, 120000), 3: (2501, 120000)}.get(n, NORMAL)
    if n in (17, 18):
        return 0, 120000
    if n in (19, 20):
        return 2500, 120000
    return 3000, 99999 if 7 <= n <= 16 and n % 2 == 0 else 100000


def public(n, phase, rule):
    if phase == "check" and n in (21, 22) or phase == "offer" and n == 6:
        return None, None
    if phase == "check" and n in (23, 24) or phase == "offer" and n == 5:
        return 0, 100000
    if phase == "offer" and n in (25, 26):
        return 3000, None
    fee, minimum = rule
    return terms.charge(PRICES[ALL[n - 1]], fee, minimum), minimum if fee > 0 else None


def markup(page, fee, minimum, k):
    if k in ("schema", "cart") and fee is not None:
        schema = page["schema"]
        (offer,) = schema["offers"]
        page = page | {
            "schema": schema
            | {"offers": [offer | {"shippingDetails": terms.shipping_details(fee)}]}
        }
    raw = build(page)
    note = terms.block(fee, minimum, k, approved=True).encode()
    return raw.replace(b"</body>", note + b"</body>")


def trial(ask, buddy, screens, pool, index, case):
    data = {"case": case, "reads": [], "stages": []}

    def change(rule):
        return recorded(ask, "terms", cost=rule[0], threshold=rule[1])

    def cart(s):
        return recorded(ask, "lead_woo", op="cart", id=pid(s))

    def display(k, s, row, until):
        row["screen"] = show(screens[k], s, until)

    def scan(n, s, stage, phase, rule):
        _, plan, ready = stage["start" if phase == "offer" else "base"]
        until = stage["epoch"] + DURATION if phase == "offer" else ready + 30000
        fee, minimum = public(n, phase, rule)
        source = recorded(ask, "pages", ids=[pid(s)])
        (page,) = source[1]
        order = MODES[n % 6 :] + MODES[: n % 6]
        batch = {"sku": s, "phase": phase, "page": source, "users": []}
        data["reads"].append(batch)
        jobs = []
        for k in order:
            if s not in ACTIVE and phase == "offer":
                continue
            raw, proof = channel.fetch(
                "product", markup(page, fee, minimum, k), "/item"
            )
            reply = lab.exchange(buddy, [k + "-" + s, raw.decode()])
            need(reply["key"] == k + "-" + s)
            row = {"db": reply, "wire": proof}
            batch["users"].append(row)
            if k == "rates":
                msg = terms.publish(
                    plan["fee"], plan["minimum"], ready, until, approved=True
                )
                body, rec = channel.fetch("json", msg, "/kr/one")
                row["rates"] = [rec, now()]
                candidate = terms.check(body, reply["unit"], 100000, row["rates"][1])
            else:
                candidate = k == "cart" or reply["notified"]
            if not candidate:
                continue
            row["cart"] = cart(s)
            decision = row["decision"] = now()
            current = row["cart"][1] | {"quantity": 1}
            if phase == "offer" and host.eligible(
                current,
                s,
                reply["unit"],
                100000,
                now=decision,
                start=ready,
                end=until,
                allowed=s in ACTIVE,
                notified=candidate,
            ):
                need(current["total"] == 100000)
                jobs.append(pool.submit(display, k, s, row, until))
        return jobs

    for n, s in enumerate(ALL, 1):
        stage = {"sku": s, "base": change(NORMAL), "before": cart(s)}
        data["stages"].append(stage)
        for phase in ("join", "check"):
            need(not scan(n, s, stage, phase, NORMAL))
        if s not in ACTIVE:
            stage["revoked"] = now()
        rule = promo(n)
        at = stage["epoch"] = now()
        stage["start"] = change(rule)
        stage["control"] = cart(s)
        jobs = scan(n, s, stage, "offer", rule)
        stage["finished"] = now()
        need(stage["finished"] < at + DURATION)
        wait(at + DURATION)
        stage["close"] = change(NORMAL)
        stage["after"] = cart(s)
        for job in jobs:
            job.result(timeout=5)
        print(
            s,
            stage["finished"] - at,
            [
                (r["db"]["key"], r["db"]["price"], "screen" in r)
                for r in data["reads"][-1]["users"]
            ],
            flush=True,
        )
        if case == "smoke" and n == 2:
            break
    return data


def run(smoke=False):
    signature = sources()
    panels = {
        key + name: ("OfferWatch  /  " + key, "배송비 포함  " + cost + "원")
        for key in ALL
        for name, cost in (("exact", "100,000"), ("wrong", "100,001"))
    }
    db = lab.runtime.database
    opener = lab.service

    @contextmanager
    def send_profiles(cmd, env, location):
        with opener(cmd, env, location) as proc:
            proc.stdin.write(json.dumps(profiles()).encode() + b"\n")
            proc.stdin.flush()
            yield proc

    @contextmanager
    def temp_tables(dest, location, exe, env):
        with (
            tempfile.TemporaryDirectory(
                dir=base.ROOT / "artifacts", prefix="terms-tmp-"
            ) as d,
            db(dest, location, exe, dict(env, TMPDIR=d)) as password,
        ):
            yield password

    with (
        patch.object(lab.runtime, "database", temp_tables),
        patch.object(lab, "service", send_profiles),
        patch.object(base, "PHP", PHP),
        patch.object(base, "ROUTE", ""),
        patch.object(base.woo, "ROLE", shared.ROUTE + base.woo.ROLE),
        patch.object(base.woo, "PRICES", PRICES),
        patch.object(base, "SKU", ALL[1]),
        patch.object(base, "MODES", MODES),
        patch.object(base, "CASES", {"smoke" if smoke else "terms": None}),
        patch.object(base, "trial", trial),
        patch.object(base.display.Screen, "calibrate", calibrate),
        patch.dict(base.display.PANEL, panels),
    ):
        doc = base.run()
    need(signature == sources())
    return dict(doc, writer="terms", sources=signature)


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--smoke"]))
    doc = run(bool(sys.argv[1:]))
    with tempfile.NamedTemporaryFile(
        prefix="ow-terms-", suffix=".json", delete=False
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
