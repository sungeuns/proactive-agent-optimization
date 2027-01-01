"""One local fixture, independent native carts, live order decisions and captured pixels."""

import argparse
import json
import subprocess
import time
from contextlib import contextmanager
from hashlib import sha256
from unittest.mock import patch

from tools.sale_times import require

from . import parcel_woo_rank as woo
from . import patience_store as shop

ROOT = shop.ROOT
OUT = ROOT / "results/measured/postage-store.json"
SCREEN = ROOT / "optional/postage_live.cjs"
PIN = "b460645a8fb681885119b1d67095a4a4279d062980c64d1bdc988378fee8dc98"
START = [3000, 3000, 3000, 120000]
PRICES = [99500, 99000, 98000]
TTL = 5000
RULES = {
    "threshold": [3000, 3000, 3000, 99500],
    "just_below": [3000, 3000, 3000, 99501],
    "b_exact": [501, 1000, 2001, 120000],
    "c_exact": [501, 1001, 2000, 120000],
    "two": [3000, 3000, 3000, 99000],
    "none": [501, 1001, 2001, 120000],
    "all": [3000, 3000, 3000, 98000],
    "a_exact": [500, 1001, 2001, 120000],
}
HOOK = """
if ($role==='parcel_rank' && $input['op']==='postage') {
    require __DIR__.'/../postage_store.php';
    exit(1);
}
"""


def read(ask, cfg):
    current = shop.collect(ask, cfg)
    return current | {"local": shop.floor(ask, current["api"])}


def cart(ask, uid):
    q = woo.quote(ask, uid)
    reqs = q.pop("calls")
    require(len(reqs) == 3)
    return q | {"bytes": sum(r["bytes"] for r in reqs)}


def ensure_state(data, terms):
    local = data["local"]
    settings = local["settings"]
    require(woo.estimate(data["api"], settings) == local["floor"])
    methods = {m["method_id"]: m["settings"] for m in settings["methods"]}
    flat = methods["flat_rate"]
    actual = []
    for p in settings["products"]:
        k = p["shipping_class_id"]
        field = "class_cost_" + str(k) if k else "no_class_cost"
        actual.append(woo.won(flat[field]["value"]) + woo.won(flat["cost"]["value"]))
    actual.append(woo.won(methods["free_shipping"]["min_amount"]["value"]))
    require(actual == terms)
    require(
        local["floor"]
        == [0 if n >= terms[3] else terms[i] for i, n in enumerate(PRICES)]
    )
    require(local["bytes"] > 0 and data["bytes"] > 0)
    require(
        data["api"] == [[10 + i, "RANK-" + c, PRICES[i]] for i, c in enumerate("ABC")]
    )


def verify_cart(r, i, fee):
    require(r["item"] == 10 + i and r["unit"] == PRICES[i] and r["calculated"] is True)
    require(r["total"] == r["shown"] == PRICES[i] + fee and r["shipping"] == fee)
    require(
        r["bytes"] > 0
        and r["rates"] == [["free_shipping" if fee == 0 else "flat_rate", fee, True]]
    )


def verify(data):
    require(data["ttl"] == TTL and list(data["scenes"]) == list(RULES))
    require(data["versions"]["woocommerce"] == "11.4.1")
    for name, row in data["scenes"].items():
        before = row["prior"]
        ensure_state(before, START)
        ensure_state(row["now"], RULES[name])
        for k in ["api", "html"]:
            require(before[k] == row["now"][k])
        require(row["after"] == before)
        require(len(row["carts"]) == len(row["restored"]) == 3)
        for i in range(3):
            verify_cart(row["carts"][i], i, row["now"]["local"]["floor"][i])
            verify_cart(row["restored"][i], i, 3000)
        require(any(row["edits"]) and any(row["undo"]))
        require(
            0
            <= row["readMs"]
            <= row["planMs"]
            <= row["cartsMs"]
            <= row["paintMs"]
            <= row["closeMs"]
        )
    return data


@contextmanager
def worker(script=SCREEN):
    with subprocess.Popen(
        ["node", script, "--lab"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    ) as proc:

        def call(op, **args):
            proc.stdin.write(json.dumps({"op": op, **args}) + "\n")
            proc.stdin.flush()
            return json.loads(proc.stdout.readline())

        try:
            yield call
        finally:
            proc.stdin.close()
            require(proc.wait(timeout=20) == 0)


def capture():
    with (
        patch.object(shop, "HOOK", HOOK + shop.HOOK),
        shop.shop() as (ask, cfg),
        worker() as call,
    ):
        shop.set_state(ask, [0, 0, 0], None)
        baseline = shop.collect(ask, cfg)
        data = {
            "ttl": TTL,
            "versions": ask("versions"),
            "baseline": baseline,
            "screen": call("open", baseline=baseline, ttl=TTL),
            "scenes": {},
        }
        shop.set_state(ask, PRICES, shop.setup(base=0, a=3000, b=3000, c=3000))
        prior = read(ask, cfg)
        ensure_state(prior, START)
        for name, terms in RULES.items():
            _ready = call("register", prior=prior)
            require(_ready is True)
            edits = ask("parcel_rank", op="postage", terms=terms)
            begin = time.monotonic_ns()

            def elapsed(start=begin):
                return (time.monotonic_ns() - start) // 1000000

            now = read(ask, cfg)
            read_ms = elapsed()
            decision = call("plan", current=now)
            plan_ms = elapsed()
            carts = [cart(ask, x) for x in cfg["ids"]]
            carts_ms = elapsed()
            screen = call("show", carts=carts, elapsed=carts_ms)
            paint_ms = elapsed()
            undo = ask("parcel_rank", op="postage", terms=START)
            close_ms = elapsed()
            after = read(ask, cfg)
            restored = [cart(ask, x) for x in cfg["ids"]]
            data["scenes"][name] = {
                "edits": edits,
                "prior": prior,
                "now": now,
                "readMs": read_ms,
                "decision": decision,
                "planMs": plan_ms,
                "carts": carts,
                "cartsMs": carts_ms,
                "screen": screen,
                "paintMs": paint_ms,
                "closeMs": close_ms,
                "undo": undo,
                "after": after,
                "restored": restored,
            }
            print(name, read_ms, plan_ms, carts_ms, paint_ms, flush=True)
            prior = after
        require(call("finish") == 0)
        return verify(data)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        measured = capture()
        if not OUT.exists():
            with OUT.open("x") as file:
                json.dump(measured, file, ensure_ascii=False, separators=(",", ":"))
                file.write("\n")
    raw = OUT.read_bytes()
    print(sha256(raw).hexdigest())
    require(sha256(raw).hexdigest() == PIN)
    d = verify(json.loads(raw))
    print(
        len(d["scenes"]), "shipping updates with 3 carts before and after restoration"
    )


if __name__ == "__main__":
    main()
