"""Disposable MQTT subscriber for the loopback experiment. Only stdin carries credentials."""

import json
import os
import sqlite3
import sys
import time

from tools.lantern_persist import Inbox


def run(args):
    import paho.mqtt

    from .mqtt_lab import HOST, Count, check, mqtt

    def now():
        return time.time_ns() // 1000000

    check(paho.mqtt.__version__ == "2.1.0")
    log = {
        "start": now(),
        "steps": [],
        "session": None,
        "version": paho.mqtt.__version__,
    }
    action, mode, topic = args["action"], args["mode"], args["topic"]
    first = action not in ("resume", "clean")
    manual = mode == "manual"
    sync = mode not in ("ram", "manual")
    db = sqlite3.connect(args["file"])
    check(db.execute("PRAGMA synchronous").fetchone()[0] >= 2)
    box = Inbox(db, mode)
    pending = []
    barriers = []

    def mark(event, *details):
        log["steps"].append([now(), event, *details])

    class Tap(Count):
        def _sock_send(self, buf):
            n = super()._sock_send(buf)
            if buf[0] == 0x40:
                check(n == len(buf) == 4 and buf[1] == 2)
                mark("ack", int.from_bytes(buf[2:], "big"))
            return n

    c = Tap(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=args["name"],
        protocol=mqtt.MQTTv5,
        manual_ack=manual,
        reconnect_on_failure=False,
    )

    def finish(cut=False):
        if not cut:
            db.close()
            check(c.disconnect() == 0)
        log.update(finish=now(), sent=c.sent, received=c.received)
        print(json.dumps(log), flush=True)
        if cut:
            os._exit(70)

    def connect(client, userdata, flags, reason, props):
        check(reason.value == 0)
        log["session"] = bool(flags.session_present)
        mark("connect")
        if first:
            check(client.subscribe(topic, 1)[0] == 0)

    def subscribed(client, userdata, mid, reasons, props):
        check([r.value for r in reasons] == [1])
        barriers.append(mid)
        mark("sub", mid)

    def save():
        mark("commit", box.receive(1))
        if action == "commit":
            finish(True)

    def receive(client, userdata, msg):
        check(
            msg.topic == topic
            and msg.payload == b"1"
            and msg.qos == 1
            and not msg.retain
        )
        check(not pending)
        pending.append(msg.mid)
        mark("message", msg.mid, bool(msg.dup))
        if action in ("before", "reset_before"):
            finish(True)
        if sync:
            save()
        mark("return")

    def drive(until):
        end = time.monotonic() + 12
        while not until():
            check(c.loop(timeout=0.02) == 0 and time.monotonic() < end)

    def barrier():
        rc, marker = c.subscribe(topic + "/barrier", 1)
        check(rc == 0)
        drive(lambda: marker in barriers)

    c.on_connect, c.on_subscribe, c.on_message = connect, subscribed, receive
    c.username_pw_set("reader", args["password"])
    opts = mqtt.Properties(mqtt.PacketTypes.CONNECT)
    opts.SessionExpiryInterval = 60
    c.connect(
        HOST,
        args["port"],
        keepalive=30,
        clean_start=action != "resume",
        properties=opts,
    )
    drive(lambda: bool(barriers) if first else log["session"] is not None)
    if first:
        print("ready", flush=True)
        if action == "offline":
            return finish()
        drive(lambda: bool(pending))
    else:
        barrier()
        end = time.monotonic() + 0.12
        drive(lambda: time.monotonic() >= end)
    if pending:
        if action in ("returned", "reset_returned"):
            barrier()
            finish(True)
        if not sync:
            save()
        if manual:
            check(c.ack(pending[0], 1) == 0)
        barrier()
        if action == "acked":
            finish(True)
    finish()


if __name__ == "__main__":
    run(json.loads(sys.stdin.readline()))
