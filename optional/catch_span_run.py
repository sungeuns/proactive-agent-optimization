"""Opt-in study on the private Woo fixture and 24 isolated Dunst desktops."""

import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import offerwatch_catch_span as proto

from . import catch_detour_lab as wire
from . import catch_signal_run as signal
from . import catch_span_shop as store
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

now, until, display = signal.now, signal.until, signal.display
SKU = proto.SKU
PLAN = ROOT / "research/catch-span-plan.ko.md"
FILE = ROOT / "results/measured/catch-span.json"
LANES = {
    f"{kind}-{mode}-{cap}": (kind, mode, cap)
    for kind in ("html", "api")
    for mode in proto.MODES
    for cap in (99000, 100000)
}
# F marks a fee of 7,000, other entries are delivered totals in thousands.
SCENES = {
    "fresh": [(-3800, 102)],
    "stale": [(-7000, 102), (-5500, 99)],
    "split": [(-7000, 102), (-5500, 100)],
    "hidden": [(-3800, 99), (-2300, 102)],
    "fee": [(-3800, 99), (-2300, "F")],
    "tail": [(-3800, 99), (-2300, 102), (-400, 100)],
    "calm": [(-3800, 99), (-400, 100)],
    "steps": [(-7000, 110), (-5500, 100), (-2300, 99), (-400, 100)],
    "burst": [(-3800, 102), (-400, 100)],
}
CASES = [
    (case, lag)
    for lag, order in [(330, list(SCENES)), (600, list(reversed(SCENES)))]
    for case in order
]
CASES.extend((case, 330) for case in ("delay", "withdraw", "cart", "short"))


def sequence(case):
    before = (
        [(-3800, 102), (-850, 100)]
        if case == "delay"
        else SCENES.get(case, SCENES["fresh"])
    )
    return [*before, (15, 99)]


def sources():
    return {
        "plan": digest(PLAN.read_bytes()),
        "run": digest(Path(__file__).read_bytes()),
        "shop": store.sources(),
        "lab": digest(canonical(signal.sources())),
        "transport": digest(Path(wire.__file__).read_bytes()),
        "reader": digest(Path(proto.__file__).read_bytes()),
    }


class Merchant:
    def __init__(self, shop):
        self.shop = shop
        self.current = {}
        self.ready = threading.Event()

    def publish(self, edits):
        last = edits[-1]
        rows = [[r["saved"], r["unit"] + r["fee"]] for r in edits]
        last["posted"] = now()
        bodies = {}
        for mode in proto.MODES:
            data = proto.publish(
                rows, last["unit"], last["fee"], last["sale"], last["posted"], mode
            )
            for kind in ("api", "html"):
                b = proto.render(data, kind)
                if kind == "html":
                    prefix = last["product"]["html"].encode()
                    need(b.startswith(prefix))
                    b = prefix + b[len(prefix) :]
                bodies[kind + "-" + mode] = b
        self.current = bodies
        self.ready.set()

    def body(self, view):
        self.ready.wait(0.6)
        return self.current.get(view, b"")

    def checkout(self, op):
        need(op == {"sku": SKU})
        if self.case == "cart":
            return {"status": "unavailable"}
        if self.case == "delay":
            time.sleep(0.330)
        return self.shop.quote()


def fetch(link, slot):
    until(slot)
    start = now()
    raw = link.get()
    return {"at": start, "end": now(), "body": raw.decode()}


def device(label, link, folder, first, slot, withdraw, screens):
    kind, mode, cap = LANES[label]
    state = folder / (label + ".json")
    log = {}
    enrollment = fetch(link, first)
    initial = proto.decode(enrollment["body"].encode(), kind, mode, enrollment["end"])
    log["first"] = enrollment
    state.write_bytes(canonical({"first": initial, "limit": cap, "allow": True}))
    link.close()
    del initial, cap
    if withdraw:
        until(slot - 600)
        state.write_bytes(canonical({"allow": False}))
        log["withdraw"] = now()
    until(slot)
    restored = json.loads(state.read_bytes())
    if not restored["allow"]:
        return log
    current = fetch(link, slot)
    log["last"] = current
    data = proto.decode(current["body"].encode(), kind, mode, current["end"])
    preview = proto.review(restored["first"], data, restored["limit"], current["end"])
    log["review"] = preview
    if preview["action"] == "quiet":
        return log
    log["request"] = now()
    cart = link.check({"sku": SKU})
    log.update(cart=cart, received=now())
    if cart == {"status": "unavailable"}:
        return log
    need(
        cart["stock"] is True
        and cart["currency"] == "KRW"
        and cart["quantity"] == 1
        and cart["sku"] == SKU
    )
    need(cart["unit"] == data["unit"] and cart["fee"] == data["fee"])
    need(
        cart["total"] == cart["fee"] + cart["unit"] <= restored["limit"]
        and cart["until"] == data["end"]
    )
    need(log["request"] <= cart["at"] <= cart["end"] <= log["received"])
    stop = preview["until_ms"]
    issued = now()
    if issued + proto.RESERVE >= stop:
        log["late"] = issued
        return log
    # One-shot permission. Close before touching the private notification bus.
    state.write_bytes(canonical({"allow": False}))
    card = {
        "sku": SKU,
        "status": "local_card",
        "total": cart["total"],
        "currency": "KRW",
        "issued_ms": issued,
        "duration_ms": proto.VISIBLE,
        "start_before_ms": stop - proto.RESERVE,
        "remove_by_ms": stop,
    }
    log.update(card=card, identifier=screens.send(label, card), done=now())
    log["reopen"] = json.loads(state.read_bytes())
    return log


def run_wave(root, case, lag, seller, pool, links, hosts, screens):
    edits = []
    jobs = {}
    seq = sequence(case)
    target = (now() // 1000 + 1) * 1000 - seq[0][0] + 200
    target = (target // 1000) * 1000
    if target + seq[0][0] < now() + 120:
        target += 1000
    sale = target + (3000 if case == "short" else 5000)
    seller.case = case
    seller.shop.close_at(sale)
    for i, (offset, value) in enumerate(seq):
        if offset == 15 and seq[-2][0] < -900:
            until(target - 920)
            screens.start()
        if -900 <= offset < 0:
            until(target - 1000)
            screens.start()
        until(target + offset)
        seller.ready.clear()
        seller.current = {}
        before = now()
        product, fee = (95000, 7000) if value == "F" else (value * 1000 - 4000, 4000)
        edit = seller.shop.write(product, fee, keep=case == "fee" and i > 0)
        edit.update(start=before, prepared=now())
        edits.append(edit)
        if not i or i == len(seq) - 1:
            seller.publish(edits)
        if not i:
            for arm in LANES:
                jobs[arm] = pool.submit(
                    device,
                    arm,
                    links[arm],
                    root,
                    target + offset + 650,
                    target + lag,
                    case == "withdraw",
                    screens,
                )
    until(target + 5300)
    frames = screens.finish()
    logs = {k: v.result(timeout=4) for k, v in jobs.items()}
    for link in links.values():
        link.close()
    need(all(s.drain() for s in hosts.values()))
    print(
        case,
        lag,
        edits[-1]["posted"] - target,
        [label for label, f in frames.items() if f["runs"]],
        flush=True,
    )
    return {
        "case": case,
        "lag": lag,
        "t": target,
        "edits": edits,
        "logs": logs,
        "frames": signal.compact(frames),
        "stats": {k: s.stats() for k, s in hosts.items()},
    }


def measure(root, cases):
    doc = {"sources": sources(), "waves": []}
    with (
        store.store() as shop,
        display.Screens(LANES, sku=SKU) as screens,
        ExitStack() as stack,
    ):
        seller = Merchant(shop)
        initial = shop.write(95000, 4000)
        doc.update(versions=shop.versions, templates=screens.templates)
        links, hosts = {}, {}
        for arm, (kind, mode, _) in LANES.items():
            hosts[arm], links[arm] = wire.connect(
                stack, root, arm, initial["product"]["id"], seller, kind + "-" + mode
            )
        with ThreadPoolExecutor(len(LANES)) as pool:
            for i, (case, lag) in enumerate(cases):
                folder = root / str(i)
                folder.mkdir(mode=0o700)
                w = run_wave(folder, case, lag, seller, pool, links, hosts, screens)
                doc["waves"].append(w)
                (folder / "trace").write_bytes(canonical(w))
    doc.update(before=shop.before, after=shop.after)
    exact(sources(), doc["sources"])
    return doc


if __name__ == "__main__":
    need(sys.argv[1:] in (["--study"], ["--smoke"]))
    study = sys.argv[1] == "--study"
    if study:
        need(FILE.resolve() == FILE and not FILE.exists())
    with TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
        print(sys.argv[1], digest(canonical(sources())), flush=True)
        doc = measure(
            Path(tmp),
            CASES if study else [("tail", 330), ("steps", 600), ("delay", 330)],
        )
        raw = canonical(doc)
        if study:
            with FILE.open("xb") as out:
                out.write(raw)
        print(len(raw), digest(raw))
