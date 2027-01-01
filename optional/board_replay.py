"""Same public facts through the shipped worker. All clocks and customer plans simulated."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from tools import board
from tools.sale_times import require

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/board-replay.json"
OBS = OUT.with_name("board-woo.json")
JS = Path(__file__).with_suffix(".cjs")
EXT = ROOT / "examples/pin-extension"
PHASES = ("base", "sparse", "broad", "shipping", "stock", "expired")


def sources():
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (
            JS,
            OBS,
            EXT / "worker.js",
            EXT / "proof.js",
            ROOT / "tools/board.py",
            ROOT / "tools/delivery_check.py",
        )
    }


def prepare():
    raw = json.loads(OBS.read_bytes())
    require(raw["orders"] == 0 and len(raw["ids"]) == 100)
    result = {}
    for name in PHASES:
        src = raw["phases"][name]
        require(len(src["products"]) == len(src["carts"]) == 100)
        carts = {}
        by_id = {r["id"]: r for r in src["products"]}
        for pid, cart in zip(raw["ids"], src["carts"], strict=True):
            p = by_id[pid]
            require(p["permalink"].startswith("http://offerwatch.invalid/"))
            p["permalink"] = p["permalink"].replace("http://", "https://", 1)
            del p["on_sale"]
            d = p["extensions"]["offerwatch-delivery"]
            if cart["status"] == "unavailable":
                require(not d and not p["is_in_stock"])
                carts[pid] = None
            else:
                require(
                    cart["sku"] == p["sku"]
                    and cart["currency"] == "KRW"
                    and cart["status"] == "ready"
                )
                require(
                    d["total"] == cart["total"]
                    and d["until"] * 1000 - src["end_ms"] >= 62000
                )
                carts[pid] = cart["total"]
        value = board.build(src["products"], src["check"], src["end_ms"] // 1000)
        compact = board.encode(value)
        html = board.visible(value).decode()
        # Restricted SKU and origin alphabet. Raw marker, guest carts and profiles excluded.
        hidden = html.replace(
            "</html>",
            '<script type="application/json">' + compact.decode() + "</script></html>",
        )
        result[name] = {
            "board": value,
            "bytes": len(compact),
            "html": html,
            "hidden": hidden,
            "at": src["end_ms"],
            "products": src["products"],
            "carts": carts,
        }
    return result


def measure():
    data = prepare()
    proc = subprocess.run(
        ["node", JS],
        input=json.dumps(data).encode(),
        stdout=subprocess.PIPE,
        check=True,
        timeout=70,
    )
    return {"source": sources(), "results": json.loads(proc.stdout)}


def hour(report, width, ending="sparse", minutes=1):
    """One repeated quiet period + a final measured wave. Prices held, observations renewed."""
    require(ending in PHASES and minutes in (1, 15))
    rounds = 59 if minutes == 1 else 95
    updates = 360 if minutes == 1 else 8640
    parts = [report["results"][key][str(width)] for key in ("base", ending)]
    result = {}
    for arm in ("direct", "board", "html", "hidden"):
        totals = {
            k: parts[0][arm][k] * (rounds - 1) + parts[1][arm][k] for k in parts[0][arm]
        }
        generate = 0 if arm == "direct" else updates
        result[arm] = totals | {
            "published": generate,
            "registration": 200,
            "dynamic": totals["api"] + 200 + generate,
            "client": totals["api"] + 200 + totals["static"],
        }
    return result


def verify(report):
    data = prepare()
    require(report["source"] == sources())
    require(list(report["results"]) == list(PHASES))
    summary = {}
    for name, phase in data.items():
        counts = report["results"][name]
        require(set(counts) == {"1", "5", "20"})
        eligible = sum(
            price is not None and price <= 100000 for price in phase["carts"].values()
        )
        for w, arms in counts.items():
            width = int(w)
            direct = arms["direct"]
            require(
                direct["api"] == 100 + direct["groups"]
                and direct["static"] == 0
                and direct["hits"] == width * eligible
            )
            require(direct["productRows"] == 100 * width + eligible * width)
            require(
                set(arms) == {"direct", "board", "html", "hidden", "late", "expired"}
            )
            for key, row in arms.items():
                require(all(type(n) is int and n >= 0 for n in row.values()))
                require(row["false"] == row["wrongAmount"] == 0)
                require(row["hits"] + row["missed"] == eligible * width)
                if key == "direct":
                    continue
                require(row["static"] == 100)
                if key == "late":
                    require(row["hits"] == row["api"] == 0 and row["screened"] == 100)
                    continue
                require(
                    row["hits"] == eligible * width
                    and row["groups"] == direct["groups"]
                )
                require(row["api"] + row["screened"] == direct["api"])
                if key == "expired":
                    require(row["screened"] == 0 and row["bytes"] > direct["bytes"])
                else:
                    require(
                        row["productRows"] + width * row["screened"]
                        == direct["productRows"]
                    )
                    require((row | {"bytes": 0}) == (arms["board"] | {"bytes": 0}))
                    size = (
                        phase["bytes"] if key == "board" else len(phase[key].encode())
                    )
                    require(
                        row["bytes"] - size * 100
                        == arms["board"]["bytes"] - phase["bytes"] * 100
                    )
        v = counts["1"]
        summary[name] = {k: v[k]["api"] for k in ("direct", "board")} | {
            "eligible": eligible,
            "late_misses": v["late"]["missed"],
        }
    return summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    report = measure() if args.measure else json.loads(OUT.read_bytes())
    print(verify(report))
    if args.measure:
        OUT.write_text(json.dumps(report, separators=(",", ":")) + "\n")
    for width in (1, 5, 20):
        print(width, hour(report, width))
