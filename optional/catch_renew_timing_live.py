"""Pair four public quote schedules on eight local display servers."""

from contextlib import ExitStack
from unittest.mock import patch

from tools import offerwatch_renew_promise as policy

from . import catch_renew_promise_live as prior

f, r, lab, w, need = prior.f, prior.r, prior.lab, prior.w, prior.need
ZONE, wait_for = prior.ZONE, prior.wait_for
SCENES = ("missing", "steady", "short", "unchanged", "honored", "breach", "later")
MODES = ("early", "strict", "fallback", "late")


def trial(index, ask, screens, exe, home, head):
    scene = SCENES[index]
    rev = head + 3
    d = {
        "scene": scene,
        "head": head,
        "templates": r.calibrate(screens, rev),
        "edits": [],
        "lanes": [],
    }
    with ExitStack() as stack:

        def edit(state):
            d["edits"].append(f.edit(ask, state))

        edit(lab.A)
        first = f.read(ask)[ZONE]
        clients = []
        for i in range(8):
            fp = home / f"{index}-{i}.db"
            w.start(fp, first, lab.CAP, True)
            h = stack.enter_context(r.Receiver(exe, fp))
            need(h.request("read") == w.EMPTY)
            clients.append(h)
        edit(lab.H)
        edit(lab.D)
        csv = f.read(ask)[ZONE]
        scope, rows = w.parse(csv)
        latest = rows[-1]
        need(latest[0] == rev)

        def visit(h):
            return h.request("visit", docs=[{"format": "csv", "body": csv}])

        requests = [(scope, latest, visit(h)) for h in clients]
        d["begin"] = w.now()

        def reader(key):
            cart = f.price(ask, key)
            d["cart"] = cart
            return (*cart["cart"][1:], cart["finish"])

        quotes = f.fan.issue(requests, reader, public=True)
        need(csv == f.read(ask)[ZONE])
        issued = d["issued"] = w.now()
        short = scene in ("short", "unchanged")
        through = issued + (250 if short else 2200)
        offer = d["offer"] = (
            None
            if scene in ("missing", "later")
            else {
                "scope": scope,
                "revision": rev,
                "unit": latest[2],
                "fee": latest[3],
                "issued": issued,
                "through": through,
            }
        )
        if short:
            wait_for(through)
        if scene in ("short", "breach"):
            edit(lab.B)
        decided = d["decided"] = w.now()
        enough = policy.accepts(scope, latest, offer, decided)

        def again(key):
            g = d["later"] = f.price(ask, key)
            return (*g["cart"][1:], g["finish"])

        later = f.fan.issue(requests, again, public=True)
        if scene == "later":
            edit(lab.B)
        d["dispatch"] = w.now()
        lanes = []
        for i, h in enumerate(clients):
            mode = MODES[(i + index) % 4]
            use_late = mode == "late" or (mode == "fallback" and not enough)
            quote = (later if use_late else quotes)[i]
            result = h.request("quote", cart=quote)["status"]
            x = {
                "mode": mode,
                "frames": [],
                "checked": quote["checked"],
                "quote": result,
            }
            g = None
            if result == "ready" and (mode != "strict" or enough):
                g = h.request("claim", ttl=5000)
                need(g["status"] == "claimed")
                x["card"] = g["message"]
            d["lanes"].append(x)
            lanes.append((screens[i], h, x, g))
        r.show_all(lanes, d["begin"] + lab.WINDOW)
        d["end"] = w.now()
        d["post"] = f.price(ask, scope)
        if scene == "honored":
            wait_for(through)
            edit(lab.B)
            d["raised"] = f.price(ask, scope)
        d["latest"] = f.read(ask)[ZONE]
        print(
            scene,
            d["end"] - issued,
            sum(x.get("ack") == "confirmed" for x in d["lanes"]),
            flush=True,
        )
    return d


if __name__ == "__main__":
    # Reuse the identical offline store, runner and desktop bootstrap.
    with patch.object(prior, "SCENES", SCENES), patch.object(prior, "trial", trial):
        prior.run()
