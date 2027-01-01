"""Read price HTML, public product data, local schedules and separate guest carts."""

import argparse
import json
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import parcel_woo_rank as lab

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "results/measured/patience-store.json"
DIGEST = "5ed4f671393fabd61d65fe1c5591a29d4624f73c7573d69561107a32050a013f"
HOOK = """
if ($role==='parcel_rank' && in_array($input['op'],['values','visible'],true)) {
    require __DIR__.'/../patience_store.php';
    exit(1);
}
"""


@contextmanager
def shop():
    with patch.object(lab, "ROLE", HOOK + lab.ROLE), lab.shop() as (ask, cfg):
        require(cfg["ids"] == [10, 11, 12])
        yield ask, cfg


def setup(**extra):
    return lab.conditions(
        **({"base": 2500, "a": 0, "b": 0, "c": 0, "minimum": 120000} | extra)
    )


def matrix():
    almost = [97501, 97500, 97501]
    flat = [97500] * 3
    return {
        "price_a": ([99500, 100001, 100500], setup(minimum=90000), None),
        "price_b": ([100500, 99500, 100001], setup(minimum=90000), None),
        "price_c": ([100001, 100500, 99500], setup(minimum=90000), None),
        "cent": (almost, setup(), None),
        "class": (flat, setup(a=1, b=1), None),
        "free": ([99500, 99000, 98000], setup(minimum=99500), None),
        "all": ([97000] * 3, setup(), None),
        "none": ([97501] * 3, setup(), None),
        "no_rate": (flat, setup(base="", a=2500, b=2501, c=""), None),
        "waived_late": ([99500, 99000, 98000], setup(), setup(minimum=99500)),
        "fee_late": (flat, setup(a=1, c=1), setup(b=1, c=1)),
        "island": (flat, setup(postal=True), None),
    }


def set_state(ask, prices, spec):
    if spec is not None:
        ask("parcel_rank", op="change", spec=spec)
    require(ask("parcel_rank", op="values", sales=prices) == [])


def collect(ask, cfg):
    visible = ask("parcel_rank", op="visible")
    r, rows = lab.read(ask, cfg, lab.STORE, False)
    require(r["status"] == 200 and [x["id"] for x in rows] == cfg["ids"])
    require(
        all(
            x["type"] == "simple"
            and x["is_purchasable"]
            and x["is_in_stock"]
            and x["prices"]["currency_code"] == "KRW"
            and x["prices"]["currency_minor_unit"] == 0
            for x in rows
        )
    )
    public = [[x["id"], x["sku"], int(x["prices"]["price"])] for x in rows]
    return {"html": visible, "api": public, "bytes": r["bytes"]}


def floor(ask, public):
    local = ask("parcel_rank", op="local")
    settings = json.loads(local["body"])
    return {
        "settings": settings,
        "floor": lab.estimate(public, settings),
        "bytes": local["bytes"],
    }


def gather():
    with shop() as (ask, cfg):
        set_state(ask, [0] * 3, None)
        out = {"versions": ask("versions"), "baseline": collect(ask, cfg), "cases": {}}
        for name, (prices, spec, next_spec) in matrix().items():
            print("capture", name, flush=True)
            set_state(ask, prices, spec)
            source = collect(ask, cfg)
            initial = floor(ask, source["api"])
            if next_spec is not None:
                set_state(ask, prices, next_spec)
                newer = collect(ask, cfg)
                require(
                    newer["api"] == source["api"] and newer["html"] == source["html"]
                )
            final = floor(ask, source["api"])
            receipts = []
            for uid in cfg["ids"]:
                q = lab.quote(ask, uid, "99999" if name == "island" else "04524")
                calls = q.pop("calls")
                require(len(calls) == 3)
                receipts.append(q | {"bytes": sum(k["bytes"] for k in calls)})
            out["cases"][name] = source | {
                "initial": initial,
                "final": final,
                "receipts": receipts,
            }
        return out


def check(d):
    require(list(d["cases"]) == list(matrix()))
    require(d["versions"]["woocommerce"] == "11.4.1")
    for group in (d["baseline"], *d["cases"].values()):
        require(len(group["html"]) == len(group["api"]) == 3)
        for fragment, (_id, sku, amount) in zip(
            group["html"], group["api"], strict=True
        ):
            require(fragment.startswith(f'<article><span class="sku">{sku}</span>'))
            require(fragment.endswith("</p></article>"))
            require(f"&#8361;</span>{amount:,}</bdi></span>" in fragment)
            require(
                fragment.count("woocommerce-Price-amount")
                == (1 if amount == 125000 else 2)
            )

    require(
        d["baseline"]["api"]
        == [[i + 10, "RANK-" + letter, 125000] for i, letter in enumerate("ABC")]
    )
    for name, r in d["cases"].items():
        amounts, _spec, change = matrix()[name]
        require(len(r["receipts"]) == 3 and r["bytes"] > 0)
        require(
            r["api"]
            == [
                [i + 10, "RANK-" + letter, amounts[i]] for i, letter in enumerate("ABC")
            ]
        )
        for k in ("initial", "final"):
            f = r[k]
            require(
                f["bytes"] > 0 and lab.estimate(r["api"], f["settings"]) == f["floor"]
            )
        if change is None:
            require(r["initial"] == r["final"])
        else:
            require(r["initial"]["floor"] != r["final"]["floor"])
        for i, q in enumerate(r["receipts"]):
            require(q["item"] == i + 10 and q["unit"] == amounts[i] and q["bytes"] > 0)
            if q["rates"]:
                require(
                    q["calculated"]
                    and q["total"] == q["shown"] == q["unit"] + q["shipping"]
                )
                require(
                    [rate for _, rate, selected in q["rates"] if selected]
                    == [q["shipping"]]
                )
            else:
                require(q["total"] is None and q["shipping"] is None)
            if r["final"]["floor"] is not None:
                require(q["shipping"] == r["final"]["floor"][i])
    return d


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        d = check(gather())
        if DATA.exists():
            require(d == json.loads(DATA.read_bytes()))
        else:
            with DATA.open("x", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=2)
                f.write("\n")
    raw = DATA.read_bytes()
    print(sha256(raw).hexdigest())
    require(sha256(raw).hexdigest() == DIGEST)
    for name, r in check(json.loads(raw))["cases"].items():
        print(
            name,
            r["initial"]["floor"],
            r["final"]["floor"],
            [q["total"] for q in r["receipts"]],
        )


if __name__ == "__main__":
    main()
