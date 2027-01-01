"""OfferWatch: same HTML, private budget and process restarts across offline gaps."""

import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tools import lantern_peak as agent

from . import lantern_peak_shop as store
from .lantern_bell_run import base, need, now, recorded, wait
from .lantern_forecast_trial import canonical

MODES = (*agent.MODES, "every")
ROOT = base.ROOT
SECONDS = 5
VISITS = (
    (105000,),
    (100000,),
    (100000,),
    (101000, 100000),
    (99000, 98000, 100000),
    (104000, 99000, 100000),
    (100001, 100000, 99000, 98000),
    (98000,),
    (105000, 105000, 100000, 99000, 98000, 97000),
    (99000, 97000, 100000),
    (100001,),
    (99000, 100001),
    (101000, 100000),
    (104000, 99000, 98000, 98000, 97000),
    (100000, 100000, 99000),
    (101000, 100000),
    (100001, 99000, 102000, 100000),
    (100001, 100000, 99000, 98000, 99000),
    (99000, 98000, 97000),
    (104000, 100000, 100000, 98000, 97000, 100000),
    (102000,),
    (100000, 99000, 103000),
    (100000,),
    (100000, 99000, 98000, 97000, 96000),
    (107000, 97000, 104000, 100000, 98000, 101000, 100000, 99000, 98000),
    (100001, 99000, 100000, 99000),
    (103000,),
)
PANELS = {
    f"LOC01-{v}exact": ("OfferWatch  /  LOC01", f"배송비 포함  {v:,}원")
    for v in (96000, 97000, 98000, 99000, 100000, 100001)
}
PANELS["wrong"] = ("OfferWatch  /  LOC02", "배송비 포함  100,000원")
ROUTE = "/?product=example-loc01&ow_card=1"
WATCH = ["demo", "ShopTrial", 10, "LOC01"]


def sources():
    return base.sources() | {
        p: base.digest((ROOT / p).read_bytes())
        for p in (
            "research/lantern-peak-plan.ko.md",
            "optional/lantern_peak.php",
            "optional/lantern_peak_run.py",
            "optional/lantern_peak_shop.py",
            "optional/lantern_rollcall_run.py",
            "optional/lantern_rollcall.php",
            "optional/lantern_tag.php",
            "optional/lantern_tag_shop.py",
            "optional/lantern_tag_rates.php",
            "optional/lantern_tag_rates.py",
            "optional/lantern_forecast_trial.py",
            "tools/lantern_peak.py",
            "tools/lantern_peak_local.py",
            "tools/lantern_peak_plugin.py",
            "tools/lantern_bell.py",
            "tools/lantern_bell_plugin.py",
            "tools/bookmark_kit.py",
            "tools/lantern_tag_plugin.py",
            "tools/lantern_tag_local.py",
            *("woocommerce/" + n for n in store.plugin.FILES),
        )
    }


def amounts(i, total):
    fee = total - 95000 if i <= 12 else 3000
    return total - fee, fee


def invoke(path, mode, op, *args):
    file = ROOT / "tools/lantern_peak_local.py"
    if mode == "every" and op == "read":
        # Same module, control policy enabled only by the laboratory.
        cmd = [
            sys.executable,
            "-I",
            "-B",
            "-c",
            "import sys,json,pathlib;sys.path.insert(0,sys.argv[1]);import lantern_peak as a;print(json.dumps(a.observe(pathlib.Path(sys.argv[2]),'demo',int(sys.argv[3]),a.read(pathlib.Path(sys.argv[4])),every=True)))",
            file.parent,
            path,
            *args,
        ]
    else:
        cmd = [sys.executable, "-I", "-B", file, path, "demo", op, *args]
    output = subprocess.check_output([str(v) for v in cmd], timeout=4)
    return json.loads(output)


def calibrate(screen):
    blank = screen.stable()
    screen.templates = {blank: "blank"}
    for key in [*PANELS, *reversed(PANELS)]:
        ident = screen.send(key)
        snap = screen.stable(blank)
        if key in screen.templates.values():
            need(screen.templates.get(snap) == key)
        else:
            need(snap not in screen.templates)
            screen.templates[snap] = key
        screen.close(ident)
        need(screen.stable(snap) == blank)
    screen.check()


def simulate(ask, screens, pool, folder, smoke):
    data = {"plugin": ask("tag", op="activate"), "reads": [], "denied": []}
    cutoff = data["cutoff"] = now() // 1000 + 3600
    rev = 0
    for mode in MODES:
        need(
            invoke(
                folder / mode,
                mode,
                "join",
                *WATCH[1:],
                100000,
                "plain" if mode == "every" else mode,
            )
            == {"watching": True}
        )

    def cart():
        return recorded(ask, "tag_rates", mode="standard", id=10)

    def apply(i, total):
        nonlocal rev
        unit, fee = amounts(i, total)
        move = recorded(ask, "peak", op="apply", unit=unit, fee=fee)
        publish = recorded(
            ask, "peak", op="publish", prev=rev, mode="peaks", until=cutoff
        )
        rev += 1
        need(publish[1] == {"revision": rev})
        proof = cart()
        receipt = agent.core.cart.receipt(proof[1]["after"])
        need([receipt["unit"], receipt["shipping"]] == [unit, fee])
        return {"change": move, "publish": publish, "truth": proof}

    def show(screen, answer, until, item):
        key = answer["sku"] + "-" + str(answer["matched_krw"]) + "exact"
        need(key in PANELS)
        item["screen"] = store.shared.show(screen, key[:-5], until)

    for i, visit in enumerate(VISITS):
        steps = [apply(i, v) for v in visit[:-1]]
        at = now()
        steps.append(apply(i, visit[-1]))
        close = at + SECONDS * 1000
        row = {"steps": steps, "epoch": at, "pages": {}, "attempts": {}}
        data["reads"].append(row)
        jobs = []
        order = MODES[i % 5 :] + MODES[: i % 5]
        for mode in order:
            kind = "plain" if mode == "every" else mode
            if kind not in row["pages"]:
                entry = recorded(ask, "peak", op="read", mode=kind, until=cutoff)
                need(entry[1]["path"] == ROUTE)
                raw = entry[1]["html"].encode()
                agent.parse(raw, WATCH, kind)
                (folder / (kind + ".html")).write_bytes(raw)
                row["pages"][kind] = entry
            item = row["attempts"][mode] = {}
            read = item["read"] = recorded(
                invoke, folder / mode, mode, "read", i + 1, folder / (kind + ".html")
            )
            if read[1]["check"]:
                got = item["cart"] = cart()
                sample = folder / (mode + ".json")
                sample.write_bytes(
                    canonical({"shop": "demo", "seq": i + 1, "cart": got[1]["after"]})
                )
                decision = item["claim"] = recorded(
                    invoke, folder / mode, mode, "confirm", i + 1, sample
                )
                need(decision[2] + 950 < close)
                jobs.append(pool.submit(show, screens[mode], decision[1], close, item))
        row["finish"] = now()
        need(row["finish"] < close)
        wait(close)
        for job in jobs:
            job.result(timeout=5)
        print(
            i,
            rev,
            visit[-1],
            row["finish"] - at,
            [k for k, t in row["attempts"].items() if "screen" in t],
            flush=True,
        )
        if smoke and i == 3:
            break
    for test in ["series", "sku", "ended", "off", "old"]:
        if test == "old":
            result = ask("peak", op="publish", prev=rev - 1, mode="peaks", until=cutoff)
            need(result["revision"] == 0)
            data["denied"].append([test, 0])
        else:
            page = ask(
                "peak",
                op="read",
                mode="plain" if test == "off" else "peaks",
                until=cutoff,
                test=test,
            )
            need("ow-history" not in page["html"])
            data["denied"].append([test, page["html"].count("ow-history")])
    for mode in MODES:
        need(invoke(folder / mode, mode, "withdraw") == {"watching": False})
    return data


def run(smoke):
    sig = sources()
    with (
        patch.dict(base.display.PANEL, PANELS),
        store.install() as ask,
        tempfile.TemporaryDirectory() as folder,
        ExitStack() as stack,
    ):
        pool = stack.enter_context(ThreadPoolExecutor(6))
        screens = {k: stack.enter_context(base.display.desktop()) for k in MODES}
        list(pool.map(calibrate, screens.values()))
        data = {
            "store": ask("versions"),
            "servers": [
                str(s.notify.GetServerInformation()[2]) for s in screens.values()
            ],
            "templates": {k: s.templates for k, s in screens.items()},
            "sources": sig,
            "package": base.digest(store.plugin.package()),
        }
        data["case"] = simulate(ask, screens, pool, Path(folder), smoke)
        data["orders"] = ask("orders")
        need(sig == sources())
        return data


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--smoke"]))
    data = run(bool(sys.argv[1:]))
    with tempfile.NamedTemporaryFile(
        prefix="ow-peak-", suffix=".json", delete=False
    ) as f:
        f.write(canonical(data))
        print(f.name)
