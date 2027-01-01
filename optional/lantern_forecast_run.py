"""Read real WooCommerce product output into an isolated, unmodified PriceBuddy."""

import hashlib
import json
import os
import re
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager, nullcontext
from datetime import datetime
from unittest.mock import patch
from zipfile import ZipFile

from tools import lantern_forecast as host
from tools.lantern_forecast import need

from . import lantern_bridge_run as lab
from . import lead_woo as woo
from . import native_display as display

ROOT = lab.runtime.ROOT
PHP = ROOT / "optional/lantern_forecast.php"
AGENDA = "woocommerce/offerwatch-agenda/offerwatch-agenda.php"
ROUTE = """
if (!in_array($role,['install','activate'],true)) {
    define('OFFERWATCH_AGENDA',[11]);
    require 'PLUGIN_PATH';
}
if ($role==='agenda_store') {require __DIR__.'/../agenda_store.php';exit(1);}
""".replace("PLUGIN_PATH", str(ROOT / AGENDA).replace("'", "\\'"))
MODES = ("plain", "early", "korean", "time", "json", "refresh")
CASES = {
    "two": (2, 2, None),
    "eight": (8, 8, None),
    "six": (6, 6, None),
    "four": (4, 4, None),
    "ten": (10, 10, None),
    "forward": (10, 6, 300),
    "later": (6, 10, 300),
    "rush": (10, 2, 300),
    "late_edit": (10, 6, 3000),
    "cancel": (6, None, 300),
    "over": (6, 6, None),
    "revoke": (6, 6, None),
}
PATTERN = re.compile(
    r' <time class="offerwatch-agenda" datetime="([0-9T:Z-]+)">Next price check \1</time>'
)
SKU = "LEAD-B"
now = lab.now


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sources():
    return {
        name: digest((ROOT / name).read_bytes())
        for name in (
            "research/lantern-forecast-plan.ko.md",
            "tools/lantern_forecast.py",
            "optional/lantern_forecast.php",
            "optional/lantern_forecast_run.py",
            "optional/lantern_bridge_run.py",
            "optional/lead_woo.py",
            "optional/lead_woo.php",
            "optional/agenda_store.php",
            "optional/native_display.py",
            "optional/woo/fixture.php",
            "optional/woo/hooks.php",
            "optional/woo/patch.php",
            "optional/woo/bootstrap.php",
            "optional/woo/runtime.py",
            AGENDA,
        )
    }


def wait(at):
    time.sleep(max(0, (at - now()) / 1000))


def recorded(fn, *args, **kwargs):
    return [now(), fn(*args, **kwargs), now()]


def build(page, key):
    need(page["sku"] == SKU and page["type"] == "simple" and page["stock"] is True)
    schema = page["schema"]
    need(schema["sku"] == SKU and schema["@type"] == "Product")
    (offer,) = schema["offers"]
    need(
        offer["priceCurrency"] == "KRW"
        and offer["availability"] == "https://schema.org/InStock"
    )
    original = page["html"]
    times = PATTERN.findall(original)
    need(len(times) <= 1)
    visible = PATTERN.sub("", original)
    need("offerwatch-agenda" not in visible)
    fmt = "json" if key in ("json", "refresh") else "time" if key == "time" else "plain"
    block = host.block(SKU, times[0] if times else None, fmt, approved=True)
    text = json.dumps(schema, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    need("<" not in text)
    raw = (
        '<html><head><script type="application/ld+json">'
        + text
        + "</script></head><body><h1>LEAD-B</h1>"
        + visible
        + block
        + "</body></html>"
    )
    return raw, block


def parse(page, key):
    # The schedule reader receives only the rendered block, never the store plan.
    markup, block = build(page, key)
    at = host.hint(block, SKU, korean=key == "korean")
    return markup, at


def window(page):
    (offer,) = page["schema"]["offers"]
    if not offer.get("validFrom") or not offer.get("validThrough"):
        return None
    values = [datetime.fromisoformat(offer[k]) for k in ("validFrom", "validThrough")]
    need(all(v.utcoffset() is not None for v in values))
    return [int(v.timestamp()) * 1000 for v in values]


def policy(key):
    return key if key in ("early", "refresh") else "normal"


def display_cart(screen, until):
    need(screen.state() == "blank")
    sent = now()
    screen.send("forecast_exact", timeout=720)
    samples = []
    while now() <= until + 100:
        samples.append([now(), screen.state(), now()])
        time.sleep(0.016)
    need(screen.state() == "blank")
    return [sent, samples]


def trial(ask, buddy, screens, pool, index, case):
    announced, actual, edit = CASES[case]
    sale = 97501 if case == "over" else 97500
    epoch = (now() // 1000 + 3) * 1000
    order = MODES[index % len(MODES) :] + MODES[: index % len(MODES)]

    def apply(t=None, job=None):
        s = epoch // 1000 + t if t else None
        return recorded(
            ask, "agenda_store", start=s, end=s + 3 if s else None, unit=sale, job=job
        )

    def cart():
        return recorded(ask, "lead_woo", op="cart", id=11)

    def page():
        result = recorded(ask, "pages", ids=[11])
        (result[1],) = result[1]
        return result

    data = {
        "case": case,
        "epoch": epoch,
        "initial": apply(announced),
        "prior": cart(),
        "reads": [],
    }
    todo = {k: 0 for k in order}
    used = {k: 0 for k in order}

    def act(key, record, interval):
        record["cart"] = cart()
        current = record["cart"][1] | {"quantity": 1}
        at = record["decision"] = now()
        permit = interval and host.eligible(
            current,
            SKU,
            record["db"]["price"],
            100000,
            now=at,
            start=interval[0],
            end=interval[1],
            allowed=case != "revoke",
            notified=record["db"]["notified"],
        )
        if permit:
            record["screen"] = display_cart(screens[key], interval[1])

    def scan(target):
        raw = page()
        batch = {"target": target, "page": raw, "users": []}
        data["reads"].append(batch)
        for key in order:
            if todo.get(key) != target:
                continue
            del todo[key]
            markup, hint = parse(raw[1], key)
            reply = lab.exchange(buddy, [key, markup])
            need(reply["key"] == key)
            row = {"db": reply, "hint": hint}
            batch["users"].append(row)
            if reply["notified"]:
                jobs.append(pool.submit(act, key, row, window(raw[1])))
            else:
                due = host.schedule(
                    epoch, reply["finish"], hint, used[key], policy=policy(key)
                )
                if due is not None:
                    todo[key] = due
                    used[key] += 1

    jobs = []
    scan(0)
    need(now() < epoch)
    operations = {}
    if actual:
        operations[epoch + 1000 * actual] = "start"
        operations[epoch + 1000 * (actual + 3)] = "end"
    if edit:
        operations[epoch + edit] = "edit"
    if case == "revoke":
        operations[epoch + 300] = "revoke"
    while todo or operations:
        at = min((*todo.values(), *operations))
        wait(at)
        op = operations.pop(at, None)
        if not op:
            scan(at)
        elif op == "edit":
            data["edit"] = apply(actual)
        elif op == "revoke":
            data["revoked"] = now()
            todo.clear()
        else:
            data[op] = apply(job=op)
            if op == "start":
                data["active"] = cart()
            else:
                data["boundary"] = cart()
    for job in jobs:
        job.result(timeout=6)
    if actual:
        wait(epoch + 1000 * (actual + 4) + 150)
    data["after"] = cart()
    return data


def check_source():
    with ZipFile(lab.HOME / "pricebuddy.zip") as z:
        files = [i for i in z.namelist() if not i.endswith("/")]
        need(len(files) == 1048)
        for i in files:
            need((lab.HOME / i).read_bytes() == z.read(i))


@contextmanager
def merchant():
    with patch.object(woo, "ROLE", woo.ROLE + ROUTE), woo.shop() as (ask, ids, _):
        need(
            ids[SKU] == 11 and ask("terms", cost=2500, threshold=200000)["fee"] == 2500
        )
        yield ask


def run(smoke=False):
    check_source()
    signature = sources()
    database = lab.runtime.database

    @contextmanager
    def disk_db(dest, base, exe, env):
        # Keep the two independent database logs off the small /tmp volume.
        with tempfile.TemporaryDirectory(dir=ROOT / "artifacts", prefix="lab-db-") as d:
            (dest / "db").symlink_to(d, target_is_directory=True)
            with database(dest, base, exe, env) as password:
                yield password

    def service(cmd, env, location):
        if cmd[-1] != lab.PHP:
            return nullcontext(None)
        return original(cmd[:-1] + [PHP], env, location)

    def experiment(buddy, _):
        setup = lab.receive(buddy)
        need(setup["arms"] == list(MODES))
        with merchant() as ask, ExitStack() as stack:
            pool = stack.enter_context(ThreadPoolExecutor(8))
            screens = {k: stack.enter_context(display.desktop()) for k in MODES}
            display.PANEL["forecast_exact"] = (
                "OfferWatch  /  LEAD-B",
                "배송비 포함  100,000원",
            )
            display.PANEL["forecast_wrong"] = (
                "OfferWatch  /  LEAD-B",
                "배송비 포함  100,001원",
            )
            list(pool.map(lambda s: s.calibrate(prefix="forecast_"), screens.values()))
            doc = {
                "pricebuddy": setup,
                "store": ask("versions"),
                "templates": {k: s.templates for k, s in screens.items()},
                "servers": [
                    str(s.notify.GetServerInformation()[2]) for s in screens.values()
                ],
                "cases": [],
            }
            for i, case in enumerate(CASES):
                r = trial(ask, buddy, screens, pool, i, case)
                doc["cases"].append(r)
                print(
                    case,
                    [
                        [
                            x["db"]["key"],
                            x["db"]["price"],
                            x["db"]["title"],
                            "screen" in x,
                        ]
                        for b in r["reads"]
                        for x in b["users"]
                        if x["db"]["notified"]
                    ],
                    flush=True,
                )
                if smoke:
                    break
            doc["orders"] = ask("orders")
            return doc

    original = lab.service
    with (
        patch.dict(os.environ, {"NODE_PATH": ""}),
        patch.object(lab.runtime, "database", disk_db),
        patch.object(lab, "measure", experiment),
        patch.object(lab, "service", service),
    ):
        data = lab.run()
    check_source()
    need(signature == sources())
    return dict(data, writer="forecast", sources=signature)


if __name__ == "__main__":
    import sys

    need(sys.argv[1:] in ([], ["--smoke"]))
    data = run(bool(sys.argv[1:]))
    with tempfile.NamedTemporaryFile(
        prefix="ow-forecast-", suffix=".json", delete=False
    ) as f:
        f.write(
            (
                json.dumps(
                    data, sort_keys=True, ensure_ascii=False, separators=(",", ":")
                )
                + "\n"
            ).encode()
        )
        print(f.name, flush=True)
