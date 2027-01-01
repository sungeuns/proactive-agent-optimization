"""Read a disposable seller's existing export with the unpacked standalone agent ZIP."""

import argparse
import io
import json
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import skill_kit, woo_list

from .prices import price, publish, require, stop
from .probe import guest
from .reader import price_of

REPORT = skill_kit.ROOT / "results/skill-woo.json"
AMOUNTS = (99999, 100000, 100001, 105000, 109999, 110000)
SKUS = [f"OW-{i:03}" for i in range(99)] + ["UTC"]
ARMS = ("tight", "below", "wide", "stop")


def compact(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("ascii")


def invoke(script, folder, action):
    command = [sys.executable, "-I", "-B", str(script), action, "--dir", str(folder)]
    if action == "start":
        command.append("--approved")
    p = subprocess.run(
        command, cwd=folder.parent, capture_output=True, timeout=5, check=True
    )
    require(not p.stderr and len(p.stdout) < 128, "Unexpected agent response")
    return json.loads(p.stdout)


def quote(raw, rev, now, identity):
    total = price_of(raw)
    require(total and raw["tax"] == 0 and type(raw["shipping"]) is int, "Bad lab cart")
    return dict(
        identity,
        revision=rev,
        observed=now,
        until=now + 30,
        stock=1,
        quantity=1,
        currency="KRW",
        discount_krw=raw["discount"],
        shipping_krw=raw["shipping"],
        total_krw=total,
        item_krw=total + raw["discount"] - raw["shipping"],
    )


def phase(ask, root, script, key, amount, change):
    ask("terms", before_coupon=False)
    ask("update", id=key, price=amount)
    pub = price(ask, "read", plain=True)["data"]
    require(woo_list.unpack(pub)[key] == ("UTC", amount, True), "Wrong public product")
    identity = {"market": "lab-kr", "id": key, "sku": "UTC", "buyer": "guest"}
    limits = [amount - 10000, amount - 10001, amount + 5000, amount - 10000]
    traces = {name: [] for name in ARMS}
    for name, limit in zip(ARMS, limits, strict=True):
        folder = root / name
        folder.mkdir(mode=0o700, parents=True)
        (folder / "request.json").write_bytes(
            compact(dict(identity, limit_krw=limit, until=pub["observed"] + 300))
        )
        (folder / "prices.json").write_bytes(compact(pub))
        require(
            invoke(script, folder, "start") == {"status": "active"}, "No enrollment"
        )
    carts = []
    for rev in (1, 2):
        if rev == 2:
            ask("terms", before_coupon=change)
            require(
                invoke(script, root / "stop", "stop") == {"status": "stopped"},
                "Stop failed",
            )
        raw = guest(ask, key)
        now = int(time.time())
        carts.append({"at": now, "raw": raw})
        for name in ARMS:
            folder = root / name
            (folder / "cart.json").write_bytes(compact(quote(raw, rev, now, identity)))
            for _ in range(rev):
                traces[name].append(invoke(script, folder, "check"))
    return {
        "amount": amount,
        "change": change,
        "public": pub,
        "carts": carts,
        "traces": traces,
        "done": int(time.time()),
    }


def collect():
    from .runtime import store

    with store(prices=True, bytecode=True) as ask, TemporaryDirectory() as tmp:
        folder = Path(tmp).resolve()
        with zipfile.ZipFile(io.BytesIO(skill_kit.package())) as z:
            z.extractall(folder)
        script = folder / "offerwatch/scripts/watch.py"
        key = ask(
            "seed",
            items=[{"sku": s, "price": 150000} for s in SKUS],
            before_coupon=False,
        )["ids"]["UTC"]
        price(ask, "activate")
        token = publish(ask, SKUS)
        rows = []
        for i, amount in enumerate(AMOUNTS):
            for change in (bool(i % 2), not bool(i % 2)):
                rows.append(
                    phase(ask, folder / str(len(rows)), script, key, amount, change)
                )
        stop(ask, token)
        return {
            "versions": ask("versions"),
            "orders": ask("orders")["count"],
            "rows": rows,
        }


def verify(data):
    require(
        data["orders"] == 0 and len(data["rows"]) == len(AMOUNTS) * 2, "Missing series"
    )
    counts = {
        "watches": 0,
        "checks": 0,
        "eligible": 0,
        "new_on_second": 0,
        "held_after_stop": 0,
        "replays": 0,
    }
    for i, row in enumerate(data["rows"]):
        amount = AMOUNTS[i // 2]
        change = bool((i // 2 + i % 2) % 2)
        require(row["amount"] == amount and row["change"] is change, "Bad condition")
        pub = row["public"]
        products = woo_list.unpack(pub)
        require(
            len(products) == 100
            and sorted(x[0] for x in products.values()) == SKUS
            and all(
                x == ("UTC", amount, True) if x[0] == "UTC" else x[1:] == (150000, True)
                for x in products.values()
            ),
            "Bad catalog",
        )
        a, b = row["carts"]
        require(
            pub["observed"]
            <= a["at"]
            <= b["at"]
            <= row["done"]
            < pub["until"]
            == pub["observed"] + 30,
            "Deadline",
        )
        totals = []
        for rev, entry in enumerate((a, b)):
            fee = (
                0 if (amount if rev and change else amount - 10000) >= 100000 else 15000
            )
            raw = entry["raw"]
            totals.append(amount - 10000 + fee)
            require(
                raw["shipping"] == fee
                and raw["tax"] == 0
                and price_of(raw) == totals[-1],
                "Bad checkout",
            )
        require(set(row["traces"]) == set(ARMS), "Missing arm")
        for name, limit in zip(
            ARMS,
            (amount - 10000, amount - 10001, amount + 5000, amount - 10000),
            strict=True,
        ):
            counts["watches"] += 1
            expected = []
            hit = False
            for j, total in enumerate([*totals, totals[1]]):
                counts["checks"] += 1
                if j and name == "stop":
                    status = "stopped"
                    counts["held_after_stop"] += 1
                elif hit:
                    status = "repeat"
                    counts["replays"] += 1
                elif total <= limit:
                    hit = True
                    counts["eligible"] += 1
                    counts["new_on_second"] += int(j == 1)
                    expected.append(
                        {
                            "status": "candidate",
                            "total_krw": total,
                            "until": pub["until"],
                        }
                    )
                    continue
                else:
                    status = "above_limit"
                expected.append({"status": status})
            require(
                compact(expected) == compact(row["traces"][name]),
                "Unexpected agent decision",
            )
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--save", action="store_true")
    group.add_argument("--check", action="store_true")
    save = parser.parse_args().save
    data = collect() if save else json.loads(REPORT.read_bytes())
    counts = verify(data)
    if save:
        REPORT.write_bytes(compact(data) + b"\n")
    print(counts)


if __name__ == "__main__":
    main()
