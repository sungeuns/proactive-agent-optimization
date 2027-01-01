"""An isolated real store -> broker -> Node-RED -> cart -> display rehearsal."""

import argparse
import json
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic_ns, time

from optional.mqtt_node_lab import CHECK_FLOW, SCRIPT, TOPIC, running, wait
from tools.mqtt_watch import check, encode, notice

OUT = CHECK_FLOW.parents[2] / "results/mqtt-journey.json"


def ms():
    return monotonic_ns() // 1_000_000


@contextmanager
def client(work, site, modules):
    flow = json.loads(CHECK_FLOW.read_bytes())
    for node in flow:
        if node["type"] == "tab":
            node["disabled"] = False
        if node["type"] == "mqtt-broker":
            check(node["broker"] == "127.0.0.1")
            node["port"] = str(site.port)
            secret = {
                node["id"]: {"user": "reader", "password": site.credentials["reader"]}
            }
    (work / "flows.json").write_text(json.dumps(flow))
    credential_file = work / "flows_cred.json"
    credential_file.write_text(json.dumps(secret))
    credential_file.chmod(0o600)
    trace = work / "observed.jsonl"
    trace.write_bytes(b"")
    log = work / "node.log"
    env = {
        "HOME": str(work),
        "TMPDIR": str(work),
        "PATH": "/usr/bin:/bin",
        "NODE_RED_DISABLE_TELEMETRY": "true",
        "NODE_PATH": str(modules),
        "OFFERWATCH_DISK_READY": "1",
    }
    with running(
        [shutil.which("node"), SCRIPT, work, "checkpoint", str(site.port)],
        work,
        env,
        log,
    ) as child:
        pos = 0

        def read():
            nonlocal pos
            wait(child, lambda: len(trace.read_text().splitlines()) > pos, log)
            line = trace.read_text().splitlines()[pos]
            pos += 1
            return json.loads(line)

        yield read
    check(len(trace.read_text().splitlines()) == pos)


def measure(modules):
    from optional.mqtt_lab import Link, broker
    from optional.native_display import PANEL, desktop
    from pao.core import Agent
    from pao.demo import offer
    from tools.basket_choice import verify_quote

    from .mqtt_origin import lab

    events = []
    screens = []
    transport = []
    origin = []
    start = ms()

    def clock():
        return int(time())

    until = clock() + 120
    with (
        TemporaryDirectory(prefix="ow-nodered-", dir="/tmp") as temp,
        lab() as ask,
        broker() as site,
        Link(site, "sell0000", seller=True) as seller,
        desktop() as screen,
    ):
        root = Path(temp)
        work = root / "checkpoint"
        work.mkdir()
        PANEL["cart"] = (
            "OfferWatch   /   LAMP · save10",
            "쿠폰과 배송비 포함   95,000원",
        )
        blank = screen.stable()
        ref = screen.send("cart")
        target = screen.stable(blank)
        screen.close(ref)
        check(screen.stable(target) == blank)

        def store(op, mode="on", **extra):
            return ask("origin", op=op, mode=mode, **extra)

        lamp = ask("seed", items=[{"sku": "LAMP", "price": 110000}])["ids"]["LAMP"]
        store("prepare")

        def recover(op, mode="on"):
            change = store(op, mode)
            hint = store("check")
            cached = store("pending")["notice"]
            scan = store("scan")
            item = store("pending")["notice"]
            origin.append([op, mode, change["stopped"], hint, scan, cached, item])
            return item

        def send(item, ack=True):
            rc = seller.send(TOPIC, encode(item), True)
            confirmed = store("ack", rev=item["rev"])["accepted"] if ack else False
            check(confirmed == ack)
            transport.append([item["rev"], rc, confirmed])

        def grant(index):
            def agent():
                return Agent(root / f"grant-{index}.db", clock)

            a = agent()
            first = offer(1, 110000, sku="LAMP")
            sid = a.propose(
                first,
                "private",
                approved=True,
                ceiling=100000,
                kind="price",
                expires=until,
            )
            check(a.decide(sid, first, 1, "init", activate=True) == "duplicate")
            return agent, sid

        def observe(label, read, grant):
            event = read()
            create, sid = grant
            a = create()
            status = a.watch(sid)["state"]
            cart = None
            if status == "active" and event["event"] == "recheck":
                raw = ask("rest", id=lamp, coupon="save10")
                cart = verify_quote(raw, "LAMP", 110000, 15000, "required")[1]
                if cart == event["amount"] and cart <= 100000:
                    deal = offer(event["rev"], cart, sku="LAMP", until=until)
                    check(a.decide(sid, deal, event["rev"], "save10") == "recorded")
                    check(
                        create().decide(sid, deal, event["rev"], "save10") == "inactive"
                    )
                    check(len(create().receipts()) == 1)
                    requested = ms() - start
                    ref = screen.send("cart")
                    shown = screen.stable(blank)
                    seen = ms() - start
                    check(shown == target and clock() < until)
                    screen.close(ref)
                    check(screen.stable(target) == blank)
                    screens.append([label, requested, seen, shown])
            check(screen.snapshot() == blank)
            events.append([label, event, status, cart])

        a = grant(1)
        send(recover("approve"))
        with client(work, site, modules) as read:
            observe("first", read, a)
        send(recover("add", "exit"))
        with client(work, site, modules) as read:
            observe("return", read, a)
        with client(work, site, modules) as read:
            observe("restart", read, a)
            b = grant(2)
            send(recover("remove"))
            observe("back", read, b)
            old = recover("add", "exit")
            latest = recover("remove", "off")
            check(old["rev"] + 1 == latest["rev"])
            send(latest)
            observe("skip-stale", read, b)
            send(old, False)
            observe("old", read, b)
            send(latest, False)
            observe("restore", read, b)
            b[0]().revoke(b[1])
            send(recover("add"))
            observe("opt-out", read, b)
            send(recover("revoke", "off"))
            observe("withdrawn", read, b)

        c = grant(3)
        with client(work, site, modules) as read:
            observe("closed", read, c)
            send(recover("approve"))
            observe("next", read, c)
        result = {
            "events": events,
            "screens": screens,
            "origin": origin,
            "transport": transport,
            "versions": ask("versions"),
            "orders": ask("orders")["count"],
            "calibration": [blank, target],
            "elapsed": ms() - start,
        }
        check(clock() < until)
        return result


def audit(data):
    actions = [
        ("approve", "on", 110000, 1),
        ("add", "exit", 95000, None),
        ("remove", "on", 110000, 3),
        ("add", "exit", 95000, None),
        ("remove", "off", 110000, 4),
        ("add", "on", 95000, 6),
        ("revoke", "off", 0, None),
        ("approve", "on", 95000, 8),
    ]
    check(data["orders"] == 0 and data["versions"]["woocommerce"] == "11.4.1")
    for i, ((op, mode, amount, pending), row) in enumerate(
        zip(actions, data["origin"], strict=True), 1
    ):
        check(row[:3] == [op, mode, mode == "exit"])
        check(row[3]["hint"] == (mode == "on"))
        check(row[4]["rev"] == i and row[4]["pending"])
        check(
            row[5]
            == (
                notice(pending, actions[pending - 1][2], 2053900800)
                if pending
                else None
            )
        )
        check(row[6] == notice(i, amount, 2053900800))
    check(
        data["transport"]
        == [
            [v, 16 if i < 2 else 0, i not in (4, 5)]
            for i, v in enumerate((1, 2, 3, 5, 4, 5, 6, 7, 8))
        ]
    )
    expected = [
        ("first", "over", 1),
        ("return", "recheck", 2),
        ("restart", "seen", 2),
        ("back", "over", 3),
        ("skip-stale", "over", 5),
        ("old", "seen", 5),
        ("restore", "seen", 5),
        ("opt-out", "recheck", 6),
        ("withdrawn", "withdrawn", 7),
        ("closed", "seen", 7),
        ("next", "recheck", 8),
    ]
    for (name, outcome, v), record in zip(expected, data["events"], strict=True):
        state = "active"
        if name == "restart":
            state = "complete"
        if name in ("opt-out", "withdrawn"):
            state = "revoked"
        item = {
            "rev": v,
            "event": outcome,
            "retained": name in ("first", "return", "restart", "closed"),
        }
        if outcome == "recheck":
            item["amount"] = 95000
        check(
            record == [name, item, state, 95000 if name in ("return", "next") else None]
        )
    blank, target = data["calibration"]
    check(blank != target and len(target) == len(blank) == 64)
    last = 0
    for name, (key, requested, seen, image) in zip(
        ("return", "next"), data["screens"], strict=True
    ):
        check(key == name and last < requested <= seen < data["elapsed"] < 120000)
        check(image == target)
        last = seen
    return {
        "deliveries": len(data["events"]),
        "rechecks": 2,
        "screens": len(data["screens"]),
        "orders": 0,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--modules",
        type=Path,
        help="optional isolated Node-RED node_modules for a new run",
    )
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    if args.save and (not args.modules or OUT.exists()):
        parser.error("save requires a fresh result location and Node-RED")
    data = (
        measure(args.modules.resolve())
        if args.modules
        else json.loads(OUT.read_bytes())
    )
    print(audit(data))
    if args.save:
        with OUT.open("x") as f:
            f.write(json.dumps(data, sort_keys=True, indent=2) + "\n")
    elif args.modules:
        original = json.loads(OUT.read_bytes())
        check(audit(original) == audit(data))
        for k in ("events", "transport", "origin", "versions"):
            check(original[k] == data[k])
        print("Same origin revisions, transmissions and decisions in a new store")
