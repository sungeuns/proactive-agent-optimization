"""Autonomous WooCommerce seller wake-up and a separate persistent agent process."""

import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from pathlib import Path
from select import select
from unittest.mock import patch

from tools import lantern_tap as tap

from . import lantern_peak_run as prev
from . import lantern_tap_shop as shop
from .lantern_peak_run import ROOT, WATCH, base, canonical, need, now, recorded, wait

# One manager request per row, no future timestamps sent except a real ending
# set by the shop. The final None consumes a timer rather than a shop update.
PLAN = (
    (95000, 7000, 200000, "auto"),
    (95000, 5000, 200000, "auto"),
    (95000, 4000, 200000, "auto"),
    (95000, 4000, 200000, "resave"),
    (95000, 5001, 200000, "auto"),
    (95000, 3000, 200000, "auto"),
    (95000, 7000, 200000, "auto"),
    (93000, 9000, 200000, "auto"),
    (93000, 6000, 200000, "auto"),
    (92000, 6000, 200000, "auto"),
    (97000, 6000, 200000, "auto"),
    (97000, 6000, 96000, "auto"),
    (97000, 0, 200000, "auto"),
    (99000, 3000, 200000, "auto"),
    (96000, 3000, 200000, "auto"),
    (95000, 3000, 200000, "auto"),
    (98000, 3000, 200000, "auto"),
    (97000, 3000, 200000, "auto"),
    (99000, 3000, 200000, "auto"),
    (96000, 3000, 200000, "expires"),
    None,
)
MODES = ("all", "current", "boundary", "pair", "every")
LIMIT = 100000
CLI = ROOT / "tools/lantern_tap_watch.py"


def sources():
    return shop.lab.sources() | {
        p: base.digest((ROOT / p).read_bytes())
        for p in (
            "woocommerce/offerwatch-tag/tap.php",
            "woocommerce/offerwatch-tag/tap-signal.php",
            "tools/lantern_tap_plugin.py",
            "tools/lantern_tap.py",
            "tools/lantern_tap_watch.py",
            "optional/lantern_tap_run.py",
            "optional/lantern_tap_shop.py",
            "optional/lantern_tap.php",
            "optional/woo/fixture.php",
            "optional/woo/patch.php",
            "research/lantern-tap-plan.ko.md",
        )
    }


class Agent:
    def __init__(self, folder):
        self.proof = folder / "cart.json"
        self.prefix = [sys.executable, "-I", "-B", CLI, folder / "device.db", "demo"]
        need(self.call("join", *WATCH[1:], LIMIT) == {"watching": True})
        self.proc = subprocess.Popen(
            [*self.prefix, "stream"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        )

    def call(self, *args):
        return json.loads(
            subprocess.check_output([*self.prefix, *map(str, args)], timeout=5)
        )

    def deliver(self, msg):
        self.proc.stdin.write(tap.encode(msg) + b"\n")
        self.proc.stdin.flush()
        need(select([self.proc.stdout], [], [], 4)[0])
        return json.loads(self.proc.stdout.readline())

    def confirm(self, seq, after):
        self.proof.write_bytes(canonical({"shop": "demo", "seq": seq, "cart": after}))
        return self.call("confirm", self.proof)

    def close(self):
        self.proc.stdin.close()
        self.proc.stdout.close()
        need(self.proc.wait(timeout=5) == 0)
        need(self.call("withdraw") == {"watching": False})


def consume(stream, agent):
    # This worker starts before the next manager request. It never sees PLAN.
    event = next(stream)
    if event["notice"]:
        event["agent"] = recorded(agent.deliver, event["notice"])
    return event


def observe(site, agent, pool, screens, smoke):
    rows = []
    last = {}
    with closing(tap.events(site.dir, site.read, 60)) as stream:
        future = None
        for i, edit in enumerate(PLAN[:4] if smoke else PLAN):
            start = now()
            row = {"at": start, "actions": {}}
            if edit:
                row["edit"] = recorded(site.apply, *edit)
            if future is None:
                need(i == 0)
                future = pool.submit(consume, stream, agent)
            event = row["event"] = future.result(timeout=10)
            need(
                event["cause"] == ("start" if not i else "signal" if edit else "timer")
            )
            rec = event["read"]
            close = start + 5000
            if edit and edit[-1] == "expires":
                need(row["edit"][1]["end"] * 1000 > close)
            if not edit:
                close = event["start"] + 5000
            row["close"] = close
            row["truth"] = recorded(site.cart)
            truth = tap.peak.core.cart.receipt(row["truth"][1]["after"])
            need(truth["unit"] == rec["unit"] and truth["shipping"] == rec["fee"])
            if rec["status"] in ("first", "change"):
                row["page"] = recorded(site.page)
                page = tap.peak.core.cart.read_card(row["page"][1].encode(), "LOC01")
                need(all(truth[k] == v for k, v in page.items()))
            jobs = []
            for k in MODES[i % 5 :] + MODES[: i % 5]:
                if k == "all":
                    if "page" not in row:
                        continue
                elif not event["notice"]:
                    continue
                if k == "pair":
                    hit = event["agent"][1]["check"]
                else:
                    price = tap.peak.core.cart.read_card(
                        row["page"][1].encode(), "LOC01"
                    )["total"]
                    hit = bool(
                        i
                        and price <= LIMIT
                        and (
                            last[k] > LIMIT
                            or k == "every"
                            or (k == "boundary" and price == LIMIT)
                        )
                    )
                    last[k] = price
                action = row["actions"][k] = {"hit": hit}
                if hit:
                    cart = action["cart"] = recorded(site.cart)
                    if k == "pair":
                        claim = action["claim"] = recorded(
                            agent.confirm, event["notice"]["seq"], cart[1]["after"]
                        )
                        amount = claim[1]["matched_krw"]
                    else:
                        receipt = tap.peak.core.cart.receipt(cart[1]["after"])
                        need(all(receipt[f] == v for f, v in page.items()))
                        amount = receipt["total"]
                    need(amount <= LIMIT and now() + 950 < close)
                    jobs.append(
                        (
                            action,
                            pool.submit(
                                prev.store.shared.show,
                                screens[k],
                                f"LOC01-{amount}",
                                close,
                            ),
                        )
                    )
            row["finish"] = now()
            need(row["finish"] < close)
            wait(close)
            for action, job in jobs:
                action["screen"] = job.result(timeout=4)
            rows.append(row)
            print(
                i,
                rec["rev"],
                tap.total(rec),
                rec["status"],
                event["cause"],
                row["finish"] - start,
                [k for k, v in row["actions"].items() if v["hit"]],
                flush=True,
            )
            if i + 1 < (4 if smoke else len(PLAN)):
                future = pool.submit(consume, stream, agent)
    return rows


def outage(site, agent):
    # Unwatched item, then a missed wake while the listener is offline.
    result = {"other": site.apply(94000, 5000, 200000, "other")}
    result["unchanged"] = site.read()
    result["during"] = site.apply(95000, 4000, 200000, "auto")

    def reconnect():
        with closing(tap.events(site.dir, site.read)) as run:
            return next(run)

    result["before_crash"] = reconnect()
    result["resume"] = reconnect()
    msg = result["resume"]["notice"]
    if not msg:
        raise ValueError("No resumed notice", result)
    result["deliver"] = recorded(agent.deliver, msg)
    proof = result["cart"] = recorded(site.cart)
    result["confirm"] = recorded(agent.confirm, msg["seq"], proof[1]["after"])
    result["after"] = reconnect()
    result["repeated"] = recorded(agent.deliver, result["after"]["notice"])
    result["unread"] = [
        site.apply(96000, 5000, 200000, "auto"),
        site.apply(94000, 4000, 200000, "auto"),
    ]
    try:
        site.read()
    except ValueError:
        raw = site.run(
            shop.wp.PHAR,
            "--skip-packages",
            "--no-color",
            "eval",
            r"echo wp_json_encode(OfferWatch\Tag\tap_read(10));",
            guest=True,
        )
        result["gap"] = json.loads(raw)
        need(result["gap"] == {"status": "hold"})
        return result
    raise ValueError("Expected an incomplete-history stop")


def measure(smoke=False):
    sig = sources()
    with (
        patch.dict(base.display.PANEL, prev.PANELS),
        shop.isolated() as site,
        tempfile.TemporaryDirectory() as work,
        closing(Agent(Path(work))) as agent,
        ExitStack() as stack,
    ):
        pool = stack.enter_context(ThreadPoolExecutor(7))
        screens = {k: stack.enter_context(base.display.desktop()) for k in MODES}
        list(pool.map(prev.calibrate, screens.values()))
        data = {
            "sources": sig,
            "package": base.digest(shop.plugin.package()),
            "activation": site.activation,
            "store": site.initial,
            "templates": {k: s.templates for k, s in screens.items()},
        }
        data["rows"] = observe(site, agent, pool, screens, smoke)
        if not smoke:
            data["resumption"] = outage(site, agent)
        data["orders"] = site.apply("orders")
        need(sig == sources())
        return data


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--smoke"]))
    result = measure(bool(sys.argv[1:]))
    with tempfile.NamedTemporaryFile(
        prefix="ow-tap-", suffix=".json", delete=False
    ) as file:
        file.write(canonical(result))
        print(file.name)
