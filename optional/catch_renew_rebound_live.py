"""Private single-SKU release, real PHP quotes, and continuous desktop sampling."""

import hashlib
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from threading import Event
from unittest.mock import patch

from tools import offerwatch_renew_rebound as policy

from . import catch_renew_headroom_live as h

b, w, need = h.b, h.w, h.need
now = b.now
SPANS = (
    "11111",
    "00000",
    "10000",
    "11000",
    "01111",
    "00111",
    "10111",
    "11100",
    "11110",
    "00011",
    "00001",
    "11101",
    "11111",
    "11111",
    "01011",
    "01000",
)
ARMS = policy.ARMS


def show(s, sku, total):
    import dbus

    return int(
        s.notify.Notify(
            "OfferWatch",
            dbus.UInt32(0),
            "",
            "OfferWatch   ·   " + sku,
            f"배송 포함   {total:,}원",
            dbus.Array([], signature="s"),
            dbus.Dictionary({"transient": dbus.Boolean(True)}, signature="sv"),
            dbus.Int32(10000),
        )
    )


@contextmanager
def monitor(screens, blank, c):
    stop = Event()
    stamps = c["samples"] = {a: [] for a in ARMS}

    def worker():
        saved = set()
        while not stop.is_set():
            for a, screen in screens.items():
                raw = screen.pixels()
                t = now()
                digest = hashlib.sha256(raw).hexdigest()
                runs = stamps[a]
                if not runs or runs[-1][0] != digest:
                    runs.append([digest, []])
                runs[-1][1].append(t - c["start"])
                if digest != blank and digest not in saved:
                    saved.add(digest)
                    (b.OUT / (digest + ".bgra")).write_bytes(raw)
            stop.wait(0.013)

    with ThreadPoolExecutor(1) as workerpool:
        job = workerpool.submit(worker)
        try:
            yield
        finally:
            stop.set()
            job.result()


def toggle(screens, ids, arm, commands, visible, sku, amount):
    if visible != (arm in ids):
        t = now()
        if visible:
            ref = ids[arm] = show(screens[arm], sku, amount)
        else:
            ref = ids.pop(arm)
            screens[arm].close(ref)
        commands.append([arm, visible, t, now(), ref])


def run(probe):
    b.bootstrap()
    with ExitStack() as stack:
        with patch.object(b, "setup", h.setup):
            ask, phase, v, log = b.fixture(stack)

        def act(op, mask=0):
            return ask("headroom", op=op, mask=mask)

        d = {"versions": ask("versions"), "seed": act("seed"), "cases": []}
        screens = {arm: stack.enter_context(b.lab.nd.desktop()) for arm in ARMS}
        blank = d["blank"] = screens["html"].snapshot()
        for screen in screens.values():
            need(screen.snapshot() == blank)
            ref = show(screen, w.KEYS[0], 99000)
            digest = b.lab.stable(screen, blank)
            screen.close(ref)
            need(b.lab.stable(screen, digest) == blank)
        for j in [11, 13] if probe else range(32):
            n = j % 16
            i = (5 * j + 3 + 7 * (j // 16)) % 16
            sku = w.KEYS[i]
            prefix = SPANS[n]
            print("begin", j, prefix, sku, flush=True)
            t = now()
            end = (t + 12000) // 1000 * 1000
            c = {
                "j": j,
                "sku": sku,
                "start": t,
                "end": end,
                "normal": phase("regular", end, 65535),
                "active": phase("deal", end),
                "hold": act("hold", 1 << i),
                "before": h.guest(v, sku, log),
                "steps": [],
            }
            ids = {}
            states = dict.fromkeys(ARMS, "idle")
            amounts = {}
            prior = "0"
            granted = True
            with monitor(screens, blank, c):
                b.wait(now() + 60)
                for g, (stage, flag) in enumerate(
                    zip(policy.STEPS, prefix, strict=True)
                ):
                    if stage in "DE":
                        b.wait(
                            c["steps"][-1]["finish"] + (220 if stage == "D" else 1180)
                        )
                    r = {"stage": stage, "begin": now(), "queries": {}, "actions": []}
                    if (n, stage) in ((12, "C"), (13, "D")):
                        granted = False
                        r["revoke"] = now()
                        for a in ARMS:
                            toggle(screens, ids, a, r["actions"], False, sku, None)
                    if prior != flag:
                        r["change"] = act("hold", 0 if flag == "1" else 1 << i)
                    prior = flag
                    snapshot = r["snapshot"] = act("read")
                    accepted = {}
                    for mode in ARMS[:4]:
                        doc = w.publish(snapshot, mode)
                        p, key, positive = w.rows(doc, mode, end)[i]
                        need(key == sku and p + 4000 <= 100000)
                        accepted[mode] = positive
                    r["observed"] = now()
                    shift = (j + g) % len(ARMS)
                    lanes = ARMS[shift:] + ARMS[:shift]
                    requesting = []
                    for a in lanes:
                        bit = accepted[
                            "property"
                            if a == "watch"
                            else a
                            if a in accepted
                            else "html"
                        ]
                        states[a], ask_it = policy.next_action(
                            a, stage, states[a], bit, granted
                        )
                        if ask_it:
                            requesting.append(a)
                        elif not policy.visible(stage, states[a]):
                            toggle(screens, ids, a, r["actions"], False, sku, None)
                    for a in requesting:
                        q = r["queries"][a] = h.guest(v, sku, log)
                        states[a] = policy.observed(a, q[3] == 200)
                        if q[3] == 200:
                            amounts[a] = q[4][-1]
                    for a in lanes:
                        toggle(
                            screens,
                            ids,
                            a,
                            r["actions"],
                            policy.visible(stage, states[a]),
                            sku,
                            amounts.get(a),
                        )
                    r["oracle"] = h.guest(v, sku, log)
                    r["finish"] = now()
                    c["steps"].append(r)
                b.wait(now() + 1250)
                c["clear"] = []
                c["closing"] = now()
                for a in ARMS:
                    toggle(screens, ids, a, c["clear"], False, sku, None)
                for screen in screens.values():
                    need(b.lab.stable(screen, None) == blank)
                c["cleared"] = now()
                need(c["cleared"] < end - 200)
                b.wait(now() + 90)
            print(
                "end",
                j,
                end - c["cleared"],
                sum(len(r["queries"]) for r in c["steps"]),
                flush=True,
            )
            b.wait(end - 100)
            need(
                all(screen.snapshot() == blank for screen in screens.values())
                and now() < end
            )
            c["blank_at"] = now()
            b.wait(end + 1080)
            c["post"] = phase("read", end)
            c["reset"] = act("reset")
            d["cases"].append(c)
            (b.OUT / f"{j}.json").write_bytes(b.wire.encode(c))
        d["references"] = b.refs(screens["html"], blank)
        d["after"] = ask("orders")["count"]
        d["count"] = len(log.read_text().splitlines())
        (b.OUT / "trial.json").write_bytes(b.wire.encode(d))
        print("OK", d["count"], flush=True)


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--probe"]))
    run(bool(sys.argv[1:]))
