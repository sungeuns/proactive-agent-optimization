"""One local seller endpoint and an isolated guest verification for each accepted trial."""

import argparse
import json
import secrets
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import lantern_plugin as lp
from tools.sale_times import require, unique

from . import allowance as a
from . import fold
from . import recheck_coupon as rc
from . import recheck_rank as rk
from . import roster_native as rn

PHP = Path(__file__).with_suffix(".php")
HOOK = """
if ($role==='lantern') {
    if (!empty($input['config']))define('OFFERWATCH_LANTERN',$input['config']);
    if ($input['op']==='read') {
        $_SERVER['REQUEST_URI']=$input['uri'];
        $_SERVER['QUERY_STRING']=parse_url($input['uri'],PHP_URL_QUERY)??'';
        parse_str($_SERVER['QUERY_STRING'],$_GET);
        $_REQUEST=$_GET;
    }
    $GLOBALS['wp_filter']['wp_loaded'][PHP_INT_MAX][]=[
        'function'=>static function() use ($input) {
            require _LAB_PHP_;
            ow_reply(lt_request($input));
        },'accepted_args'=>0];
}
""".replace("_LAB_PHP_", json.dumps(str(PHP)))
WEB = "/wp-json/offerwatch-lantern/v1/current?offerwatch_check="
LABEL = "LAB-LIGHTS"


@contextmanager
def shop():
    unpack = a.b.runtime.unpack

    def prepare(dest):
        unpack(dest)
        lp.install(dest)

    with (
        patch.object(a.b.runtime, "unpack", prepare),
        rn.shop(extra_hook=HOOK) as (ask, req),
    ):
        idx = a.setup(ask, req)
        ask("terms", cost=15000, threshold=94200, before_coupon=False)
        record = ask("lantern", op="install")
        require(record["only"])
        config = dict(
            idx["approval"],
            profile="KR-local-watch-1",
            approved=True,
            label=LABEL,
            coupon_id=record["id"],
            amount=a.DISCOUNT,
        )
        items = [
            {
                "origin": a.b.HOST,
                "root": idx["root"],
                "id": r["id"],
                "url": r["url"],
                "sku": r["sku"],
            }
            for r in idx["rows"].values()
        ]
        yield ask, config, items


def read(ask, config, **extra):
    check = secrets.token_hex(16)
    uri = WEB + check + extra.pop("suffix", "")
    row = ask("lantern", op="read", uri=uri, config=config, **extra)
    require(row["status"] in (200, 404))
    if row["status"] == 200:
        require(row["body"]["check"] == check and row["cache"] == "private, no-store")
    return {
        "url": a.b.HOST + uri,
        "check": check,
        "status": row["status"],
        "body": row["body"],
    }


ROOT = lp.ROOT
OUT = ROOT / "results/measured/lantern.json"
PIN = "5334a7a4b6651551f490caa810e83ce2370309ddc9d073c5a19740bfbce7c7da"
EXTRA = {
    "anonymous": "person",
    "used": "person",
    "race": "cap",
    "reopen": "last",
    "remove": "both",
    "revoke": "both",
}
CHANGES = {"reopen": "both", "remove": "deny", "race": "spent"}
WINDOW = 3400


def sources():
    paths = [
        "research/lantern-plan.ko.md",
        "optional/lantern.php",
        "optional/lantern_worker.cjs",
        "optional/recheck_rank.cjs",
        "tools/lantern.cjs",
        "tools/bookmark.cjs",
        "tools/lantern_plugin.py",
        "optional/roster_native.php",
        "optional/woo/rest.php",
        "woocommerce/offerwatch-allowance/offerwatch-allowance.php",
        "woocommerce/offerwatch-delivery/offerwatch-delivery.php",
        "woocommerce/offerwatch-lantern/offerwatch-lantern.php",
        "results/measured/roster-native.json",
    ]
    return {s: fold.digest(ROOT / s) for s in paths}


def worker(op, **data):
    r = subprocess.run(
        ["node", "optional/lantern_worker.cjs"],
        cwd=ROOT,
        check=False,
        input=json.dumps({"op": op, **data}),
        text=True,
        timeout=15,
        capture_output=True,
    )
    require(not r.returncode, r.stderr)
    return json.loads(r.stdout, object_pairs_hook=unique)


def grant(items, end, customer=False):
    return {
        "items": items,
        "authorized": True,
        "customer": customer,
        "end": end,
        "budget": a.BUDGET,
        "discount": a.DISCOUNT,
        "label": LABEL,
        "watch": secrets.token_hex(16),
    }


def compact(m):
    return [m["id"] - 19, m["minimum"]] if m["state"] == "verify" else None


def fact(rows):
    best = rc.winner(rows)
    return [best, rows[best - 1][2]] if best else None


def quote(ask, cfg, g, first, choice, context):
    require(choice["state"] == "verify" and g["authorized"])
    r = ask("lantern", op="quote", id=choice["id"], config=cfg, context=context)
    require(r["requests"] == 5)
    return {
        "watch": g["watch"],
        "check": first["check"],
        "id": choice["id"],
        "label": LABEL,
        "checked": int(time.time()),
        "cart": r["cart"],
        "proof": r["proof"],
    }


def safe_body(r):
    if r["status"] == 404:
        require(r["body"] is None)
        return
    raw = json.dumps(r, ensure_ascii=False).lower()
    require(
        not any(
            s in raw
            for s in (
                "save10",
                "@",
                "email",
                "postcode",
                "limit",
                "usage",
                "l-ascii",
                "coupon_id",
                "gla_",
                "budget",
            )
        )
    )
    require([s[0] for s in r["body"]["rows"]] == list(range(20, 32)))
    require(set(r["body"]["targets"]) <= set(range(20, 32)))


def shared(ask, config, items, pool):
    ask("roster_change", stage="both")
    observations = []
    for count in (0, 1, 10, 100):
        end = int(time.time()) + 30
        group = [grant([items[5] if i < count else items[0]], end) for i in range(100)]
        first = read(ask, config)
        safe_body(first)
        choices = worker("batch", grants=group, first=first)
        selected = [
            i for i, choice in enumerate(choices) if choice["state"] == "verify"
        ]
        require(selected == list(range(count)))
        # Only ten actual carts are scheduled in the mixed group. Other group
        # sizes are projections to avoid timing out private checks in a burst.
        confirmed = None
        if count == 10:

            def one(i, group=group, first=first, choices=choices):
                return quote(ask, config, group[i], first, choices[i], "anonymous")

            receipts = list(pool.map(one, selected))
            last = read(ask, config)
            safe_body(last)
            matches = worker(
                "batchConfirm",
                grants=group[:count],
                first=first,
                receipts=receipts,
                last=last,
            )
            confirmed = sum(
                m.get("total") == 94200 and m.get("sku") == "L-BULK006" for m in matches
            )
            require(confirmed == count)
        observations.append(
            {
                "watchers": 100,
                "carts": count,
                "confirmed": confirmed,
                "independent": 100 + 2 * count,
                "firstOnly": 1 + 2 * count,
                "both": 1 + int(count > 0) + count,
            }
        )
    return observations


def measure():
    base = rn.load()
    with (
        shop() as (ask, config, items),
        fold.observer(recheck_rank=True) as (browser, send, get),
        ThreadPoolExecutor(max_workers=4) as pool,
        tempfile.TemporaryDirectory() as tmp,
    ):
        data = {
            "sources": sources(),
            "versions": ask("versions"),
            "chromium": browser,
            "trials": [],
            "controls": {},
        }

        def screen(op, **kwargs):
            send({"op": op, **kwargs})
            return get()

        def oracle(item):
            return rc.project(a.b.guest(ask, item["id"]), item["sku"])

        path = Path(tmp) / "watch.sqlite"
        for name in rn.STAGES + list(EXTRA):
            print(name, flush=True)
            before = EXTRA.get(name, name)
            actual = ask("roster_change", stage=before)
            require(actual["source"] == rn.native(before))
            if name == "used":
                require(ask("lantern", op="used") == {"ok": True})
            cfg = dict(config, approved=name != "withdrawn")
            g = grant(items, int(time.time()) + 12, customer=name in ("person", "used"))
            rk.save(path, g)
            del g
            t = rk.ms()
            require(screen("start", end=t + WINDOW)["ok"])
            first = read(ask, cfg)
            safe_body(first)
            g = rk.read(path)
            choice = worker("select", grant=g, first=first)
            receipt = None
            last = None
            final = None
            entries = {}
            if choice["state"] == "verify":
                ctx = (
                    "used"
                    if name == "used"
                    else "fresh"
                    if g["customer"]
                    else "anonymous"
                )
                receipt = quote(ask, cfg, g, first, choice, ctx)
                if name in CHANGES:
                    ask("roster_change", stage=CHANGES[name])
                if name == "revoke":
                    g["authorized"] = False
                    rk.save(path, g)
                g = rk.read(path)
                if worker("recheck", grant=g, first=first, receipt=receipt)["allowed"]:
                    last = read(ask, cfg)
                    safe_body(last)
                    evaluation = worker(
                        "final", grant=g, first=first, receipt=receipt, last=last
                    )
                    final = compact(evaluation["choice"])
                    match = evaluation["match"]
                    if match["state"] == "matched":
                        require(match["until"] * 1000 >= t + WINDOW)
                        entries["fresh"] = {
                            "sku": match["sku"],
                            "total": match["total"],
                        }
            require(rk.ms() < t + WINDOW - 700)
            require(screen("show", entries=entries)["ok"])
            delay = rk.ms() - t
            send({"op": "finish"})
            # Separate seller-side ground truth. No customer cart after revocation.
            reference = list(pool.map(oracle, items)) if name in rn.STAGES else None
            prior = None
            truth = None
            if reference is not None:
                expected = base["states"][name]
                require(reference == expected["carts"])
                truth = fact(reference) if expected["approved"] else None
                if rn.projection(expected, base["offers"]) is not None:
                    prior = truth
            elif name in ("reopen", "remove"):
                ref = list(pool.map(oracle, items))
                require(ref == base["states"][CHANGES[name]]["carts"])
                truth = fact(ref)
            result = get()
            require(result["late"] == 0 and len(result["writes"]) == len(entries))
            written = next(iter(result["writes"]), None)
            shown = [int(written["sku"][-3:]), written["total"]] if written else None
            row = {
                "name": name,
                "first": compact(choice),
                "final": final,
                "cart": receipt and receipt["cart"]["status"],
                "proof": receipt and receipt["proof"],
                "reads": 1 + int(last is not None),
                "visible": result["visible"]["fresh"],
                "shown": shown,
                "truth": truth,
                "prior": prior,
                "firstStatus": first["status"],
                "finalStatus": last and last["status"],
                "duration": delay,
                "frames": result["frames"],
                "targets": first["body"] and first["body"]["targets"],
                "reference": reference,
            }
            print(row["first"], row["proof"], row["shown"], truth, delay, flush=True)
            data["trials"].append(row)
        for k, cfg, kw in [
            ("unset", None, {}),
            ("optout", dict(config, approved=False), {}),
            ("private", config, {"auth": True}),
            ("extra", config, {"suffix": "&id=25"}),
            ("alias", dict(config, label="SAVE10"), {}),
            ("late", dict(config, until=1), {}),
            ("mismatch", dict(config, amount=5000), {}),
        ]:
            bad = read(ask, cfg, **kw)
            require(bad["status"] == 404)
            data["controls"][k] = bad["status"]
        data["shared"] = shared(ask, config, items, pool)
        data.update(ask("lantern", op="orders"))
        return data


def check(data):
    require(
        data["sources"] == sources()
        and data["versions"]["woocommerce"] == "11.4.1"
        and data["chromium"]
        and data["orders"] == 0
    )
    require(
        data["controls"]
        == dict.fromkeys(
            ["alias", "extra", "late", "mismatch", "optout", "private", "unset"], 404
        )
    )
    require([t["name"] for t in data["trials"]] == rn.STAGES + list(EXTRA))
    old = rn.load()
    total = {
        "prior": 0,
        "verified": 0,
        "correct": 0,
        "carts": 0,
        "reads": 0,
        "controls": 0,
        "missed": 0,
    }
    for t in data["trials"]:
        name = t["name"]
        standard = name in rn.STAGES
        base = old["states"][EXTRA.get(name, name)]
        status = (
            404 if name in ("email", "spent", "draft", "expired", "withdrawn") else 200
        )
        require(t["firstStatus"] == status)
        flags = (
            [n for n, active in enumerate(base["native"], 20) if active]
            if status == 200
            else None
        )
        require(t["targets"] == flags)
        first = fact(base["carts"]) if flags and name != "anonymous" else None
        require(t["first"] == first and t["cart"] == ("ready" if first else None))
        proof = {"person": True, "used": False}.get(name)
        require(t["proof"] is proof)
        follow = bool(first and name not in ("used", "revoke"))
        require(t["reads"] == 1 + int(follow))
        require(
            t["finalStatus"] == ((404 if name == "race" else 200) if follow else None)
        )
        changed = (
            fact(old["states"][CHANGES[name]]["carts"]) if name in CHANGES else None
        )
        expected = first if standard else changed
        require(t["truth"] == expected and t["final"] == (expected if follow else None))
        if standard:
            require(t["reference"] == base["carts"])
            require(expected == (fact(base["carts"]) if base["approved"] else None))
            require(
                t["prior"]
                == (
                    expected if rn.projection(base, old["offers"]) is not None else None
                )
            )
            total["prior"] += int(bool(t["prior"]))
            total["verified"] += int(bool(expected))
        else:
            require(t["reference"] is None and t["prior"] is None)
            total["controls"] += 1
        total["carts"] += int(t["cart"] is not None)
        total["reads"] += t["reads"]
        require(t["shown"] == (expected if standard else None))
        require(t["frames"] > 0 and 0 < t["duration"] < WINDOW - 700)
        if t["shown"]:
            require(500 <= t["visible"] <= WINDOW - t["duration"] + 100)
            total["correct"] += 1
        else:
            require(t["visible"] == 0)
            total["missed"] += int(bool(expected))
    for row, n in zip(data["shared"], (0, 1, 10, 100), strict=True):
        require(
            row
            == {
                "watchers": 100,
                "carts": n,
                "confirmed": 10 if n == 10 else None,
                "independent": 100 + 2 * n,
                "firstOnly": 1 + 2 * n,
                "both": 1 + int(n > 0) + n,
            }
        )
    require(
        total
        == {
            "prior": 7,
            "verified": 11,
            "correct": 11,
            "carts": 16,
            "reads": 37,
            "controls": 6,
            "missed": 2,
        }
    )
    return total


def load():
    require(fold.digest(OUT) == PIN)
    data = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--measure",
        action="store_true",
        help="Run a new local session without updating measured files.",
    )
    args = parser.parse_args()
    print(check(measure() if args.measure else load()))


if __name__ == "__main__":
    main()
