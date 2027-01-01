"""Replay 43 changing WooCommerce price lists against four independent devices."""

import io
import json
import subprocess
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch

from tools import lantern_latch_pulse as p
from tools import lantern_latch_pulse_continuous as live
from tools import lantern_latch_pulse_local as local
from tools import lantern_latch_pulse_time as timed

from . import lantern_latch_pulse_kit as kit
from . import lantern_latch_pulse_paths as paths
from . import lantern_latch_pulse_woo_lab as w
from . import lantern_latch_pulse_woo_run as old
from .lantern_latch_pulse_time_run import (
    CAPS,
    COUNT,
    PANELS,
    ROOT,
    SERIES,
    SKUS,
    base,
    command,
    lab,
    need,
    now,
    panel,
    prev,
    prior,
    recorded,
    shop,
    sprint,
    until,
)

ARMS = ("current", "recent", "peaks", "wide")
TICKS = 43
TOTALS = tuple(
    [102000 if i == 2 else 99000 if i % 2 else 98000, 102000 if i <= 41 else 98000]
    for i in range(1, TICKS + 1)
)
PHP = old.PHP


def sources():
    return old.sources() | {
        name: base.digest((ROOT / name).read_bytes())
        for name in (
            "tools/lantern_latch_pulse_audit.py",
            "tools/lantern_latch_pulse_continuous.py",
            "tools/lantern_latch_pulse_watch.py",
            "optional/lantern_latch_pulse_continuous_run.py",
            "research/lantern-latch-pulse-continuous-plan.ko.md",
        )
    }


def edit(site, totals):
    saved = shop.edit(site, totals, (30, 30))
    need(len(set(saved["until"].values())) == 1)
    return {"at": saved["at"], "until": saved["until"][SKUS[0]], "totals": totals}


def remember(recent, prices, n):
    for sku, total in prices.items():
        cut, pairs = recent[sku]
        if pairs and pairs[-1][0] == total:
            pairs.pop()
        pairs.append([total, n])
        if len(pairs) > live.LIMIT:
            cut = pairs.pop(0)[1]
        recent[sku] = [cut, pairs]


def current(device, prices, n, at):
    arm = "current_html"
    board = paths.decode(arm, paths.encode(arm, prices))
    return paths.apply(arm, device, board, SERIES, CAPS, n, at, 0 if n == 1 else 1)


def runs(device, recent, n, at):
    prices = {k: v[1][-1][0] for k, v in recent.items()}
    head = p.checkpoint(SERIES, n, at, prices)
    if n == 1:
        doc = {"v": 1, "series": SERIES, "head": head, "prices": prices}
        return p.enroll(device, SERIES, CAPS, doc, n) | {"unknown": []}
    with p.locked(device, "agent") as s:
        need(s["head"][0] == 1 and s["series"] == SERIES and not s["pending"])
        held = []
        for k, cap in s["caps"].items():
            if prices[k] > cap:
                continue
            cut, pairs = recent[k]
            latest = next((t for total, t in reversed(pairs) if total > cap), None)
            if latest is None and cut == 1 and s["prices"][k] > cap:
                latest = 1
            if latest is not None:
                s["pending"][k] = {
                    "origin": latest + 1,
                    "through": n,
                    "total": prices[k],
                }
            elif cut > 1:
                held.append(k)
        s.update(prices=prices, head=head)
        return p.reply(s, "updated") | {"unknown": sorted(held)}


def display(site, screen, device, source, arm, notice):
    rec = {"carts": {}, "notify": [], "samples": []}

    def emit(items, limit):
        key = panel(items)
        need(key in PANELS and now() < limit)
        ident = screen.send(key, timeout=570)
        rec["notify"].append({"key": key, "id": ident, "at": now()})
        return True

    def carts(keys):
        need(not rec["carts"])
        tasks = {k: pool.submit(recorded, shop.quote, site, k) for k in keys}
        rec["carts"] = {k: t.result() for k, t in tasks.items()}
        return {k: r[1] for k, r in rec["carts"].items()}

    def visit():
        def permission():
            return True

        if arm in ("peaks", "wide"):
            return live.visit(
                device, source, SERIES, allowed=permission, carts=carts, emit=emit
            )
        return timed.visit(
            device,
            notice,
            stamp=p.digest(notice),
            allowed=permission,
            carts=carts,
            emit=emit,
        )

    with ThreadPoolExecutor(4) as pool:
        started, done = Event(), Event()
        task = pool.submit(
            prior.monitor,
            {"one": (device, screen, 0)},
            {"one": rec["samples"]},
            started,
            done,
        )
        try:
            need(started.wait(2))
            rec["first"] = recorded(visit)
            time.sleep(0.110)
            rec["retry"] = recorded(visit)
            time.sleep(0.82)
        finally:
            done.set()
            task.result(timeout=3)
    need(screen.state() == "blank")
    return rec


def exercise(site, screen, data):
    folder = site.dir / "kit"
    folder.mkdir(mode=0o700)
    with zipfile.ZipFile(io.BytesIO(kit.build())) as z:
        z.extractall(folder)
    for name in [PHP] + [f"tools/{key}.py" for key in kit.LIB]:
        need((folder / name).read_bytes() == (ROOT / name).read_bytes())
    (folder / "caps.json").write_bytes(p.encode(CAPS))
    wide = CAPS | {SKUS[0]: 103000}
    (folder / "wide.json").write_bytes(p.encode(wide))
    source = folder / "source.db"
    standard = site.dir / "normal.db"
    strict = site.dir / "strict.db"
    devices = {name: folder / (name + ".db") for name in ARMS}
    recent = {k: [0, []] for k in SKUS}

    def cli(*args, raw=b""):
        task = subprocess.run(
            [sys.executable, "-I", "-B", ".", *args],
            cwd=folder,
            check=False,
            input=raw,
            capture_output=True,
            timeout=6,
        )
        if task.returncode or task.stderr:
            raise ValueError(task.stderr[:350])
        return json.loads(task.stdout)

    def sync(prices, n, at):
        readings = {
            "current": recorded(current, devices["current"], prices, n, at),
            "recent": recorded(runs, devices["recent"], recent, n, at),
        }
        for name, cap in [("peaks", "caps.json"), ("wide", "wide.json")]:
            args = [
                "watch",
                "start" if n == 1 else "resume",
                devices[name].name,
                source.name,
                SERIES,
            ]
            if n == 1:
                args.append(cap)
            readings[name] = recorded(cli, *args)
        return readings

    rows = data["rows"] = []
    for n, totals in enumerate(TOTALS, 1):
        if rows:
            until(rows[-1]["capture"][1]["observed"] + 1010)
        row = {"edit": recorded(edit, site, totals)}
        if n == 1:
            data["approved_until"] = w.grant(site, SKUS)["until"]
        row["export"] = recorded(lambda: w.export(site, folder / PHP).decode("ascii"))
        raw = row["export"][1].encode("ascii")
        row["capture"] = recorded(
            lambda raw=raw: cli("watch", "capture", source.name, SERIES, raw=raw)
        )
        row["normal"] = recorded(local.capture, standard, SERIES, raw)
        at, prices, terms, _ = local._read(raw)
        need(row["capture"][1] == row["normal"][1] and row["normal"][1]["through"] == n)
        remember(recent, prices, n)
        if n == 1:
            local.enroll(strict, standard, SERIES, CAPS)
            data["enroll"] = sync(prices, n, at)
        rows.append(row)
        if n < 4 or n % 10 == 0 or n >= 42:
            print(n, row["capture"][1], flush=True)
    with p.locked(standard, local.ROLE) as s:
        retained = len(p.public(s, TICKS - p.WINDOW)["steps"])
    try:
        local.follow(strict, standard, SERIES)
    except ValueError:
        data["window"] = {
            "after": 1,
            "through": TICKS,
            "retained": retained,
            "refused": True,
        }
    else:
        raise ValueError("Expected strict history overflow")
    with p.locked(source, live.ROLE) as s:
        data["evidence"] = {"recent": recent, "peaks": s["history"]}
        need(s["terms"] == terms and s["prices"] == prices)
        notice = {
            "v": 1,
            "series": SERIES,
            "head": s["head"],
            "ends": {k: v[2] for k, v in terms.items()},
        }
    data["follow"] = sync(prices, TICKS, at)
    data["screens"] = {}
    for name in ARMS:
        entry = display(site, screen, devices[name], source, name, notice)
        data["screens"][name] = entry
        print(name, entry["first"][1], flush=True)


def measure():
    sig = sources()
    with (
        patch.dict(base.display.PANEL, PANELS),
        patch.object(prev, "PANELS", PANELS),
        base.display.desktop() as screen,
    ):
        prev.calibrate(screen)
        with lab.isolated() as site:
            data = {
                "sources": sig,
                "template": screen.templates,
                "before": command(site, COUNT),
            }
            exercise(site, screen, data)
            data["after"] = command(site, COUNT)
            need(sig == sources() and data["before"] == data["after"])
    return data


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"])
    sprint.save(measure())
