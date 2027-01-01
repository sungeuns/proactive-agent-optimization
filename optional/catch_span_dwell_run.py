"""Opt-in WooCommerce experiment. The two private desktops share one response."""

import sys
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from . import catch_span_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

P = run.proto
now, until = run.now, run.until
PLAN = ROOT / "research/catch-span-dwell-plan.ko.md"
FILE = ROOT / "results/measured/catch-span-dwell.json"
TARGETS = (3800, 3231, 3450, 3343, 3150, 3337, 3600, 3223)
LABELS = ("fixed", "adaptive")


def sources():
    return {
        "parent": digest(canonical(run.sources())),
        "collector": digest(Path(__file__).read_bytes()),
        "plan": digest(PLAN.read_bytes()),
        "reference": digest(run.FILE.read_bytes()),
    }


def duration(label, left):
    need(label in LABELS and type(left) is int)
    if left > 3630:
        return 3500
    if label == "adaptive" and left > 3280:
        return 3150
    return 0


class Store(run.Merchant):
    def checkout(self, op):
        need(op == {"sku": run.SKU})
        result = self.shop.quote()
        # Delay the response, never the client's clock or the saved price.
        until(self.release)
        return result


def notify(screens, name, panel, issued, deadline):
    import dbus

    ms = duration(name, deadline - issued)
    if not ms:
        return 0
    screen = screens.screens[panel]
    screen.check()
    need(screens.active and not screens.sends[panel])
    start = now()
    if start + ms + 130 >= deadline:
        return ms
    code = screen.notify.Notify(
        "OfferWatch",
        dbus.UInt32(0),
        "",
        "OfferWatch   /   SKU0000",
        "배송비 포함 99,000원",
        dbus.Array([], signature="s"),
        dbus.Dictionary({"transient": dbus.Boolean(True)}, signature="sv"),
        dbus.Int32(ms),
        timeout=2,
    )
    screens.sends[panel].append([start, int(code), now()])
    return ms


def wave(seller, screens, link, host, index, remaining):
    t = (now() // 1000 + 5) * 1000
    sale = t + 5000
    seller.shop.close_at(sale)
    edits = []
    for offset, value in run.sequence("delay"):
        if offset == -850:
            until(t - 1000)
            screens.start()
        until(t + offset)
        seller.ready.clear()
        seller.current = {}
        began = now()
        row = seller.shop.write(value * 1000 - 4000, 4000)
        row.update(start=began, prepared=now())
        edits.append(row)
        if len(edits) == 1:
            seller.publish(edits)
            enrollment = run.fetch(link, t + offset + 650)
            first = P.decode(
                enrollment["body"].encode(), "api", "full", enrollment["end"]
            )
            link.close()
    seller.publish(edits)
    probe = run.fetch(link, t + 330)
    current = P.decode(probe["body"].encode(), "api", "full", probe["end"])
    review = P.review(first, current, 100000, probe["end"])
    need(review["action"] == "check")
    end = review["until_ms"]
    seller.release = end - remaining
    request = now()
    cart = link.check({"sku": run.SKU})
    received = now()
    need(cart["stock"] is True and cart["sku"] == run.SKU and cart["quantity"] == 1)
    need(cart["currency"] == "KRW" and cart["unit"] == current["unit"] == 95000)
    need(cart["fee"] == current["fee"] == 4000 and cart["total"] == 99000)
    need(cart["until"] == current["end"] == sale)
    need(request <= cart["at"] <= cart["end"] <= received < sale)
    issued = now()
    order = LABELS[::-1] if index % 2 else LABELS
    mapping = dict(zip(order, ("A", "B"), strict=True))
    planned = {
        name: notify(screens, name, panel, issued, end)
        for name, panel in mapping.items()
    }
    link.close()
    need(host.drain())
    until(t + 5300)
    frames = screens.finish()
    print(
        index,
        remaining,
        end - issued,
        planned,
        {k: f["ms"] for k, f in frames.items()},
        flush=True,
    )
    return {
        "case": "delay",
        "t": t,
        "edits": edits,
        "first": enrollment,
        "last": probe,
        "review": review,
        "remaining": remaining,
        "request": request,
        "cart": cart,
        "received": received,
        "issued": issued,
        "planned": planned,
        "mapping": mapping,
        "frames": run.signal.compact(frames),
        "stats": host.stats(),
    }


def collect(root):
    result = {"sources": sources(), "waves": []}
    with (
        run.store.store() as shop,
        run.display.Screens(("A", "B"), sku=run.SKU) as screens,
        ExitStack() as stack,
    ):
        seller = Store(shop)
        warm = shop.write(95000, 4000)
        host, link = run.wire.connect(
            stack, root, "reading", warm["product"]["id"], seller, "api-full"
        )
        result.update(versions=shop.versions, templates=screens.templates)
        for i, left in enumerate(TARGETS):
            result["waves"].append(wave(seller, screens, link, host, i, left))
    result.update(before=shop.before, after=shop.after)
    exact(result["sources"], sources())
    return result


if __name__ == "__main__":
    need(sys.argv[1:] == ["--study"] and FILE.resolve() == FILE and not FILE.exists())
    with TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
        raw = canonical(collect(Path(tmp)))
        with FILE.open("xb") as f:
            f.write(raw)
    print(len(raw), digest(raw), flush=True)
