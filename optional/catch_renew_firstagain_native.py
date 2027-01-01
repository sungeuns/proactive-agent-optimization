"""Check redacted Store API observations, synthetic reconstruction and CLI results."""

import json
from hashlib import sha256
from pathlib import Path

from . import catch_renew_firstagain_native_live as live

adapter = live.adapter
agent = live.agent
need = agent.need
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/catch-renew-firstagain-native.json"
RAW = OUT.parent / "measured" / OUT.name
SHA = "110e3361907921d6186e95647fc024bd3ef878583c5bca7f59a2d8d66baab33e"
FILES = [
    "woocommerce/offerwatch-firstagain/offerwatch-firstagain.php",
    "optional/woo/bootstrap.php",
    "optional/woo/runtime.py",
    "optional/catch_renew_firstinbox_store.php",
    "optional/catch_renew_firstagain_seller_live.py",
    "optional/catch_renew_firstagain_seller_repeat.py",
    "tools/offerwatch_renew_firstagain.py",
    "tools/offerwatch_renew_firstagain_cart.py",
    "research/catch-renew-firstagain-native-plan.ko.md",
    "research/catch-renew-firstagain-native-pipe-plan.ko.md",
    *(
        f"optional/catch_renew_firstagain_native_{n}"
        for n in ("live.py", "run.sh", "pipe.py", "pipe.sh")
    ),
]
CASES = [
    ("unpublished", 95000, 5000, 0, 0, "hold"),
    ("enrolled", 95000, 5000, 0, 1, "registered"),
    ("repeat", 95000, 5000, 0, 1, "seen"),
    ("other", 95000, 5000, 0, 0, "hold"),
    ("coupon", 95000, 5000, 3000, 0, "hold"),
    ("intermediate", 98000, 5000, 0, 0, "hold"),
    ("continuous", 98000, 2000, 0, 2, "continuous"),
    ("recovered", 95000, 5000, 0, 4, "candidate"),
    ("unsupported", 95000, 5000, 0, 0, "hold"),
]


def sources():
    return {k: sha256((ROOT / k).read_bytes()).hexdigest() for k in FILES}


def raw():
    data = RAW.read_bytes()
    need(sha256(data).hexdigest() == SHA)
    return json.loads(data, object_pairs_hook=agent.unique)


def simulate(cart):
    """Rebuild only the validation fields on a synthetic protocol fixture."""
    d = adapter.specimen()
    d["billing_address"] = {}
    d["extensions"] = cart["extensions"]
    p, f = str(cart["price"]), str(cart["fee"])
    d["items"][0]["prices"]["price"] = p
    d["items"][0]["totals"].update(line_subtotal=p, line_total=p)
    d["totals"].update(total_items=p, total_shipping=f, total_price=str(cart["total"]))
    d["shipping_rates"][0]["shipping_rates"][0]["price"] = f
    return live.encode(d)


def verify(v):
    need(
        v["versions"]["wordpress"] == "7.2"
        and v["versions"]["woocommerce"] == "11.4.1"
        and v["orders"] == 0
    )


def summarize(data):
    need(data["sources"] == sources())
    lab = data["summary"]
    pipe = data["pipe"]
    verify(lab)
    verify(pipe)
    need(
        lab["versions"]["timezone"] == "UTC"
        and pipe["versions"]["timezone"] == "Asia/Seoul"
    )
    until = lab["watch"]["until"]
    watch = {
        "shop": "trial",
        "sku": "INBOX-0",
        "until": until,
        "enabled": True,
        "limit": 100000,
    }
    need(lab["watch"] == watch)
    commits = lab["commits"]
    need(
        agent.validate({"sku": "INBOX-0", "currency": "KRW", "rows": commits})
        == commits
    )
    for idx, (r, terms) in enumerate(
        zip(
            commits,
            [(95000, 5000), (98000, 2000), (98000, 2001), (95000, 5000)],
            strict=True,
        ),
        1,
    ):
        need(r[0] == idx and r[2:] == [*terms, until])
    previous = None
    accepted = []
    for r, (name, p, f, discount, length, action) in zip(
        lab["reads"], CASES, strict=True
    ):
        need(
            r["name"] == name
            and r["action"] == action
            and r["totals"] == [[p, discount, f, p + f - discount, []]]
        )
        need(r["bytes"] > 0 and r["reviewed"] >= r["checked"])
        expected = (
            [200, 200, 201] if name in ("unpublished", "other", "coupon") else [200]
        )
        need(r["codes"] == expected + ([200] if discount else []))
        if not length:
            need("cart" not in r and "cartBytes" not in r)
            continue
        cart = r["cart"]
        need(
            cart["price"] == p
            and cart["fee"] == f
            and cart["checked_ms"] == r["checked"]
        )
        need(cart["extensions"][agent.EXT]["rows"] == commits[:length])
        sample = simulate(cart)
        need(
            adapter.extract(
                sample, watch["shop"], watch["sku"], r["checked"], r["reviewed"]
            )
            == cart
        )
        choice = agent.evaluate(watch, previous, cart, r["reviewed"])
        need(choice["action"] == action)
        need(len(live.encode({"cart": cart})) == r["cartBytes"] < r["bytes"])
        accepted.append(r)
        if name == "recovered":
            need(choice["lastAbove"] == 3)
            need(
                live.probe(sample, r["checked"], r["reviewed"], cart)
                == lab["rejections"]
            )
        previous = commits[length - 1]
    need(
        pipe["refused"] is True
        and pipe["after"] == {"action": "inactive"}
        and pipe["cancel"] == {"action": "cancelled"}
    )
    for i, (s, r) in enumerate(zip(pipe["steps"], accepted, strict=True)):
        need(s["operation"] == ("check" if i else "register"))
        need(
            s["action"] == r["action"]
            and s["seq"] == r["cart"]["extensions"][agent.EXT]["rows"][-1][0]
        )
        need(s["total"] == 100000 and 0 < s["extractUs"] <= s["bothUs"])
        need(s["projectedBytes"] == r["cartBytes"] and s["sourceBytes"] == r["bytes"])
    elapsed = [s["bothUs"] for s in pipe["steps"]]
    return {
        "sha256": SHA,
        "accepted": len(accepted),
        "held": len(CASES) - len(accepted),
        "sourceBytes": sum(r["bytes"] for r in accepted),
        "projectedBytes": sum(r["cartBytes"] for r in accepted),
        "faults": len(lab["rejections"]),
        "steps": [s["action"] for s in pipe["steps"]],
        "minMaxUs": [min(elapsed), max(elapsed)],
        "afterCancel": pipe["after"]["action"],
    }


def check():
    d = summarize(raw())
    need(d == json.loads(OUT.read_bytes()))
    return d


if __name__ == "__main__":
    print(json.dumps(check()))
