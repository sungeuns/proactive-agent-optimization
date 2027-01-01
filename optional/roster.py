"""Paired disclosure and encoding experiment on the local Google merchant mapper."""

import argparse
import gzip
import html
import json
import secrets
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tools import roster_reader
from tools.sale_times import require, unique

from . import allowance as a
from . import fold
from . import recheck_coupon as rc
from . import recheck_rank as rk
from . import roster_native as rn

PHP = Path(__file__).with_suffix(".php")
HOOK = """
if ($role==='roster_move') {
    $GLOBALS['wp_filter']['wp_loaded'][PHP_INT_MAX][]=[
        'function'=>static function() use ($input) {
            require_once _LAB_PHP_;
            ow_reply(roster_select($input['position'],$input['policy']));
        },'accepted_args'=>0];
}
""".replace("_LAB_PHP_", json.dumps(str(PHP)))


def setup(ask, req):
    require(req("install_allowance") == ["offerwatch-delivery", "offerwatch-allowance"])
    idx = a.setup(ask, req)
    ask("terms", cost=15000, threshold=90000, before_coupon=False)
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
    require(len(items) == 12)
    return items, idx["approval"]


def move(ask, n, policy="normal"):
    require(ask("roster_move", position=n, policy=policy) == {"applied": n})


def prices(req, items, approval):
    check = secrets.token_hex(16)
    url = rk.worker("plan", items=items, check=check)["allowance"]
    r = req("rest", uri=a.b.uri(url), approval=approval, optin=True)
    require(r["status"] == 200 and len(r["rows"]) == 12)
    return check, {"url": url, "status": 200, "rows": r["rows"]}


ROOT = a.ROOT
OUT = ROOT / "results/measured/roster.json"
PINS = [
    "research/roster-plan.ko.md",
    "tools/bookmark.cjs",
    "tools/allowance.cjs",
    "tools/roster.cjs",
    "tools/roster_reader.py",
    "optional/roster_native.php",
    "optional/roster.php",
    "optional/roster_worker.cjs",
    "optional/roster_screen.cjs",
    "optional/woo/rest.php",
    "optional/woo/fixture.php",
    "woocommerce/offerwatch-allowance/offerwatch-allowance.php",
    "woocommerce/offerwatch-delivery/offerwatch-delivery.php",
]
MODES = ("plain", "json", "table", "roster", "direct")
LABEL = "LAB-LIGHTS"
WINDOW = 4500
PIN = "253d31c245907ad476c51c57a92be1a37dc76a11096461173569e3726303bcc8"


def dumps(x):
    return json.dumps(x, separators=(",", ":"), ensure_ascii=False)


def worker(op, **data):
    p = subprocess.run(
        ["node", "optional/roster_worker.cjs"],
        cwd=ROOT,
        input=dumps({"op": op, **data}),
        text=True,
        capture_output=True,
        check=False,
        timeout=8,
    )
    require(p.returncode == 0, p.stderr)
    return json.loads(p.stdout, object_pairs_hook=unique)


def table(packet):
    meta = {k: v for k, v in packet.items() if k not in ("rows", "eligible")}

    def row(tag, cells):
        return (
            "<tr>"
            + "".join(f"<{tag}>" + html.escape(str(v)) + f"</{tag}>" for v in cells)
            + "</tr>"
        )

    labeled = "eligible" in packet
    fields = ["id", "sku", "path", "unit", "shipping"] + (
        ["applies"] if labeled else []
    )
    markup = (
        "<table><caption>"
        + html.escape(dumps(meta), quote=False)
        + "</caption><thead>"
        + row("th", fields)
        + "</thead><tbody>"
    )
    for cells in packet["rows"]:
        mark = (
            ["yes" if cells[0] in packet.get("eligible", []) else "no"]
            if labeled
            else []
        )
        markup += row("td", cells + mark)
    return markup + "</tbody></table>"


def sources():
    return {k: fold.digest(ROOT / k) for k in PINS}


def packet(items, approval, check, reply, snapshot, read, seq):
    permit = {
        "origin": items[0]["origin"],
        "products": items,
        "approved": True,
        "label": LABEL,
        "amount": 10000,
        "until": approval["until"],
        "promotionId": "gla_16",
        "code": "EXAMPLE-ONLY",
    }
    return {
        "items": items,
        "permit": permit,
        "reply": reply,
        "snapshot": {
            k: snapshot[k]
            for k in (
                "support",
                "country_supported",
                "outside",
                "offers",
                "promo",
                "source",
            )
        },
        "check": check,
        "read": read,
        "seq": seq,
    }


def sizes(body):
    if body is None:
        return {"bytes": None, "gzip": None}
    b = body.encode("utf8")
    return {"bytes": len(b), "gzip": len(gzip.compress(b, compresslevel=6, mtime=0))}


def measure():
    with (
        rn.shop(extra_hook=HOOK) as (ask, req),
        fold.observer(roster=True) as (version, send, get),
        ThreadPoolExecutor(max_workers=4) as pool,
        tempfile.TemporaryDirectory() as temp,
    ):
        items, approval = setup(ask, req)
        path = Path(temp) / "watch.db"
        data = {
            "sources": sources(),
            "versions": ask("versions"),
            "chromium": version,
            "adapter": rn.VERSION,
            "trials": [],
            "controls": {},
        }

        def call(op, **kw):
            send({"op": op, **kw})
            return get()

        def truth(item):
            return rc.project(a.b.guest(ask, item["id"]), item["sku"])

        def collect(seq):
            at = int(time.time())
            snapshot = ask("roster_read")
            check, reply = prices(req, items, approval)
            obs = packet(items, approval, check, reply, snapshot, at, seq)
            return obs, snapshot

        move(ask, 0)
        data["first"] = list(pool.map(truth, items))
        require(data["first"] == [None] * 12)
        for seq, n in enumerate([6, 12, 2, 10, 4, 1, 8, 3, 7, 11, 5, 9], 1):
            print("start", n, flush=True)
            move(ask, 0)
            initial = ask("roster_read")
            # Retain only the approved watch, never a server secret or a cart.
            grant = {
                "items": items,
                "authorized": True,
                "end": int(time.time()) + 12,
                "after": seq - 1,
                "budget": 99000,
                "discount": 10000,
                "label": LABEL,
            }
            saved = worker("register", grant=grant, native=initial["native"])
            require(saved["state"] == "watching")
            rk.save(path, saved)
            del grant, saved
            start = rk.ms()
            end = start + WINDOW
            require(call("start", end=end)["ok"])
            move(ask, n)
            grant = rk.read(path)["grant"]
            require(grant["authorized"] and grant["end"] > int(time.time()))
            obs, snapshot = collect(seq)
            grant["check"] = obs["check"]
            published = worker("publish", input=obs)
            require(published["state"] == "ready", "projection failed")
            full = published["roster"]
            if n == 6:
                data["sample"] = full
            blind = {k: v for k, v in full.items() if k != "eligible"}
            wire = {
                "table": table(full),
                "plain": table(blind),
                "json": dumps(blind),
                "roster": dumps(full),
                "direct": None,
            }
            require(
                not any(
                    key in dumps(wire).lower()
                    for key in (
                        "example-only",
                        "save10",
                        "gla_",
                        "budget",
                        "@",
                        "postcode",
                        "coupon_id",
                    )
                )
            )
            decoded = call("parse", docs={k: wire[k] for k in ("table", "plain")})
            decoded.update({k: wire[k] for k in ("roster", "json")})
            params = {"grant": grant, "native": snapshot["native"], "data": decoded}
            selection = worker("choose", **params)
            py_choice = roster_reader.run(
                dumps({"action": "choose", "grant": grant, "roster": full})
            )
            require(
                py_choice.get("state") == "verify"
                and py_choice["id"] == selection["roster"]
            )

            def quote(k, selection=selection, seq=seq, obs=obs):
                i = selection[k]
                cart = a.b.guest(ask, i)
                return k, {
                    "cart": cart,
                    "id": i,
                    "seq": seq,
                    "label": LABEL,
                    "check": obs["check"],
                    "checked": int(time.time()),
                }

            receipts = dict(pool.map(quote, selection))
            require(ask("roster_read") == snapshot)
            entries = worker("confirm", **params, receipts=receipts)
            py_match = roster_reader.run(
                dumps(
                    {
                        "action": "confirm",
                        "grant": grant,
                        "roster": full,
                        "receipt": receipts["roster"],
                    }
                )
            )
            require(
                py_match.get("state") == "matched"
                and py_match["id"] == py_choice["id"]
                and py_match["sku"] == entries["roster"]["sku"]
                and py_match["total"] == entries["roster"]["total"]
            )
            require(rk.ms() < end - 650 and call("show", entries=entries)["ok"])
            delay = rk.ms() - start
            send({"op": "finish"})
            reference = list(pool.map(truth, items))
            winner = rc.winner(reference)
            require(winner == n)
            measured = get()
            modes = {}
            for k in MODES:
                written = next((w for w in measured["writes"] if w["mode"] == k), None)
                modes[k] = {
                    **sizes(wire[k]),
                    "visible": measured["visible"][k],
                    "chosen": next(
                        i for i, r in enumerate(items, 1) if r["id"] == selection[k]
                    ),
                    "cart": receipts[k]["cart"]["status"],
                    "shown": [int(written["sku"][-3:]), written["total"]]
                    if written
                    else None,
                }
            t = {
                "winner": n,
                "secondReader": [py_choice["id"], py_match["id"], py_match["total"]],
                "seq": seq,
                "truth": [n, reference[n - 1][2]],
                "reference": reference,
                "allowance": sizes(dumps(obs["reply"]["rows"])),
                "modes": modes,
                "delay": delay,
                "late": measured["late"],
                "frames": measured["frames"],
            }
            print(n, delay, [m["shown"] for m in modes.values()], flush=True)
            data["trials"].append(t)
        for policy in ["email", "expired"]:
            move(ask, 6, policy)
            obs, snapshot = collect(13)
            require(
                worker("publish", input=obs) == {"state": "hold"}
                and truth(items[5]) is None
            )
            data["controls"][policy] = "hold"
        revoked = {**params, "grant": {**params["grant"], "authorized": False}}
        require(
            not worker("choose", **revoked)
            and not worker("confirm", **revoked, receipts=receipts)
        )
        data["controls"]["revoked"] = "no selection or display"
        data["trials"].sort(key=lambda t: t["winner"])
        return data


def check(data):
    require(
        data["sources"] == sources()
        and data["adapter"] == "3.14.0"
        and data["versions"]["woocommerce"] == "11.4.1"
    )
    require(
        data["first"] == [None] * 12
        and data["controls"]
        == {"email": "hold", "expired": "hold", "revoked": "no selection or display"}
    )
    sample = data["sample"]
    from tools.roster_page import sample as validate_sample

    validate_sample(sample)
    require(
        sample["eligible"] == [25] and sample["seq"] == 1 and sample["rows"][5][0] == 25
    )
    trials = data["trials"]
    require(
        len(trials) == 12 and sorted(t["seq"] for t in trials) == list(range(1, 13))
    )
    stats = {m: {"hits": 0, "bytes": 0, "gzip": 0} for m in (*MODES, "allowance")}
    for n, t in enumerate(trials, 1):
        total = 90200 + (n - 1) * 800
        require(
            t["winner"] == n
            and t["truth"] == [n, total]
            and t["secondReader"] == [19 + n, 19 + n, total]
        )
        ref = [None] * 12
        ref[n - 1] = [10000, 0, total]
        require(
            t["reference"] == ref
            and t["late"] == 0
            and t["frames"] > 0
            and 0 < t["delay"] < WINDOW - 600
        )
        require(set(t["modes"]) == set(MODES))
        for k, m in t["modes"].items():
            choice = 1 if k in ["plain", "json"] else n
            hit = choice == n
            require(
                m["chosen"] == choice
                and m["cart"] == ("ready" if hit else "coupon_rejected")
            )
            require(m["shown"] == ([n, total] if hit else None))
            require(
                500 <= m["visible"] <= WINDOW - t["delay"] + 100
                if hit
                else m["visible"] == 0
            )
            stats[k]["hits"] += int(hit)
        for k, m in {**t["modes"], "allowance": t["allowance"]}.items():
            if k == "direct":
                require(m["bytes"] is None and m["gzip"] is None)
            else:
                require(0 < m["gzip"] < m["bytes"])
                for unit in ("bytes", "gzip"):
                    stats[k][unit] += m[unit]
        for k in ("table", "roster"):
            baseline = "json" if k == "roster" else "plain"
            require(t["modes"][k]["bytes"] > t["modes"][baseline]["bytes"])
    return stats


def load():
    require(fold.digest(OUT) == PIN, "measured roster has changed")
    data = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--measure",
        action="store_true",
        help="Run an isolated store without overwriting the archived trial.",
    )
    args = parser.parse_args()
    print(dumps(check(measure() if args.measure else load())))


if __name__ == "__main__":
    main()
