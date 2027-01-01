"""Bounded merchant and assistant exercise. No outside address or display API."""

import http.client
import os
import queue
import sqlite3
import ssl
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from optional import catch_signal_client as reader
from optional import catch_signal_lab as lab
from optional import catch_signal_stage as stage

wake, need, sync = reader.wake, reader.need, reader.sync
seller = sync.seller
SERIES, SKU = reader.SERIES, reader.SKU
now, until = reader.now, reader.until


class ReceiptOnly:
    def send(self, label, card):
        # Record the authorized outcome without fabricating an OS receipt.
        need(card["status"] == "local_card" and card["total"] == 99000)


class Checkout:
    """A fresh synthetic basket. Recompute total independently for each checkout."""

    def __init__(self):
        self.saved = 0
        self.fee = 0
        self.stamp = ""

    def check(self, obj, changed):
        if obj == {"op": "latest"}:
            return {
                "saved": self.saved,
                "sale": self.saved + 15000,
                "profile": seller.PROFILE,
                "series": SERIES,
                "sha256": self.stamp,
            }
        need(obj == {"op": "cart", "sku": SKU})
        at = now()
        fee = 6000 if changed else self.fee
        return {
            "sku": SKU,
            "stock": True,
            "unit": 95000,
            "fee": fee,
            "currency": "KRW",
            "quantity": 1,
            "total": 95000 + fee,
            "at": at,
            "end": now(),
            "until": self.saved + 15000,
        }

    def post(self, public, fee, services, drop=False):
        self.saved = now()
        self.fee = fee
        raw = sync.base.sample(self.saved // 1000, fee).replace(b"BOOK,", b"SKU0000,")
        proof = seller.publish(SERIES, public, raw)
        self.stamp = proof["sha256"]
        size = proof["bytes"]
        for service in services.values():
            service.app.refresh()
            need(len(service.app.current.raw) == size)
            revision = len(service.app.log)
            service.publish(revision, "drop" if drop else "normal")


def demo(root):
    folder = root / "merchant"
    folder.mkdir(mode=0o700)
    public = folder / "public.jsonl"
    origin = Checkout()
    channels = {
        "poll": "poll",
        "signal": "event",
        "repeat": "echo",
        "withdrawn": "echo",
        "higher_shipping": "echo",
    }
    with ExitStack() as stack:
        services = {}
        devices = {}
        for key, mode in channels.items():

            def check(obj, changed=key == "higher_shipping"):
                return origin.check(obj, changed)

            s = stack.enter_context(lab.host(SERIES, public, check))
            s.app = stage.Stage(SERIES, public)
            services[key] = s
            devices[key] = reader.Device(root, s, mode, key, 0, ReceiptOnly())
        origin.post(public, 4000, services)
        abort = threading.Event()
        with reader.transports(), ThreadPoolExecutor(len(devices)) as pool:
            start = (now() // 1000 + 1) * 1000
            jobs = {
                key: pool.submit(device.run, start, 8000, 1, abort)
                for key, device in devices.items()
            }
            try:
                until(start + 1030)
                origin.post(public, 7000, services)
                until(start + 1660)
                db = devices["withdrawn"].db
                need(wake.device.handle(db, ["withdraw"])["status"] == "withdrawn")
                until(start + 2030)
                origin.post(public, 4000, services, True)
                until(origin.saved + 200)
                for key, mode in channels.items():
                    if mode == "echo":
                        services[key].echo()
                # A later heartbeat recovers missing public data without reviving the sale.
                until(origin.saved + 2050)
                for key, mode in channels.items():
                    if mode in reader.STREAMS:
                        services[key].pulse()
                results = {key: j.result() for key, j in jobs.items()}
            finally:
                abort.set()
        outcomes = {}
        for key, record in results.items():
            service = services[key]
            service.online(False)
            need(service.drain())
            rows = record["rounds"][0]["changes"]
            last = rows[-1] if rows and rows[-1]["rev"] == 3 else {}
            quote = last.get("quote", {})
            step = quote or last.get("confirm") or last.get("watch", {})
            status = step.get("status", "hold")
            need(not last.get("id"))
            if record["last"] == 3:
                need(devices[key].copy.read_bytes() == public.read_bytes())
            if key in ("withdrawn", "higher_shipping"):
                need(status != "local_card")
            outcomes[key] = {
                "status": status,
                "lines": record["last"],
                "total": quote.get("total"),
                "after_save_ms": last["received"] - origin.saved if last else None,
                "sync": service.stats()["sync"],
            }
        return {
            "status": "demo",
            "synthetic": True,
            "displayed": False,
            "orders": 0,
            "paths": outcomes,
        }


def inspect_history(series, raw):
    meta = wake.source.metadata(raw, series)
    need(meta["lines"] >= 2 and meta["end"] <= now() // 1000)
    return meta


def replay(root, series, raw, destination=None):
    """Read only the first revision, suppress the new hint, then recover by echo."""
    meta = inspect_history(series, raw)
    first = raw[: raw.index(b"\n") + 1]
    home = root / "agent"
    path = root / "public.jsonl"
    path.write_bytes(first)
    with lab.host(series, path, None) as service:
        service.trust(home)
        service.app = stage.Stage(series, path)
        service.app.refresh()
        service.publish(1)
        # The CLI accepts arbitrary locally selected series, unlike the fixed
        # SKU lab. Use the existing verifier and a separate SSE connection.
        _, _, host, port, ca = sync.settings(home, True)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.hostname_checks_common_name = False
        ctx.load_verify_locations(cadata=ca.decode("ascii"))
        conn = http.client.HTTPSConnection(host, port, context=ctx, timeout=3)
        try:
            conn.request("GET", "/events", headers={"Cache-Control": "no-store"})
            with conn.getresponse() as response:
                need(
                    response.status == 200
                    and response.headers.get_all("Content-Type")
                    == ["text/event-stream"]
                )
                need(reader.frame(response) == 1)
                initial = sync.sync(home, lab=True)
                need(initial["lines"] == 1 and (home / sync.COPY).read_bytes() == first)
                path.write_bytes(raw)
                service.app.refresh()
                service.publish(meta["lines"], "drop")
                service.echo()
                need(reader.frame(response) == meta["lines"])
                recovered = sync.sync(home, lab=True)
                replica = (home / sync.COPY).read_bytes()
                need(recovered["sha256"] == meta["sha256"] and replica == raw)
        finally:
            conn.close()
        service.online(False)
        need(service.drain())
        cost = service.stats()
        need(cost["sync"] == 2 and cost["frames"] == 2 and cost["check"] == 0)
        if destination is not None:
            install_new(destination, replica)
        return {
            "status": "recovered",
            "displayed": False,
            "checkouts": 0,
            "lines": meta["lines"],
            "added": meta["lines"] - 1,
            "end": meta["end"],
            "sha256": meta["sha256"],
            "public_bytes": meta["bytes"],
            "tls_bytes": cost["bytes"],
        }


def assemble(series, paths):
    """Validate a complete dated batch before returning any public bytes."""
    wake.name(series, wake.SERIES)
    need(2 <= len(paths) <= wake.ring.follow.MAX_LINES)
    snapshots = {}
    roster = None
    horizon = now() // 1000
    for name in paths:
        path = Path(name).absolute()
        need(path.lstat().st_size <= seller.feed.LIMIT)
        at, totals, products = seller.parse(wake.source.load(path))
        need(at <= horizon and at not in snapshots)
        if roster is None:
            roster = products
        need(roster == products)
        snapshots[at] = totals
    body = bytearray()
    previous = []
    for at, totals in sorted(snapshots.items()):
        last = [[at, totals]]
        body.extend(seller.pages.publish(series, previous + last))
        body.append(10)
        need(len(body) <= seller.MAX_FILE)
        previous = last
    raw = bytes(body)
    need(wake.source.metadata(raw, series)["lines"] == len(paths))
    return raw


def new_path(target):
    path = Path(target).absolute()
    need(path.resolve() == path and not path.name.startswith("."))
    need(path.suffix == ".jsonl" and not os.path.lexists(path))
    return path


def install_new(target, raw):
    path = new_path(target)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        seller.install(directory, path, b"", raw)
        need(wake.source.load(path) == raw)
    finally:
        os.close(directory)


def save(series, target, paths):
    """Install one complete public export without replacing any prior name."""
    path = new_path(target)
    try:
        raw = assemble(series, paths)
    except ValueError:
        # Explain the common recoverable case on this explicit local command.
        # Never send filenames, prices or timestamps into the export pipeline.
        if 2 <= len(paths) <= wake.ring.follow.MAX_LINES:
            seen = {}
            for n, name in enumerate(paths, 1):
                item = Path(name).absolute()
                need(item.lstat().st_size <= seller.feed.LIMIT)
                at, _, _ = seller.parse(wake.source.load(item))
                if at in seen:
                    print("duplicate_time", at, seen[at], n, file=sys.stderr)
                    break
                seen[at] = n
        raise
    install_new(path, raw)
    return {"status": "saved", **wake.source.metadata(raw, series)}


def run():
    try:
        args = sys.argv[1:]
        if args[:1] == ["export"]:
            _, series, *paths = args
            sys.stdout.buffer.write(assemble(series, paths))
            return
        if args[:1] == ["save"]:
            _, series, target, *paths = args
            wake.emit(save(series, target, paths))
            return
        if len(args) == 2 and args[0] == "inspect":
            data = inspect_history(args[1], wake.device.read(seller.MAX_FILE))
            wake.emit({"status": "checked", **data})
            return
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            if args == ["demo"]:
                result = demo(root)
            elif args[:1] == ["trial"]:
                _, series, *paths = args
                result = replay(root, series, assemble(series, paths))
            elif len(args) == 3 and args[0] == "restore":
                target = new_path(args[2])
                result = replay(
                    root, args[1], wake.device.read(seller.MAX_FILE), target
                )
            else:
                need(len(args) == 2 and args[0] == "replay")
                wake.name(args[1], wake.SERIES)
                result = replay(root, args[1], wake.device.read(seller.MAX_FILE))
        wake.emit(result)
    except PermissionError:
        print("hold permission", file=sys.stderr)
        raise SystemExit(2) from None
    except (*reader.FAIL, queue.Empty, sqlite3.Error, RuntimeError, AttributeError):
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    run()
