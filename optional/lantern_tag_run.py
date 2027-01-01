"""Native PriceBuddy shipping reads using a disposable WooCommerce shop."""

import gzip
import json
import sys
import tempfile
from contextlib import contextmanager
from unittest.mock import patch

from tools.lantern_tag import MODES, profile

from . import lantern_rollcall_run as shared
from . import lantern_tag_shop as shop
from .lantern_rollcall_run import (
    ACTIVE,
    ALL,
    base,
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
PHP = base.ROOT / "optional/lantern_tag_buddy.php"
NORMAL = (3000, 120000)
PRICES = {s: (97500 if i in (3, 19, 20) else 100000) for i, s in enumerate(ALL, 1)}


def sources():
    return shared.sources() | {
        p: base.digest((base.ROOT / p).read_bytes())
        for p in (
            "research/lantern-tag-plan.ko.md",
            "tools/lantern_tag.py",
            "optional/lantern_tag_shop.py",
            "optional/lantern_tag.php",
            "optional/lantern_terms_run.py",
            "tools/lantern_terms.py",
            "tools/lantern_tag_plugin.py",
            "tools/pack_woo.py",
            *("woocommerce/" + name for name in shop.plugin.FILES),
            "optional/lantern_tag_run.py",
            "optional/lantern_tag_buddy.php",
        )
    }


def profiles():
    profiles = {}
    for k in MODES:
        for s in ALL:
            profiles[k + "-" + s] = profile(f"tea{len(profiles) + 1}.example.com", k)
    return profiles


def promo(n):
    if n in (1, 2, 3, 5, 6, 25, 26):
        return {1: (3000, 100001), 2: (1, 120000), 3: (2501, 120000)}.get(n, NORMAL)
    if n in (17, 18):
        return 0, 120000
    if n in (19, 20):
        return 2500, 120000
    return 3000, 99999 if 7 <= n <= 16 and n % 2 == 0 else 100000


def page(ask, s, version, cutoff, test=""):
    row = recorded(
        ask,
        "tag",
        op="page",
        id=pid(s) if s else 36,
        card=version == "card",
        until=cutoff,
        test="off" if version == "plain" else test,
    )
    report = row[1]
    html = report.pop("html")
    body = html.encode()
    report.update(
        bytes=len(body),
        gzip=len(gzip.compress(body, compresslevel=6, mtime=0)),
        digest=base.digest(body),
        tags=shop.NOTE.findall(html),
        spans=html.count('class="ow-shipping"'),
    )
    if version == "card" and len(body) < 1000:
        report["body"] = html
    return row, html


def trial(ask, buddy, screens, pool, index, case):
    data = {"case": case, "reads": [], "stages": [], "denied": []}
    data["plugin"] = ask("tag", op="activate")
    cutoff = data["cutoff"] = now() // 1000 + 3600
    for test in (
        "cookie",
        "logged",
        "auth",
        "mismatch",
        "wrong",
        "extra",
        "param",
        "variable",
        "ended",
        "long",
    ):
        for v in ["tag", "card"]:
            exp = 1 if test == "ended" else cutoff + 86400 if test == "long" else cutoff
            rec, _ = page(ask, None if test == "variable" else ALL[0], v, exp, test)
            need(not rec[1]["spans"])
            data["denied"].append([test, v, rec])

    def change(rule):
        return recorded(ask, "terms", cost=rule[0], threshold=rule[1])

    def cart(s):
        return recorded(ask, "lead_woo", op="cart", id=pid(s))

    def display(k, s, row, until):
        row["screen"] = show(screens[k], s, until)

    def scan(n, s, stage, phase):
        ready = stage["start" if phase == "offer" else "base"][2]
        until = stage["epoch"] + DURATION if phase == "offer" else ready + 30000
        order = MODES[n % 6 :] + MODES[: n % 6]
        batch = {"sku": s, "phase": phase, "pages": {}, "users": []}
        data["reads"].append(batch)
        jobs = []
        if s not in ACTIVE and phase == "offer":
            return jobs
        bodies = {}
        for k in order:
            v = "plain" if k in ("plain", "cart") else "card" if k == "card" else "tag"
            if v not in bodies:
                rec, body = page(ask, s, v, cutoff)
                need(
                    rec[1]["spans"] == int(v != "plain")
                    and len(rec[1]["tags"]) == rec[1]["spans"]
                )
                batch["pages"][v] = rec
                bodies[v] = body
            reply = lab.exchange(buddy, [k + "-" + s, bodies[v]])
            need(reply["key"] == k + "-" + s)
            row = {"db": reply, "view": v}
            batch["users"].append(row)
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
            need(not scan(n, s, stage, phase))
        if s not in ACTIVE:
            stage["revoked"] = now()
        rule = promo(n)
        at = stage["epoch"] = now()
        stage["start"] = change(rule)
        if n >= 25:
            stage["discount"] = recorded(ask, "tag", op="price", id=pid(s), on=True)
        stage["control"] = cart(s)
        jobs = scan(n, s, stage, "offer")
        stage["finished"] = now()
        need(stage["finished"] < at + DURATION)
        wait(at + DURATION)
        stage["close"] = change(NORMAL)
        if n >= 25:
            stage["restore"] = recorded(ask, "tag", op="price", id=pid(s), on=False)
        stage["after"] = cart(s)
        for job in jobs:
            job.result(timeout=5)
        print(
            s,
            stage["finished"] - at,
            [
                (
                    r["db"]["key"],
                    r["db"]["unit"],
                    r["db"]["raw"],
                    r["db"]["price"],
                    "screen" in r,
                )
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
                dir=base.ROOT / "artifacts", prefix="tag-tmp-"
            ) as d,
            db(dest, location, exe, dict(env, TMPDIR=d)) as password,
        ):
            yield password

    with (
        shop.install(),
        patch.object(lab.runtime, "database", temp_tables),
        patch.object(lab, "service", send_profiles),
        patch.object(base, "PHP", PHP),
        patch.object(base, "ROUTE", ""),
        patch.object(base.woo, "ROLE", shared.ROUTE + base.woo.ROLE),
        patch.object(base.woo, "PRICES", PRICES),
        patch.object(base, "SKU", ALL[1]),
        patch.object(base, "MODES", MODES),
        patch.object(base, "CASES", {"smoke" if smoke else "tag": None}),
        patch.object(base, "trial", trial),
        patch.object(base.display.Screen, "calibrate", calibrate),
        patch.dict(base.display.PANEL, panels),
    ):
        doc = base.run()
    need(signature == sources())
    return dict(doc, writer="tag", sources=signature)


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--smoke"]))
    doc = run(bool(sys.argv[1:]))
    with tempfile.NamedTemporaryFile(
        prefix="ow-tag-", suffix=".json", delete=False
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
