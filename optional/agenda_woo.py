"""Order, clock and fee-free price controls for native Woo scheduled discounts."""

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from unittest.mock import patch

from tools.sale_times import require

from . import lead_woo as native

REPORT = native.REPORT.with_name("agenda-woo.json")
ROLE = "if ($role==='agenda_woo') {require __DIR__.'/../agenda_woo.php';exit(1);}\n"
CASES = ("native", "never", "inverse", "miss", "cancel", "leftover", "move", "delayed")
SKUS = {k: "AGENDA-" + chr(65 + i) for i, k in enumerate(CASES)}
WIDTH = 24
SHIFT = 11
REGULAR = 111000
SALE = 97500


def now():
    return time.time_ns() // 1000000


def wait(t):
    time.sleep(max(0, (t - now()) / 1000))


@contextmanager
def store():
    prices = native.PRICES | {k: REGULAR for k in SKUS.values()}
    with (
        patch.object(native, "ROLE", native.ROLE + ROLE),
        patch.object(native, "PRICES", prices),
        native.shop() as (ask, ids, _),
    ):
        require(ask("terms", cost=2500, threshold=200000)["fee"] == 2500)
        yield ask, {k: ids[v] for k, v in SKUS.items()}


def measure_shop(direction):
    with store() as (ask, ids), ThreadPoolExecutor(max_workers=5) as pool:
        t = now() // 1000 + 11
        e = t + WIDTH
        start = ask(
            "agenda_woo",
            op="plan",
            items={k: [ids[k], t, e] for k in CASES[::direction]},
        )
        edit = ask(
            "agenda_woo",
            op="plan",
            items={
                "cancel": [ids["cancel"], "", ""],
                "leftover": [ids["leftover"], None, None],
                "move": [ids["move"], t + SHIFT, e + SHIFT],
            },
        )
        views = ("cart", "public")[::direction]
        waves = {}

        def wave(name, offset, probes, *, gate=False):
            target = t * 1000 + round(offset * 1000)
            wait(target - (1550 if gate else 0))
            pending = {}
            for key, seq in probes.items():
                sku, _, mode = key.partition(".")
                order = views[::-1] if mode == "reverse" else views
                pending[key] = pool.submit(
                    ask,
                    "agenda_woo",
                    op="probe",
                    id=ids[sku],
                    steps=tuple(seq) + order,
                    gate=target if gate else 0,
                    mode=mode if mode in ("early", "late") else "plain",
                )
            rows = {key: job.result() for key, job in pending.items()}
            waves[name] = rows
            print(
                name,
                min(q["began"] for q in rows.values()) - t * 1000,
                max(q["done"] for q in rows.values()) - t * 1000,
                flush=True,
            )

        def reads(*names):
            return {k: () for k in names}

        wave("before", -5, reads("native", "never", "move", "cancel", "leftover"))
        wave("start_second", 0.04, reads("never", "never.reverse"), gate=True)
        wave("active", 2, reads(*CASES, "never.reverse", "never.early", "never.late"))
        wave("save_start", 6, {"native": ["start"], "leftover": ["start"]})
        wave("late_start", 9, {"delayed": ["start"], "move": []})
        wave("moved", 12, reads("move", "native", "native.early", "native.late"))
        wave("save_move", 15, {"move": ["start"]})
        wave(
            "end_second",
            WIDTH + 0.04,
            {"native": ["end"], "inverse": ["end", "start"], "never": []},
            gate=True,
        )
        wave(
            "expired",
            WIDTH + 2,
            reads(*CASES, "inverse.reverse", "delayed.early", "delayed.late"),
        )
        wave(
            "save_end",
            WIDTH + 6,
            {"miss": ["start", "end"], "leftover": ["end"], "delayed": ["end"]},
        )
        wave(
            "later",
            WIDTH + 9,
            reads("native", "inverse", "miss", "delayed", "leftover"),
        )
        wave("moved_end", WIDTH + SHIFT + 2, {"move": ["end"], "inverse": []})
        return {
            "version": ask("versions"),
            "orders": ask("orders")["count"],
            "t": t,
            "start": start,
            "edit": edit,
            "waves": waves,
        }


def measure():
    return {"shops": [measure_shop(1), measure_shop(-1)]}


ACTIONS = {
    "save_start": {"native": ("start",), "leftover": ("start",)},
    "late_start": {"delayed": ("start",)},
    "save_move": {"move": ("start",)},
    "end_second": {"native": ("end",), "inverse": ("end", "start")},
    "save_end": {"miss": ("start", "end"), "leftover": ("end",), "delayed": ("end",)},
    "moved_end": {"move": ("end",)},
}
SAMPLES = {
    "before": ("native", "never", "move", "cancel", "leftover"),
    "start_second": ("never", "never.reverse"),
    "active": CASES + ("never.reverse", "never.early", "never.late"),
    "save_start": ("native", "leftover"),
    "late_start": ("delayed", "move"),
    "moved": ("move", "native", "native.early", "native.late"),
    "save_move": ("move",),
    "end_second": ("native", "inverse", "never"),
    "expired": CASES + ("inverse.reverse", "delayed.early", "delayed.late"),
    "save_end": ("miss", "leftover", "delayed"),
    "later": ("native", "inverse", "miss", "delayed", "leftover"),
    "moved_end": ("move", "inverse"),
}


def endpoints(probe):
    return {i["step"]: i["data"] for i in probe["items"]}


def timeranges(t):
    return {
        "before": (t - 10, t),
        "start_second": (t, t + 1),
        "active": (t + 1, t + 6),
        "save_start": (t + 6, t + 9),
        "late_start": (t + 9, t + SHIFT),
        "moved": (t + SHIFT, t + 15),
        "save_move": (t + 15, t + WIDTH),
        "end_second": (t + WIDTH, t + WIDTH + 1),
        "expired": (t + WIDTH + 1, t + WIDTH + 6),
        "save_end": (t + WIDTH + 6, t + WIDTH + 9),
        "later": (t + WIDTH + 9, t + WIDTH + SHIFT),
        "moved_end": (t + WIDTH + SHIFT + 1, t + WIDTH + SHIFT + 8),
    }


def state(opened, closed, amount=SALE, unit=REGULAR):
    return {
        "from": opened,
        "to": closed,
        "sale": amount,
        "unit": unit,
        "index": unit,
        "on": unit == SALE,
    }


def schedule(shop):
    t = shop["t"]
    require(len({k["id"] for k in shop["start"].values()}) == 8)
    jobs = set()
    for item in shop["start"].values():
        require(item["at"] < t * 1000 and item["raw"] == state(t, t + WIDTH))
        require(item["prior"] == {"start": None, "end": None})
        for edge, when in (("start", t), ("end", t + WIDTH)):
            job, at = item["jobs"][edge]
            require(at == when and job.isdigit() and job not in jobs)
            jobs.add(job)
    require(set(shop["edit"]) == {"cancel", "move", "leftover"})
    for key, edit in shop["edit"].items():
        initial = shop["start"][key]
        require(initial["at"] <= edit["at"] < t * 1000 and edit["id"] == initial["id"])
        status = "pending" if key == "leftover" else "canceled"
        require(edit["prior"] == {"start": status, "end": status})
        if key == "leftover":
            require(
                edit["jobs"] == initial["jobs"]
                and edit["raw"] == state(t, t + WIDTH, 0)
            )
        elif key == "cancel":
            require(
                edit["jobs"] == {"start": None, "end": None}
                and edit["raw"] == state(0, 0, 0)
            )
        else:
            require(edit["raw"] == state(t + SHIFT, t + WIDTH + SHIFT))
            for edge, when in (("start", t + SHIFT), ("end", t + SHIFT + WIDTH)):
                job, at = edit["jobs"][edge]
                require(at == when and job.isdigit() and job not in jobs)
                jobs.add(job)
    return shop["start"] | shop["edit"]


def verify_action(step, raw, pending, events, counts):
    edge = step["step"]
    identity, due = pending[edge]
    require(step["data"] == {"job": identity, "due": due, "status": "complete"})
    require(step["at"] >= due * 1000)
    pending[edge] = None
    desired = (
        SALE
        if edge == "start" and raw["sale"] and step["done"] // 1000 <= raw["to"]
        else REGULAR
    )
    change = desired != raw["unit"]
    after = raw | {"unit": desired, "index": desired, "on": desired == SALE}
    expected = [(edge + "-before", None, raw)]
    if change:
        expected.extend(
            [("update", desired, raw), ("meta", desired, raw | {"unit": desired})]
        )
    expected.append((edge + "-after", None, after))
    at = step["at"]
    for label, value, snapshot in expected:
        require(bool(events))
        ev = events.pop(0)
        require(at <= ev["at"] <= step["done"])
        at = ev["at"]
        require((ev["name"], ev["object"], ev["raw"]) == (label, value, snapshot))
    counts.update(actions=1, writes=int(change), noops=int(not change))
    return after


def verify_read(step, raw, mode):
    live = bool(raw["sale"] and raw["from"] <= step["at"] // 1000 <= raw["to"])
    current = SALE if live else REGULAR
    price = raw["unit"] if mode == "early" else current
    if step["step"] == "cart":
        require(
            step["data"] == {"unit": price, "shipping": 2500, "total": price + 2500}
        )
    else:
        require(
            step["step"] == "public" and step["data"] == {"unit": price, "active": live}
        )
    trace = step["trace"]
    decimal = ".00" if mode == "early" else ""
    key = f"{raw['unit']}{decimal}->{price}{decimal}"
    require(set(trace) == {key} and type(trace[key]) is int and trace[key] > 0)
    return current


def grade(data):
    from collections import Counter

    counts = Counter()
    timing = {}
    require(len(data["shops"]) == 2)
    for shop, direction in zip(data["shops"], (1, -1), strict=True):
        require(shop["version"]["woocommerce"] == "11.4.1" and shop["orders"] == 0)
        require(tuple(shop["start"]) == CASES[::direction])
        configured = schedule(shop)
        raw = {k: r["raw"] for k, r in configured.items()}
        pending = {k: r["jobs"].copy() for k, r in configured.items()}
        t = shop["t"]
        require(tuple(shop["waves"]) == tuple(SAMPLES))
        for phase, rows in shop["waves"].items():
            require(tuple(rows) == SAMPLES[phase])
            begin, stop = timeranges(t)[phase]
            for key, q in rows.items():
                sku, _, suffix = key.partition(".")
                mode = suffix if suffix in ("early", "late") else "plain"
                require(q["mode"] == mode and q["id"] == configured[sku]["id"])
                require(
                    q["ready"] <= q["began"]
                    and begin * 1000 <= q["began"] <= q["done"] < stop * 1000
                )
                require(q["before"] == raw[sku])
                actions = ACTIONS.get(phase, {}).get(sku, ())
                order = ("cart", "public")[
                    :: (-direction if suffix == "reverse" else direction)
                ]
                require(tuple(r["step"] for r in q["items"]) == actions + order)
                events = list(q["events"])
                at = q["began"]
                for r in q["items"]:
                    require(at <= r["at"] <= r["done"] <= q["done"])
                    at = r["done"]
                    if r["step"] in actions:
                        raw[sku] = verify_action(
                            r, raw[sku], pending[sku], events, counts
                        )
                        lag = r["done"] - 1000 * r["data"]["due"]
                        timing.setdefault(sku + "_" + r["step"], []).append(lag)
                    else:
                        current = verify_read(r, raw[sku], mode)
                    require(r["after"] == raw[sku])
                require(not events and q["pending"] == pending[sku])
                pair = endpoints(q)
                require(pair["public"]["unit"] == pair["cart"]["unit"])
                counts.update(
                    pairs=1,
                    cart_first=int(order[0] == "cart"),
                    price_flag_conflict=int(pair["cart"]["unit"] != current),
                )
                if mode == "plain":
                    counts.update(
                        plain=1, stored_disagrees=int(raw[sku]["unit"] != current)
                    )
                if not actions:
                    counts["read_only"] += 1
                if (
                    phase in ("start_second", "active", "expired")
                    and sku in ("never", "inverse")
                    and mode == "plain"
                    and (phase != "expired" or sku == "inverse")
                ):
                    timing.setdefault(phase + "_seen_ms", []).append(
                        q["done"] - 1000 * (t + (WIDTH if phase == "expired" else 0))
                    )
    return {"counts": dict(counts), "timing_ms": timing}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        data = measure()
        grade(data)
        REPORT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    print(json.dumps(grade(json.loads(REPORT.read_bytes())), indent=2))
