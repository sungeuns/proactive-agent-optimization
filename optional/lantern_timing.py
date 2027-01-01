"""Measure one early or one deferred check per watch in an isolated Woo store."""

import argparse
import json
import secrets
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import lantern_timing_plugin as plugin
from tools.sale_times import require, unique

from . import lantern as lt

ROOT = lt.ROOT
OUT = ROOT / "results/measured/lantern-timing.json"
PIN = "3da00ee18cd4eac2c769f89f8338ddb6730149a1a49e460107e31ce42e6ddf53"
HOOK = """
if ($role==='timing') {
    if (!empty($input['config']))define('OFFERWATCH_LANTERN',$input['config']);
    if (isset($input['timing']))define('OFFERWATCH_TIMING',$input['timing']);
    if ($input['op']==='read') {
        $_SERVER['REQUEST_URI']=$input['uri'];
        $_SERVER['QUERY_STRING']=parse_url($input['uri'],PHP_URL_QUERY)??'';
        parse_str($_SERVER['QUERY_STRING'],$_GET);
        $_REQUEST=$_GET;
    }
    $GLOBALS['wp_filter']['wp_loaded'][PHP_INT_MAX][]=[
        'function'=>static function() use ($input) {
            require _TIMING_PHP_;
            ow_reply(ow_time_fixture($input));
        },'accepted_args'=>0];
}
""".replace("_TIMING_PHP_", json.dumps(str(Path(__file__).with_suffix(".php"))))


@contextmanager
def shop():
    with (
        patch.object(lt, "HOOK", lt.HOOK + HOOK),
        patch.object(lt.lp, "install", plugin.install),
        lt.shop() as (ask, cfg, items),
    ):
        ask("roster_change", stage="both")
        yield ask, cfg, [items[5]]


def consent(cfg, **changes):
    data = {
        "label": cfg["label"],
        "coupon_id": cfg["coupon_id"],
        "expires": True,
        "last": True,
        "seconds": 10,
    }
    return data | changes


def read(ask, cfg, timing, auth=False):
    token = secrets.token_hex(16)
    uri = lt.WEB + token
    row = ask("timing", op="read", uri=uri, config=cfg, timing=timing, auth=auth)
    response = {
        "url": lt.a.b.HOST + uri,
        "check": token,
        "status": row["status"],
        "body": row["body"],
    }
    require(row["status"] in (404, 200))
    lt.safe_body(response)
    if row["status"] == 200:
        require(row["cache"] == "private, no-store" and row["body"]["check"] == token)
    formats = {k: row[k] for k in ("html", "json")}
    if row["json"]:
        require(row["status"] == 200 and row["html"])
        meta = json.loads(row["json"], object_pairs_hook=unique)
        require(set(meta) == {"read", "check", "until", "label", "expires", "last"})
        require(all(meta[k] == row["body"][k] for k in ("check", "read", "label")))
        require(
            meta["until"] <= row["body"]["until"]
            and "save10" not in str(formats).lower()
        )
    else:
        require(row["html"] is None)
    return response, formats


def request(ask, op, **kwargs):
    return ask("timing", op=op, **kwargs)


def start(ask, limit=0, expires=None):
    require(
        request(ask, "start", limit=limit, expires=expires)
        == {"held": 0, "used": 0, "limit": limit}
    )


def command(doc, python=False):
    cmd = (
        [sys.executable, "-B", "tools/lantern_timing_reader.py"]
        if python
        else ["node", "tools/lantern_timing.cjs"]
    )
    val = subprocess.check_output(
        cmd, input=json.dumps(doc), text=True, cwd=ROOT, timeout=8
    )
    return json.loads(val, object_pairs_hook=unique)["state"]


def head(ask, cfg, items, pool):
    start(ask, 1)
    settings = consent(cfg)
    for alt in (
        None,
        consent(cfg, expires=False, last=False),
        consent(cfg, label="NO"),
        consent(cfg, coupon_id=1),
        consent(cfg, seconds=0),
    ):
        main, formats = read(ask, cfg, alt)
        require(main["status"] == 200 and formats["json"] is None)
    main, formats = read(ask, cfg, settings, True)
    require(main["status"] == 404 and formats["json"] is None)
    main, formats = read(ask, cfg, settings)
    require(formats["json"] and json.loads(formats["json"])["last"] is True)
    grants = [lt.grant(items, int(time.time()) + 14) for _ in range(8)]

    def quote(g):
        return lt.quote(
            ask, cfg, g, main, lt.worker("select", grant=g, first=main), "anonymous"
        )

    receipts = list(pool.map(quote, grants))
    last = lt.read(ask, cfg)
    matches = lt.worker(
        "batchConfirm", grants=grants, first=main, receipts=receipts, last=last
    )
    verified = sum(m.get("total") == 94200 for m in matches)
    require(verified == 8)

    def one(i):
        return request(ask, "hold", index=i)["ok"]

    slots = list(pool.map(one, range(8)))
    require(slots.count(True) == 1)
    held = request(ask, "count")["held"]
    require(held == 1)
    busy = read(ask, cfg, settings)
    require(busy[0]["status"] == 404 and busy[1]["json"] is None)
    require(request(ask, "release", index=slots.index(True))["held"] == 0)
    require(read(ask, cfg, settings)[0]["status"] == 200)
    return {
        "matched": verified,
        "attempted": len(slots),
        "held": held,
        "hidden": busy[0]["status"],
        "restored": True,
    }


# Only the experiment orchestrator receives these future interventions.
# Seconds relative to start, total allowance, change between observations.
CASES = {
    "steady": (12, 0, ""),
    "short": (3, 0, ""),
    "openEnd": (None, 0, ""),
    "shortView": (12, 0, ""),
    "oneSpent": (12, 1, "deplete"),
    "oneLeft": (12, 1, ""),
    "twoSpent": (12, 2, "deplete"),
    "heldSpent": (12, 2, "deplete"),
    "released": (12, 2, "release"),
    "private": (12, 1, "deplete"),
    "hiddenEnd": (3, 0, ""),
    "laterOnly": (3, 1, ""),
    "noSignal": (12, 1, "deplete"),
    "noSignalShort": (3, 1, ""),
    "revoked": (12, 0, "cancel"),
    "racing": (12, 1, "race"),
}
MODES = ["immediate", "scheduled", "ttl", "end", "html", "json"]
PANEL = dict(
    zip(MODES, ["old", "cart", "shipping", "reuse", "late", "fresh"], strict=True)
)
WINDOW = 2800


def sources():
    return lt.sources() | {
        f: lt.fold.digest(ROOT / f)
        for f in (
            "research/lantern-timing-plan.ko.md",
            "tools/lantern_timing.cjs",
            "tools/lantern_timing_reader.py",
            "tools/lantern_timing_plugin.py",
            "optional/lantern_timing.php",
            "woocommerce/offerwatch-lantern/timing.php",
            "woocommerce/offerwatch-lantern/readme.txt",
        )
    }


def decide(first, formats, plan, pool):
    data = json.loads(formats["json"], object_pairs_hook=unique)
    args = dict(plan, label=lt.LABEL, check=first["check"], now=int(time.time()))
    inputs = [
        (dict(args, format=fmt, body=body), py)
        for fmt, body in formats.items()
        for py in (False, True)
    ]
    inputs.append(
        (dict(args, limited=False, format="json", body=formats["json"]), False)
    )
    answers = list(pool.map(lambda p: command(*p), inputs))
    require(
        answers[0] in ("now", "later")
        and len(set(answers[:4])) == 1
        and answers[4] in ("now", "later")
    )
    early = plan["early"]
    result = [
        early,
        False,
        early and data["until"] <= args["at"] + args["lead"],
        answers[4] == "now",
        answers[0] == "now",
        answers[3] == "now",
    ]
    return dict(zip(MODES, result, strict=True))


def pause(until):
    time.sleep(max(0, (until - lt.rk.ms()) / 1000))
    require(until <= lt.rk.ms() < until + 250)


def trial(ask, cfg, items, pool, screen, db, name):
    expires, limit, action = CASES[name]
    begin = int(time.time()) + 2
    start(ask, limit, begin + expires if expires else None)
    if name in ("heldSpent", "released"):
        require(request(ask, "hold", index=0)["ok"])
    settings = consent(
        cfg,
        expires=name != "hiddenEnd",
        last=name != "private",
        seconds=3 if name == "shortView" else 10,
    )
    state = {
        "plan": {
            "at": begin + 4,
            "lead": 2,
            "early": name != "laterOnly",
            "limited": name not in ("noSignal", "noSignalShort"),
        },
        "grants": {k: lt.grant(items, begin + 12) for k in MODES},
        "spent": [],
    }
    lt.rk.save(db, state)
    row = {"name": name, "slots": []}
    for slot in range(2):
        if slot:
            if action == "deplete":
                request(ask, "deplete")
            elif action == "release":
                require(request(ask, "release", index=0)["held"] == 0)
            elif action == "cancel":
                state = lt.rk.read(db)
                for g in state["grants"].values():
                    g["authorized"] = False
                lt.rk.save(db, state)
        t = (begin + 4 * slot) * 1000
        pause(t)
        state = lt.rk.read(db)
        g = state["grants"]
        if not all(grant["authorized"] for grant in g.values()):
            row["slots"].append(None)
            break
        require(screen("start", end=t + WINDOW)["ok"])
        first, formats = read(ask, cfg, settings)
        if not slot:
            require(first["status"] == 200 and formats["json"])
            meta = json.loads(formats["json"])
            state["now"] = decide(first, formats, state["plan"], pool)
            row.update(
                now=state["now"],
                view=meta["until"] - begin,
                expiry=meta["expires"] - begin if meta["expires"] else None,
                last=meta["last"],
                size={k: len(s.encode()) for k, s in formats.items()},
            )
        selected = [k for k in MODES if state["now"][k] is (not slot)]
        # Commit the allowance before any private guest cart is started.
        candidates = lt.worker("batch", grants=[g[k] for k in selected], first=first)
        todo = {
            k: c
            for k, c in zip(selected, candidates, strict=True)
            if c["state"] == "verify"
        }
        require(not (set(state["spent"]) & set(todo)))
        state["spent"].extend(todo)
        lt.rk.save(db, state)

        def quote(k, g=g, first=first, todo=todo):
            return lt.quote(ask, cfg, g[k], first, todo[k], "anonymous")

        receipts = list(pool.map(quote, todo))
        if not slot and action == "race":
            require(all(r["cart"]["status"] == "ready" for r in receipts))
            request(ask, "deplete")
        shown = {}
        last = None
        if todo:
            last = lt.read(ask, cfg)
            responses = lt.worker(
                "batchConfirm",
                grants=[g[k] for k in todo],
                first=first,
                receipts=receipts,
                last=last,
            )
            for k, m in zip(todo, responses, strict=True):
                if m["state"] == "matched":
                    require(m["until"] * 1000 >= t + WINDOW)
                    shown[PANEL[k]] = {"sku": m["sku"], "total": m["total"]}
        require(screen("show", entries=shown)["ok"])
        delay = lt.rk.ms() - t
        require(delay + 700 < WINDOW, (name, delay))
        ref = lt.rc.project(lt.a.b.guest(ask, items[0]["id"]), items[0]["sku"])
        require(lt.rk.ms() < t + WINDOW)
        result = screen("finish")
        require(result["late"] == 0 and len(result["writes"]) == len(shown))
        writes = {
            w["mode"]: {"sku": w["sku"], "total": w["total"]} for w in result["writes"]
        }
        require(writes == shown)
        row["slots"].append(
            {
                "first": first["status"],
                "last": last and last["status"],
                "carts": list(todo),
                "ready": sum(r["cart"]["status"] == "ready" for r in receipts),
                "reference": ref,
                "time": delay,
                "frames": result["frames"],
                "display": {
                    k: [writes[v]["sku"], writes[v]["total"], result["visible"][v]]
                    for k, v in PANEL.items()
                    if v in writes
                },
            }
        )
    if name == "heldSpent":
        require(request(ask, "release", index=0)["held"] == 0)
    return row


def measure():
    with (
        shop() as (ask, cfg, items),
        ThreadPoolExecutor(6) as pool,
        tempfile.TemporaryDirectory() as temp,
        lt.fold.observer(recheck_rank=True) as (browser, send, get),
    ):

        def screen(op, **data):
            send(dict(op=op, **data))
            return get()

        d = {
            "sources": sources(),
            "versions": ask("versions"),
            "chromium": browser,
            "control": head(ask, cfg, items, pool),
            "trials": [],
        }
        print(d["control"], flush=True)
        for name in CASES:
            print(name, flush=True)
            t = trial(ask, cfg, items, pool, screen, Path(temp) / "watch.sqlite", name)
            d["trials"].append(t)
            print(
                [
                    None
                    if s is None
                    else [s["time"], s["reference"], list(s["display"])]
                    for s in t["slots"]
                ],
                flush=True,
            )
        d.update(ask("lantern", op="orders"))
        return d


def expected(name):
    end, limit, _ = CASES[name]
    expiry = end if name != "hiddenEnd" else None
    cap = None if name == "private" else limit == 1 or name in ("heldSpent", "released")
    early = name != "laterOnly"
    short = expiry == 3 and early
    signal = short or (early and name != "noSignal" and cap is True)
    now = [
        early,
        False,
        early and (end == 3 or name == "shortView"),
        short,
        signal,
        signal,
    ]
    return expiry, cap, dict(zip(MODES, now, strict=True))


def check(d):
    require(
        d["sources"] == sources()
        and d["versions"]["woocommerce"] == "11.4.1"
        and d["chromium"]
        and d["orders"] == 0
    )
    require(
        d["control"]
        == {"matched": 8, "attempted": 8, "held": 1, "hidden": 404, "restored": True}
    )
    require([t["name"] for t in d["trials"]] == list(CASES))
    scores = {
        k: {
            "hit": 0,
            "early": 0,
            "avoidable": 0,
            "missed": 0,
            "carts": 0,
            "unresolved": 0,
        }
        for k in MODES
    }
    for t in d["trials"]:
        name = t["name"]
        expiry, cap, now = expected(name)
        require(t["expiry"] == expiry and t["last"] is cap and t["now"] == now)
        require(t["view"] == (3 if name == "shortView" or CASES[name][0] == 3 else 10))
        require(
            set(t["size"]) == {"json", "html"}
            and all(50 < n < 512 for n in t["size"].values())
        )
        require(len(t["slots"]) == 2)
        ok = []
        for slot, s in enumerate(t["slots"]):
            if name == "revoked" and slot == 1:
                require(s is None)
                ok.append(False)
                continue
            available = not slot or (
                CASES[name][0] != 3 and CASES[name][2] not in ("deplete", "race")
            )
            valid = available and name != "racing"
            carts = [k for k in MODES if available and now[k] is (not slot)]
            require(s["first"] == (200 if available else 404))
            require(s["last"] == ((200 if valid else 404) if carts else None))
            require(s["carts"] == carts and s["ready"] == len(carts))
            require(s["reference"] == ([10000, 0, 94200] if valid else None))
            require(
                type(s["time"]) is int
                and 0 < s["time"] < WINDOW - 700
                and s["frames"] > 0
            )
            require(set(s["display"]) == (set(carts) if valid else set()))
            for k in carts:
                scores[k]["carts"] += 1
            for k, (sku, total, visible) in s["display"].items():
                require(
                    [sku, total] == ["L-BULK006", 94200]
                    and 500 <= visible <= WINDOW - s["time"] + 100
                )
                require(slot or name != "laterOnly")
                scores[k]["hit"] += 1
                scores[k]["early"] += int(slot == 0)
            ok.append(valid and (slot == 1 or name != "laterOnly"))
        for k in MODES:
            hits = [s is not None and k in s["display"] for s in t["slots"]]
            require(sum(hits) <= 1 and (not any(hits) or any(ok)))
            scores[k]["avoidable"] += int(hits[0] and ok[1])
            scores[k]["unresolved"] += int(hits[0] and name == "revoked")
            scores[k]["missed"] += int(any(ok) and not any(hits))
    require(scores["html"] == scores["json"])
    return scores


def load():
    require(lt.fold.digest(OUT) == PIN)
    d = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(d)
    return d


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    print(check(measure() if args.measure else load()))
