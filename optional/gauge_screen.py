"""Compare six one-shot receiver paths against actual scoped Store API quotes."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require, unique

from . import fold
from . import gauge_store as lab
from .fold import clock, digest

PLAN = lab.PLAN.with_name("gauge-screen-plan.ko.md")
OUT = lab.OUT.with_name("gauge-screen.json")
PIN = "e304a993ddb200b6b88ec7b30559833af1324d44b658bed8e91c5fa41d12d9ff"
ARMS = ["slots", "every", "sample", "memory", "table", "json"]
DURATION = 2400
CODE = "63122"


@contextmanager
def store(swap):
    fx = lab.fixture
    lib = fx.sparse.zone_store.fold_store.tray.bounds_store.lab
    _, mark, body = fx._hook().partition("],true))")
    src = "require " + json.dumps(str(Path(fx.__file__).with_suffix(".php"))) + ";"
    data = lab.SCRIPTS[1].read_text()
    shared = data[
        data.index("function gauge_check(") : data.index("function gauge_calc(")
    ]
    require(mark and body.count(src) == 1 and "function gauge_api(" in shared)
    dest = "require " + json.dumps(str(Path(__file__).with_suffix(".php"))) + ";"
    hook = (
        "if (in_array($role,['gauge_view','gauge_buy'"
        + mark
        + body.replace(src, shared + dest)
    )
    with patch.object(lib, "HOOK", hook + lib.HOOK), lab.store(swap) as ask:
        yield ask


def session(swap, preview=False):
    scenes = lab.SCENES[1:][:: (-1 if swap else 1)]
    if preview:
        scenes = ["blend"]
    with (
        store(swap) as ask,
        fold.observer(gauge=True) as (browser, send, get),
        ThreadPoolExecutor(6) as pool,
    ):
        html = ask("gauge_view", scene="same", swap=swap, items=[])
        require(list(html) == list(lab.SKUS))
        if preview:
            print(html["X00"], flush=True)
        send({"html": html, "duration": DURATION})
        require(get() == {"registered": 48})
        result = {
            "swap": swap,
            "browser": browser,
            "versions": ask("versions"),
            "html": html,
            "cases": [],
        }
        for turn, scene in enumerate(scenes):
            require(ask("gauge_view", scene=scene, swap=swap, items=[]) == html)
            docs = {}
            for kind in ["total", "api"]:
                x = lab.run(ask, swap, scene, kind)
                lab.check_run(x, scene, kind, swap)
                docs[kind] = x["rows"][CODE]
            samples = ask("gauge_buy", scene=scene, swap=swap, items=list(lab.SKUS[:2]))
            require(all(samples[k] == docs["api"][k] for k in samples))
            # A third guest Store API process is the withheld answer, never shown to a controller.
            truth = ask("gauge_buy", scene=scene, swap=swap, items=list(lab.SKUS))
            require(truth == docs["api"])
            caps = {
                k: [((rows[s][2] + 499) // 500) * 500 for s in lab.SKUS]
                for k, rows in docs.items()
            }
            low = any(
                row[2] < 301 + int(html_id[1:]) + 9700
                for html_id, row in samples.items()
            )
            send({"issue": turn + 1, "html": html, "caps": caps, "sample": low})
            req = get()
            require(list(req["want"]) == ARMS)
            tasks = {}
            checked = {}

            def buyer(keys, scene=scene):
                t = clock()
                rows = ask("gauge_buy", scene=scene, swap=swap, items=keys)
                return [t, clock(), rows]

            order = (ARMS[turn % 6 :] + ARMS[: turn % 6])[:: (-1 if swap else 1)]
            for k in order:
                keys = req["want"][k]
                require(keys == sorted(set(keys)) and set(keys) <= set(lab.SKUS))
                if keys:
                    tasks[pool.submit(buyer, keys)] = k
            for job in as_completed(tasks):
                key = tasks[job]
                _start, _end, body = checked[key] = job.result()
                require(
                    list(body) == req["want"][key]
                    and all(v == truth[s] for s, v in body.items())
                )
                send({"key": key, "body": body})
            send({"done": True})
            reply = get()
            record = {
                "scene": scene,
                "caps": caps,
                "samples": samples,
                "truth": truth,
                "requests": req,
                "checked": checked,
                "response": reply,
            }
            result["cases"].append(record)
            print(
                swap,
                scene,
                len(reply["screen"]["runs"]),
                [len(req["want"][k]) for k in ARMS],
                reply["screen"]["late"],
                flush=True,
            )
        result["orders"] = ask("orders")["count"]
        require(result["orders"] == 0)
        return result


def sources():
    return {
        p.name: digest(p)
        for p in [
            PLAN,
            lab.OUT,
            lab.SCRIPTS[1],
            Path(__file__).with_suffix(".php"),
            Path(__file__).with_suffix(".cjs"),
            PLAN.parents[1] / "optional/fold.cjs",
        ]
    }


def check(data):
    require(data["sources"] == sources())
    require([s["swap"] for s in data["shops"]] == [False, True])
    for shop, base in zip(data["shops"], lab.load()["shops"], strict=True):
        require(not shop["orders"] and shop["versions"] == base["versions"])
        require(
            list(shop["html"]) == list(lab.SKUS)
            and all("<ins " in v for v in shop["html"].values())
        )
        require(
            [c["scene"] for c in shop["cases"]]
            == [s for s in base["cases"] if s != "same"]
        )
        seen = set()
        queried = set()
        for c in shop["cases"]:
            src = base["cases"][c["scene"]]
            known = c["truth"]
            require(known == src["api"]["rows"][CODE])
            require(c["samples"] == {k: known[k] for k in lab.SKUS[:2]})
            require(
                c["caps"]
                == {
                    how: [
                        ((v[2] + 499) // 500) * 500
                        for v in src[how]["rows"][CODE].values()
                    ]
                    for how in ("total", "api")
                }
            )
            req = c["requests"]
            require(list(req["want"]) == ARMS)
            require(set(c["checked"]) == {a for a, keys in req["want"].items() if keys})
            require(req["request"] >= req["start"])
            for a, (start, end, rows) in c["checked"].items():
                require(req["request"] <= start <= end and list(rows) == req["want"][a])
                for sku, v in rows.items():
                    require(
                        known[sku] == v and (a == "every" or (a, sku) not in queried)
                    )
                    queried.add((a, sku))
            screen = c["response"]["screen"]
            require(screen["late"] == screen["remaining"] == 0)
            for slot, value, t, e, n in screen["runs"]:
                arm, sku = slot.split(".")
                require(
                    slot not in seen
                    and sku in req["want"][arm]
                    and known[sku][2] <= 10000
                )
                require(
                    value == f"{known[sku][2]:,}원" and 0 <= t <= e < DURATION and n > 0
                )
                seen.add(slot)


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        data = {"sources": sources(), "shops": [session(s) for s in (False, True)]}
        check(data)
        if not OUT.exists():
            with OUT.open("x") as f:
                json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        else:
            print("Original retained")
        print(digest(OUT))
    else:
        print(sum(len(s["cases"]) for s in load()["shops"]), "private alert rounds")


if __name__ == "__main__":
    main()
