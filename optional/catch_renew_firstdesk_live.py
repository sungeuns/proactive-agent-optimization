"""Plugin-free native products and carts with and without a continuously observing host."""

import json
import socket
import tempfile
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_firstdesk as agent
from tools import offerwatch_renew_firstdesk_cart as cart

from . import catch_renew_firstdesk_seller_live as seller
from . import catch_renew_firstwindow_live as lab

public, need, app = agent.public, agent.need, agent.public.app
now, runtime = lab.now, seller.runtime
SHOP = "desk"
MODES = ("price", "awake", "html", "proof", "hidden", "skip", "flat")
ROSTER = ["INBOX-" + str(i) for i in range(8)]


def design():
    return [
        ([95000] * 4 + [95001] + [95000] * 3, [True] * 8, 5000),
        (
            [95001, 100000, 95000, 100000, 95000, 95001, 95001, 95000],
            [True, False, True, False, True, True, True, True],
            5000,
        ),
        ([94999] * 3 + [95000, 94999, 95000, 94999, 95000], [True] * 8, 5001),
        ([95000] * 5 + [95001, 95000, 95000], [True] * 6 + [False, True], 5000),
    ]


def study(ask, zone, folder):
    def api(op, **opts):
        return ask("firstinbox", op=op, **opts)

    modes = MODES if zone == "UTC" else MODES[::-1]
    need(lab.screen({"reset": True}))
    store = {"zone": zone, "versions": ask("versions"), "editions": [], "checks": []}
    store["ids"] = api("seed", prices=[95000] * 8)["ids"]
    anchors = {}

    def listing(hidden):
        api("hide", value=hidden)
        trace = api("products")
        raw = trace.pop().encode()
        items = agent.native(raw)
        projected = agent.reduce_items(items)
        need(trace[2] == [200] and trace[3] == len(raw))
        return items, trace + [projected]

    for j, (prices, stock, fee) in enumerate(design(), 1):
        stamp = api("commit", prices=prices, fee=fee, stock=stock, ttl=65)
        hidden, hidden_get = listing(True)
        items, normal_get = listing(False)
        obs = now()
        rec = {
            "stamp": stamp,
            "normal": normal_get,
            "hidden": hidden_get,
            "seen": obs,
            "truth": [],
        }
        store["editions"].append(rec)
        if j == 1:
            rec["prime"] = [api("prime", slot=i) for i in range(8)]
        for i, state in enumerate(stock):
            rec["truth"].append(api("fresh" if state else "return", slot=i))
        for mode in modes:
            if j == 2 and mode == "skip" or j not in (1, 4) and mode == "price":
                continue
            values = hidden if mode == "hidden" else items
            current = agent.ingest(
                folder / mode,
                SHOP,
                values,
                5000 if mode == "flat" else fee,
                stamp["at"],
                stamp["until"],
                obs,
            )
            if j == 1:
                anchors[mode] = current
        rec["done"] = now()
        need(rec["done"] < stamp["until"] * 1000)
    for mode in modes:
        path = folder / mode
        state = agent.stored(path)
        style = mode if mode in ("price", "html") else "proof"
        body = public.text(state["page"], style)
        entry = {
            "mode": mode,
            "style": style,
            "bytes": len(body.encode()),
            "begin": now(),
            "calls": [],
        }
        store["checks"].append(entry)
        anchor = anchors[mode]
        # Read the same edition again immediately before private verification.
        # Capture all source bytes separately from the agent's public proof.
        items, entry["refresh"] = listing(mode == "hidden")
        seen = now()
        state = agent.ingest(
            path, SHOP, items, 5000, seen // 1000, stamp["until"], seen
        )
        need(body == public.text(state["page"], style))
        entry["seen"] = seen
        for i, sku in enumerate(ROSTER):
            reason = agent.select(anchor, state, sku, 100000, "either", style, now())
            if not reason:
                continue
            call = {"slot": i, "reason": reason, "begin": now()}
            entry["calls"].append(call)
            trace = api("return", slot=i, raw=True)
            raw = trace.pop().encode()
            t = now()
            call.update(trace=trace, checked=t)
            receipt = cart.confirm(raw, state, sku, 100000, t, now())
            card = lab.screen(
                receipt
                | {
                    "ticket": f"{mode}-{i}",
                    "mode": mode,
                    "key": str(i),
                    "reason": reason,
                    "until": receipt["before_ms"],
                }
            )
            need(card.get("shown") and not card["reused"])
            call.update(card=card)
        entry["end"] = now()
        need(entry["end"] < stamp["until"] * 1000)
    # Negative controls use fresh native bodies. A mismatch never goes to a screen.
    items, refresh = listing(False)
    seen = now()
    current = agent.ingest(
        folder / "proof", SHOP, items, 5000, seen // 1000, stamp["until"], seen
    )
    controls = []
    for name in (
        "sameAmountDifferentItem",
        "stale",
        "shipping",
        "over",
        "deadline",
        "out",
    ):
        i = 2 if name == "sameAmountDifferentItem" else 6 if name == "out" else 0
        trace = api("return", slot=i, raw=True)
        raw = trace.pop().encode()
        t = now()
        copy = json.loads(json.dumps(current))
        if name == "shipping":
            copy["page"]["items"][0]["now"][3] += 1
        if name == "deadline":
            copy["page"]["items"][0]["now"][4] = t // 1000
        try:
            cart.confirm(
                raw,
                copy,
                ROSTER[6 if name == "out" else 0],
                99999 if name == "over" else 100000,
                t,
                seen + 2500 if name == "stale" else t,
            )
            raise AssertionError(name)
        except ValueError:
            controls.append([name, trace, t])
    need(now() < min(stamp["until"] * 1000, seen + 2500))
    store["controls"] = [refresh, seen, controls]
    store["orders"] = api("end")[0]
    return store


def measure(zone):
    need(socket.if_nameindex() == [(1, "lo")] and Path.cwd() == Path("/lab"))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        seller.prepare(folder)
        with (
            patch.object(runtime, "HERE", folder),
            runtime.store(zone, bytecode=True) as ask,
        ):
            return study(ask, zone, folder)


if __name__ == "__main__":
    for zone in ("UTC", "Asia/Seoul"):
        lab.emit({"finished": measure(zone)})
