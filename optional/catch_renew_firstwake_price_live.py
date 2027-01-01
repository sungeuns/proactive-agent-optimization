"""Change a single real WooCommerce SKU. Publish only the last observed Store API data."""

import random
import socket
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstwake_live as base
from . import catch_renew_firstwake_price_client as client

runtime = base.runtime
need, now, wait = base.need, base.now, base.wait
MODES = client.agent.MODES
WIRES = client.WIRES


def schedule(zone, start):
    pairs = [
        ["missClose", "repeat"],
        ["both", "control"],
        ["normal", "missOpen"],
        ["short", "lostShort"],
        ["over", "cancel"],
        ["repeatAgain", "last"],
    ]
    random.Random(8791 + int(zone == "UTC")).shuffle(pairs)
    cases = []
    for i, key in enumerate(k for pair in pairs for k in pair):
        target = start + i * 9000 + (1450, 3700, 2800, 4100)[i % 4]
        duration = 1400 if key in ("short", "lostShort") else 2800
        cases.append(
            {
                "case": key,
                "target": target,
                "restore": target + duration,
                "goal": {"cancel": 100000, "over": 95001}.get(key, 95000),
            }
        )
    return cases, {"price": 100000, "pages": {m: [] for m in MODES}}


class Handler(base.Handler):
    def do_GET(self):
        if not self.path.startswith("/item/"):
            super().do_GET()
            return
        bucket = self.path.split("/")[-1]
        _, kind = client.LANES[bucket]
        doc = self.server.plan
        p = doc["price"]
        doc["pages"][bucket].append([now(), p])
        self.answer(
            client.render(p, kind).encode(),
            "text/html" if kind == "html" else "application/ld+json",
        )


def quote(raw, at, stop):
    price, discount, fee, total, errors = raw[-1][0]
    need(
        raw[3] == [200]
        and not discount
        and not errors
        and price in (95000, 95001, 100000)
        and fee == 5000
        and price + fee == total
    )
    return {
        "store": "trial",
        "sku": "INBOX-0",
        "price": price,
        "fee": fee,
        "total": total,
        "stock": True,
        "quantity": 1,
        "currency": "KRW",
        "checked": at,
        "expires": min(stop, at + 1100),
        "errors": [],
    }


def drops(case, opening):
    if opening and case == "both":
        return 2
    return int(
        (opening and case in ("lostShort", "missOpen"))
        or (not opening and case == "missClose")
    )


def operate(s, cases, zone):
    seq = 0
    repeat = []

    def publish(c, opening):
        nonlocal seq
        key = c["case"]
        price = c["goal"] if opening else 100000
        event = c["open" if opening else "close"] = {}
        event["begin"] = now()
        if key != "cancel":
            need(s.call("price", price=price) == [price])
        event["saved"] = now()
        event["item"] = s.call("read")
        need(
            event["item"]["prices"] == [price]
            and event["item"]["terms"][:2] == [110000, 5000]
        )
        s.plan["price"] = price
        event["published"] = now()
        if key == "cancel":
            return
        seq += 1
        msg = {"store": "trial", "seq": seq, "at": event["published"]}
        miss = drops(key, opening)
        if not miss:
            for q in s.wires.values():
                q.put(msg)
        if miss < 2:

            def resend():
                event["again"] = now()
                for mode, q in s.wires.items():
                    if client.LANES[mode][0] == "twice":
                        q.put(msg)

            timer = threading.Timer(0.45, resend)
            timer.start()
            repeat.append(timer)

    for c in cases:
        print(zone, c["case"], file=sys.stderr, flush=True)
        wait(c["target"])
        publish(c, True)
        c["truth"] = s.call("fresh", slot=0, client="truth")
        c["confirmed"] = now()
        wait(c["restore"])
        publish(c, False)
    for t in repeat:
        t.join()
    wait(s.stop)


def series(ask, zone):
    result = {}

    def setup(zone, start):
        cases, doc = schedule(zone, start)
        result["pages"] = doc["pages"]
        return cases, doc

    # The two shipping study periodic fields are unused in the seller. Substitute only
    # the module (fresh client subprocess), the public feed, and the store trial here.
    with patch.multiple(
        base, Handler=Handler, quote=quote, schedule=setup, a=client, operate=operate
    ):
        return base.series(ask, zone) | result


def measure(zone):
    src = (runtime.HERE / "bootstrap.php").read_text()
    tag = "if ($role==='discovery') {"
    boot = "require ABSPATH.'wp-settings.php';"
    if src.count(tag) != 1 or src.count(boot) != 1:
        raise RuntimeError("Unexpected lab bootstrap")
    src = src.replace(
        boot,
        "if ($role==='firstinbox') $_SERVER['REQUEST_URI']='/wp-json/wc/store/v1/'.($input['op']==='read'?'products':'cart');\n"
        + boot,
    )
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "bootstrap.php").write_text(
            src.replace(
                tag, "if ($role==='firstinbox') require __DIR__.'/store.php';\n" + tag
            )
        )
        bridge = (
            Path(__file__).with_name("catch_renew_firstinbox_store.php").read_text()
        )
        for old, new in [
            ("function ib_cart($slot,$op)", "function ib_cart($slot,$op,$who)"),
            ('"/guest-$slot"', '"/guest-$slot-$who"'),
            (
                "ib_cart($input['slot'],$op)",
                "ib_cart($input['slot'],$op,$input['client'])",
            ),
            (
                "$out=[];",
                "ib_ok(wc_get_product($id)->is_in_stock() && wc_get_product($id)->get_sku()==='INBOX-0'); $out=[];",
            ),
        ]:
            need(bridge.count(old) == 1)
            bridge = bridge.replace(old, new)
        tag = "$op=$input['op'];"
        need(bridge.count(tag) == 1)
        extra = """
if ($op==='price') {
    $id=get_option('ow_ib_ids')[0];
    $p=wc_get_product($id);
    $p->set_sale_price((string)$input['price']);
    $p->set_price((string)$input['price']);
    ib_ok($p->save()===$id);
    ow_reply([(int)wc_get_product($id)->get_price()]);
}
"""
        (folder / "store.php").write_text(bridge.replace(tag, tag + extra))
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
        ):
            return series(ask, zone)


if __name__ == "__main__":
    if Path.cwd() != Path("/lab") or socket.if_nameindex() != [(1, "lo")]:
        raise RuntimeError("Use the isolated lab")
    for zone in ("UTC", "Asia/Seoul"):
        base.emit({"finished": measure(zone)})
