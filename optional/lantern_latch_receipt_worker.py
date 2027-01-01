"""One isolated desktop attempt with a disposable requester and renderer."""

import os
import re
import select
import sys
import time
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import lantern_latch_continue as follow
from tools import lantern_latch_receipt as receipt

f = follow.f
need = f.need
SERVICE = "org.freedesktop.Notifications"
POLICIES = ("once", "after", "owner_once", "owner_after")
FAULTS = (
    "none",
    "caller_before",
    "caller_after",
    "owner_before",
    "owner_after",
    "caller_done",
)
LEASE = 570


def report(stage, **fields):
    sys.stdout.buffer.write(f.encode({"stage": stage, **fields}) + b"\n")
    sys.stdout.buffer.flush()


def interrupt(code):
    report("exit", at=f.now(), pid=os.getpid(), code=code)
    os._exit(code)


def read_line():
    raw = sys.stdin.buffer.readline(f.MAX + 1)
    need(raw.endswith(b"\n") and len(raw) <= f.MAX)
    return raw


def request(outgoing, stop):
    """Read the sole request here. No renderer state or D-Bus handle is inherited."""
    outgoing.write(b"R")
    outgoing.flush()
    ready = select.select([stop, sys.stdin.buffer], [], [], 30)[0]
    if stop in ready or not ready:
        return
    outgoing.write(read_line())
    outgoing.close()
    code = os.read(stop, 1)
    if code and code != b"\0":
        need(code[0] in (71, 72, 73))
        interrupt(code[0])


class Caller:
    """Simulate the caller dying while retaining a separately scheduled renderer."""

    def __init__(self, separate):
        self.pid = os.getpid()
        self.stop = None
        if separate:
            owner, caller = os.pipe()
            stop, signal = os.pipe()
            self.pid = os.fork()
            if self.pid == 0:
                os.close(owner)
                os.close(signal)
                try:
                    request(os.fdopen(caller, "wb"), stop)
                except (OSError, ValueError):
                    os._exit(74)
                os._exit(0)
            os.close(caller)
            os.close(stop)
            self.stop = signal
            self.incoming = os.fdopen(owner, "rb")
            need(self.incoming.read(1) == b"R")

    def receive(self):
        if self.stop is None:
            return read_line()
        raw = self.incoming.read(f.MAX + 1)
        need(raw.endswith(b"\n") and len(raw) <= f.MAX)
        return raw

    def finish(self, code=0):
        if self.stop is None:
            return
        stop, self.stop = self.stop, None
        try:
            os.write(stop, bytes([code]))
        finally:
            os.close(stop)
            self.incoming.close()
            _, status = os.waitpid(self.pid, 0)
        need(os.waitstatus_to_exitcode(status) == code)

    def fault(self, target, code):
        if target == "caller" and self.stop is not None:
            self.finish(code)
        else:
            self.finish()
            interrupt(code)


def connect(pid):
    import dbus

    home = Path(os.environ["HOME"])
    address = os.environ["DBUS_SESSION_BUS_ADDRESS"]
    need(sys.flags.isolated and pid > 1)
    need(re.fullmatch(r"/tmp/offer-screen-[a-zA-Z0-9_-]+", str(home)))
    need(home.resolve() == home and home.stat().st_uid == os.getuid())
    need(address == "unix:path=" + str(home / "bus") and (home / "bus").is_socket())
    bus = dbus.bus.BusConnection(address)
    owner = bus.get_name_owner(SERVICE)
    daemon = dbus.Interface(
        bus.get_object("org.freedesktop.DBus", "/org/freedesktop/DBus"),
        "org.freedesktop.DBus",
    )
    need(int(daemon.GetConnectionUnixProcessID(owner, timeout=2)) == pid)
    obj = bus.get_object(owner, "/org/freedesktop/Notifications")
    notify = dbus.Interface(obj, SERVICE)
    properties = dbus.Interface(obj, "org.freedesktop.DBus.Properties")

    def allowed():
        return bus.get_name_owner(SERVICE) == owner and not bool(
            properties.Get("org.dunstproject.cmd0", "paused", timeout=2)
        )

    def send():
        return int(
            notify.Notify(
                "OfferWatch",
                dbus.UInt32(0),
                "",
                "LOC01  /  63122",
                "비회원 예시  99,000원",
                dbus.Array([], signature="s"),
                dbus.Dictionary({"transient": dbus.Boolean(True)}, signature="sv"),
                dbus.Int32(LEASE),
                timeout=2,
            )
        )

    return bus, allowed, send


def attempt(path, policy, caller, allowed, send):
    report("ready", requester=caller.pid, renderer=os.getpid())
    record = f.parse(caller.receive())
    f.fields(record, "fault notice request")
    fault = record["fault"]
    need(fault in FAULTS)
    target, _, point = fault.partition("_")

    def emit(card):
        need(card["sku"] == "LOC01" and card["sample_krw"] == 99000)
        report("before", at=f.now())
        if point == "before":
            caller.fault(target, 71)
        need(allowed())
        now = f.now()
        need(now < card["start_before_ms"] and now + 620 < card["use_before_ms"])
        identifier = send()
        report("notified", at=f.now(), id=identifier)
        if point == "after":
            time.sleep(0.085)
            caller.fault(target, 72)
        return True

    args = path, record["notice"], record["request"]
    if policy.endswith("once"):
        result = receipt.deliver(*args, emit, allowed=allowed)
    else:
        card, result = receipt.preview(*args, allowed=allowed)
        if card and emit(card):
            follow.handle(path, "ack", {"through": card["through"]})
            result = result | {"status": "accepted"}
    if point == "done":
        caller.fault(target, 73)
    caller.finish()
    report("result", at=f.now(), result=result)


def main():
    path, policy, pid = sys.argv[1:]
    need(policy in POLICIES)
    caller = Caller(policy.startswith("owner_"))
    try:
        bus, allowed, send = connect(int(pid))
        try:
            attempt(Path(path), policy, caller, allowed, send)
        finally:
            bus.close()
    finally:
        caller.finish()


if __name__ == "__main__":
    main()
