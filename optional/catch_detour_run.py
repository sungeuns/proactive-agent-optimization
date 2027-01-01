"""Timed WooCommerce and per-device display experiment. Requires the isolated lab."""

import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from . import catch_detour_lab as wire
from . import catch_detour_shop as commerce
from . import catch_signal_run as signal
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

reader, device, display = wire.reader, wire.device, signal.display
wake, now, until, SKU, SERIES = (
    device.wake,
    device.now,
    device.until,
    device.SKU,
    device.SERIES,
)
PLAN = ROOT / "research/catch-detour-plan.ko.md"
FILE = ROOT / "results/measured/catch-detour.json"
ARMS = ("primary", "html", "api", "html-pair", "api-pair")
SLOTS = (80, 360, 640, 920, 1200)
CASES = [
    (case, kind, lag)
    for j, lag in enumerate(SLOTS)
    for kind in (("item", "fee") if j % 2 == 0 else ("fee", "item"))
    for case in (("seen", "sleep") if (j + (kind == "fee")) % 2 else ("sleep", "seen"))
]
CASES.extend(
    (case, kind, lag)
    for lag in (360, 920)
    for kind in ("item", "fee")
    for case in ("normal", "both")
)
CASES.extend(
    (case, kind, 360)
    for kind in ("fee", "item")
    for case in ("flat", "withdraw", "cart")
)
ELIGIBLE = {"seen", "sleep", "normal", "both"}


def sources():
    return {
        "prior": digest(canonical(signal.sources())),
        "php": commerce.sources(),
        "plan": digest(PLAN.read_bytes()),
        "collector": digest(Path(__file__).read_bytes()),
        **{
            m.__name__: digest(Path(m.__file__).read_bytes())
            for m in (
                reader,
                commerce,
                wire,
                wake,
                wake.device,
                wake.ring,
                wake.ring.pages,
                wake.source,
                signal,
            )
        },
    }


def journal(points):
    blob = b""
    tables = []
    for saved, _, unit, fee in points:
        tables.append([saved // 1000, {SKU: unit + fee}])
        blob += wake.ring.pages.publish(SERIES, tables[-2:]) + b"\n"
    return blob


class Seller:
    def __init__(self, shop):
        self.lock = threading.Lock()
        self.shop = shop
        self.ready = False
        self.points = []

    def save(self, unit, fee, keep=False):
        with self.lock:
            self.ready = False
        start = now()
        row = self.shop.write(unit, fee, keep=keep)
        row.update(start=start, prepared=now())
        if row["observed"] != row["saved"] // 1000:
            row.update(hold="clock")
            return row
        with self.lock:
            self.points.append(commerce.point(row))
            self.shop.put(self.points)
            self.current = {
                "profile": device.cart.PROFILE,
                "series": SERIES,
                "saved": row["saved"],
                "sale": row["sale"],
                "sha256": digest(journal(self.points)),
            }
            self.ready = True
            row["posted"] = now()
        return row

    def body(self, view):
        with self.lock:
            if not self.ready:
                return b""
            if view == "feed":
                return wake.encode(
                    {
                        "sku": SKU,
                        "scope": reader.SCOPE,
                        "v": 1,
                        "rows": self.points[-2:],
                    }
                )
        return self.shop.body(view)

    def checkout(self, op):
        with self.lock:
            if not self.ready:
                return {"status": "hold"}
            if op == {"op": "latest"}:
                return self.current
            need(op == {"op": "cart", "sku": SKU})
            if self.no_cart:
                return {"status": "unavailable"}
        return self.shop.quote()


class Watch:
    def __init__(self, label, root, routes, screens):
        self.label = label
        self.db = root / (label + ".db")
        self.path = root / (label + ".jsonl")
        self.screens = screens
        self.routes = routes
        self.prior = []
        self.receipts = []

    def observe(self, slot, enroll=False):
        until(slot)
        receipt = {"slot": slot, "probes": []}
        self.receipts.append(receipt)
        for route in self.routes:
            probe = {"mode": route.mode, "at": now()}
            receipt["probes"].append(probe)
            try:
                raw = route.get()
            except device.FAIL as exc:
                probe.update(fail=type(exc).__name__, end=now())
                continue
            probe.update(end=now(), body=raw.decode())
            break
        else:
            return False
        try:
            rows = reader.decode(raw, route.mode, SKU, probe["end"])
            updated = rows if enroll else reader.merge(self.prior, rows)
        except device.FAIL:
            receipt["decision"] = "invalid"
            return False
        data = journal(updated)
        if self.prior != updated:
            self.path.write_bytes(data)
            self.path.chmod(0o600)
            self.prior = updated
        end = updated[-1][0] // 1000
        receipt.update(sha256=digest(data), checked=now())
        if enroll:
            watch = {"series": SERIES, "sku": SKU, "cap": 100000, "stop": end + 40}
            result = wake.device.handle(
                self.db, ["register", receipt["checked"], end, data.decode()], watch
            )
        else:
            result = wake.consume(self.db, wake.Snapshot(SERIES, end, data))
        receipt["watch"] = result
        if result["status"] == "fetch":
            try:
                device.checkout(
                    route, self.db, self.path, self.screens, self.label, receipt
                )
            except device.FAIL as exc:
                receipt["hold"] = type(exc).__name__
        receipt["done"] = now()
        return True

    def run(self, anchor, seen, withdraw, offset):
        t = anchor + 4000
        ok = self.observe(anchor + 720, True)
        if not ok:
            return {"log": self.receipts, "state": "registration"}
        if seen:
            self.observe(anchor + 2850)
        if withdraw:
            until(t - 460)
            status = wake.device.handle(self.db, ["withdraw"])
            return {"log": self.receipts, "state": status["status"], "at": now()}
        # These are device wake slots supplied before either edit. No saved
        # timestamp, offer validity or state of a socket is passed by the seller.
        first = t + offset
        for slot in range(first, t + 2600, 300):
            if slot + 300 < now():
                continue
            self.observe(slot)
            if len(self.prior) > 1 + int(seen) and self.receipts[-1].get("watch"):
                self.observe(max(slot + 300, now()))
                break
        return {"log": self.receipts, "state": "finished"}


def trial(index, setup, seller, screens, root, routes, services, anchor, pool):
    case, kind, lag = setup
    item = kind == "item"
    seller.no_cart = case == "cart"
    seller.points = []
    until(anchor + 15)
    first = seller.save(95000, 4000)
    jobs = {
        arm: pool.submit(
            Watch(arm, root, routes[arm], screens).run,
            anchor,
            case == "seen",
            case == "withdraw",
            lag,
        )
        for arm in ARMS
    }
    until(anchor + 2015)
    high = (98000, 4000) if item else (95000, 7000)
    if case == "flat":
        high = (95000, 4000)
    rise = seller.save(*high, keep=not item)
    t = anchor + 4000
    until(t - 780)
    screens.start()
    cut = [
        s
        for k, s in services.items()
        if case != "normal" and (k.endswith("/main") or case == "both")
    ]
    until(t - 100)
    for s in cut:
        s.online(False)
    down = now() if cut else None
    until(t + 15)
    low = seller.save(95000, 4000, keep=not item)
    up = None
    if cut:
        until(down + 2000)
        for s in cut:
            s.online(True)
        up = now()
    until(low["saved"] + 5150)
    frames = screens.finish()
    watches = {arm: j.result(timeout=5) for arm, j in jobs.items()}
    for links in routes.values():
        for route in links:
            route.close()
    need(all(s.drain() for s in services.values()))
    passed = [
        a for a in ARMS if display.grade(frames[a], low["saved"], low["sale"])["timely"]
    ]
    print(
        index,
        case,
        kind,
        lag,
        low["saved"] - t,
        low.get("posted", 0) - t,
        passed,
        flush=True,
    )
    return {
        "anchor": anchor,
        "case": case,
        "kind": kind,
        "offset": lag,
        "saves": [first, rise, low],
        "down": down,
        "up": up,
        "watches": watches,
        "frames": signal.compact(frames),
        "counters": {k: s.stats() for k, s in services.items()},
    }


def measure(cases, work, save=False):
    result = {"waves": [], "sources": sources()}
    with (
        commerce.store() as shop,
        display.Screens(ARMS, sku=SKU) as screens,
        ExitStack() as stack,
    ):
        seller = Seller(shop)
        until((now() // 1000 + 1) * 1000 + 15)
        warm = seller.save(95000, 4000)
        pid = warm["product"]["id"]
        for view in commerce.VIEWS:
            raw = shop.body(view)
            need(
                reader.decode(raw, view.split("-")[0], SKU, now())
                == [commerce.point(warm)]
            )
        result.update(versions=shop.versions, templates=screens.templates)
        routes, services = {}, {}
        for arm in ARMS:
            routes[arm] = []
            for view in ["feed"] if arm == "primary" else ["feed", arm]:
                label = arm + ("/main" if view == "feed" else "/backup")
                directory = work / arm
                directory.mkdir(exist_ok=True, mode=0o700)
                s, link = wire.connect(stack, directory, view, pid, seller, view)
                routes[arm].append(link)
                services[label] = s
        with ThreadPoolExecutor(len(ARMS)) as pool:
            for i, case in enumerate(cases):
                sub = work / str(i)
                sub.mkdir(mode=0o700)
                anchor = (now() // 1000 + 1) * 1000
                wave = trial(
                    i, case, seller, screens, sub, routes, services, anchor, pool
                )
                result["waves"].append(wave)
                if save:
                    with (work / f"wave-{i}.json").open("xb") as out:
                        out.write(canonical(wave))
    result.update(before=shop.before, after=shop.after)
    exact(result["sources"], sources())
    return result


def main(mode):
    need(mode in ("--smoke", "--study"))
    study = mode == "--study"
    cases = CASES if study else [CASES[i] for i in (0, 1, 6, 17, 20, 21, 28, 29, 30)]
    if study:
        need(FILE.resolve() == FILE and not FILE.exists())
    with TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
        print(mode, digest(canonical(sources())), Path(tmp).name, flush=True)
        doc = measure(cases, Path(tmp), study)
        data = canonical(doc)
        if study:
            with FILE.open("xb") as out:
                out.write(data)
        else:
            for row in doc["waves"]:
                print(
                    row["case"],
                    {
                        a: [
                            step.get("watch", {}).get(
                                "status", step.get("decision", "-")
                            )
                            for step in v["log"]
                        ]
                        for a, v in row["watches"].items()
                    },
                    flush=True,
                )
        print(len(data), digest(data), flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
