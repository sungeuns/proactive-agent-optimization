"""One independent agent on an isolated D-Bus, invisible to the regular desktop."""

import json
import os
import re
import runpy
import sys
import time
from http.client import HTTPConnection
from pathlib import Path

TITLE = "OfferWatch · 모의 할인 UTC"
BODY = "배송비 포함 90,000원 · save10"


def now():
    return time.time_ns() // 1_000_000


def run(d, plan):
    import dbus

    owner = runpy.run_path(str(d / "owner.py"))["Owner"](d / "watch.db")
    address = "unix:path=" + str(d / "bus")
    if (
        os.environ["DBUS_SESSION_BUS_ADDRESS"] != address
        or not re.fullmatch(r"/tmp/offer-screen-[\w-]+", str(d))
        or d.resolve() != d
        or d.stat().st_mode & 0o077
    ):
        raise ValueError("private lab required")
    bus = dbus.bus.BusConnection(address)
    service = "org.freedesktop.Notifications"
    peer = bus.get_name_owner(service)
    pid = dbus.Interface(
        bus.get_object("org.freedesktop.DBus", "/org/freedesktop/DBus"),
        "org.freedesktop.DBus",
    ).GetConnectionUnixProcessID(peer)
    if int(pid) != plan["renderer"]:
        raise RuntimeError("unexpected notification renderer")
    notify = dbus.Interface(
        bus.get_object(peer, "/org/freedesktop/Notifications"), service
    )
    start, end = plan["at"], plan["end"]
    revision = plan.get("rev", 1)
    receipt = None
    trace = {}

    def log(k):
        trace[k] = now() - start

    def call(path):
        c = HTTPConnection("127.0.0.1", plan["port"], timeout=3)
        try:
            c.request(
                "GET" if path == "read0" else "POST",
                plan["route"] + "/" + path,
                headers={"Origin": plan["origin"]},
            )
            r = c.getresponse()
            if r.status != 200:
                raise RuntimeError("local quote service unavailable")
            return json.loads(r.read(4096))
        finally:
            c.close()

    def quote():
        log("read")
        h = call("read0")["head"]
        if h != {
            "sku": "UTC",
            "code": "save10",
            "start": start,
            "end": end,
            "rev": revision,
        }:
            raise ValueError("offer mismatch")
        if owner.handle("status")["status"] != "checking" or now() + 480 >= end:
            return None
        log("ask")
        q = call("quote0")
        log("reply")
        return q

    def display(ttl):
        nonlocal receipt
        log("send")
        receipt = int(
            notify.Notify(
                "OfferWatch",
                dbus.UInt32(0),
                "",
                TITLE,
                BODY,
                dbus.Array([], signature="s"),
                dbus.Dictionary({"transient": dbus.Boolean(True)}, signature="sv"),
                dbus.Int32(ttl),
                timeout=0.4,
            )
        )
        log("accepted")
        return receipt

    log("ready")
    print("ready", flush=True)
    time.sleep(max(0, (start - now()) / 1000))
    outcome = owner.tick(start, end, quote, display, now, revision=revision)
    trace["status"] = outcome["status"]
    if receipt and not plan["timeout_only"]:
        while now() < end - 240 and owner.handle("status")["status"] != "stopped":
            time.sleep(0.035)
        try:
            notify.CloseNotification(receipt, timeout=0.2)
            log("close")
        except dbus.DBusException:
            log("close_unconfirmed")
    print(json.dumps(trace), flush=True)


if __name__ == "__main__":
    run(Path(os.environ["HOME"]), json.loads(sys.stdin.readline()))
