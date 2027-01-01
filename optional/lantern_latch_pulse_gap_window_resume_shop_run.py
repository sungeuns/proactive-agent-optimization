"""One disposable cart catalog and four isolated Dunst displays. Explicit opt-in only."""

import os
import subprocess
import sys
import time
from pathlib import Path
from threading import Event
from unittest.mock import patch

from tools import lantern_latch_pulse_gap_window_resume as w
from tools import lantern_latch_pulse_gap_window_topics_cli as topics

from . import lantern_latch_pulse_gap_window_shop_run as lab
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

base, old, rec = lab.base, lab.old, lab.rec
p, paths, SKUS, SERIES = base.p, base.paths, base.SKUS, base.SERIES
STEM = "lantern-latch-pulse-gap-window-resume-shop"
PLAN = f"research/{STEM}-plan.ko.md"
FILE = ROOT / "results/measured" / f"{STEM}.json"
PLAN_SHA = "71b3d3d5ecc19f031afa967f78e617a55f3fa672f4cc7cb15c93a5a61e20f48f"
WIDTH = 5
ITEMS = topics.catalog(
    (topics.CAT + "".join(f"\n{k},98000,102000" for k in SKUS) + "\n").encode()
)
LIMITS = {
    "current_100": 100000,
    "resume_100": 100000,
    "current_102": 102000,
    "resume_102": 102000,
}
ARMS = tuple(LIMITS)
CASES = (
    ("direct", (base.H, base.A)),
    ("return", (base.A, base.H, base.A)),
    ("below", (base.A, (98000, 102000), base.A)),
    ("peer", (base.A, base.AB)),
    ("withdraw", (base.A, base.H, base.A)),
    ("expired", (base.H, base.A)),
)
RENEW = ("direct", "return", "expired")


def sources():
    need(digest((ROOT / PLAN).read_bytes()) == PLAN_SHA)
    return lab.sources() | {
        PLAN: PLAN_SHA,
        **{
            name: digest((ROOT / name).read_bytes())
            for name in (
                "tools/lantern_latch_pulse_gap_window_resume.py",
                "tools/lantern_latch_pulse_gap_window_topics.py",
                "tools/lantern_latch_pulse_gap_window_topics_cli.py",
                "optional/lantern_latch_pulse_gap_window_resume_shop_run.py",
            )
        },
    }


def history(tables):
    """Applied millisecond ledger. Every amount was also observed at checkout."""
    rows = [topics.CHANGES]
    epoch = tables[0][0]
    for sku in SKUS:
        rev, prior = 0, None
        for at, board in tables:
            if board[sku] != prior:
                prior = board[sku]
                rev += 1
                rows.append(f"{sku},{rev},{at - epoch},{prior},1")
    return ("\n".join(rows) + "\n").encode()


def publish(tables, at, firm, sale):
    raw = w.snapshot(
        SERIES, tables[0][0], ITEMS, history(tables), WIDTH, 0, at, firm, sale
    )
    return {
        "at": at,
        "firm": firm,
        "sale": sale,
        "current": paths.encode("current_html", tables[-1][1]).decode(),
        "resume": raw.decode("ascii"),
        # The lab host takes this pin from the trusted publisher before dispatch.
        "pin": p.digest(p.parse(raw)),
    }


def current(path, arm, seq, at, html):
    board = paths.decode("current_html", html.encode())
    return paths.apply(
        "current_html", path, board, SERIES, {SKUS[0]: LIMITS[arm]}, seq, at, seq - 1
    )


def register(path, arm, epoch, opening):
    if arm.startswith("current"):
        return current(path, arm, 1, epoch, opening)
    watch = f"{topics.WATCH}\n{SKUS[0]},{LIMITS[arm]},\n".encode()
    return w.enroll(path, SERIES, epoch, ITEMS, watch, WIDTH)


def review(path, arm, seq, packet):
    if arm.startswith("current"):
        return current(path, arm, seq, packet["at"], packet["current"])
    return w.receive(path, packet["resume"].encode(), packet["pin"])


def client():
    """Short-lived local client. This worker has no desktop access or emitter."""
    data = p.parse(sys.stdin.buffer.read())
    need(os.getpid() != data["host"] and os.getppid() == data["host"])
    results = {}
    for arm in ARMS:
        path = Path(data["db"][arm])
        if data["action"] == "enroll":
            results[arm] = rec(register, path, arm, data["epoch"], data["opening"])
        else:
            need(data["action"] == "receive")
            results[arm] = {
                stage: rec(review, path, arm, data["seq"], data["packet"])
                for stage in ("first", "repeat")
            }
    sys.stdout.buffer.write(p.encode(results))


CHILD = """
import sys
sys.path.insert(0, sys.argv[1])
from optional.lantern_latch_pulse_gap_window_resume_shop_run import client
client()
"""


def process(devices, action, **data):
    """Do not send any paths or process IDs into the recorded evidence."""
    job = data | {
        "host": os.getpid(),
        "action": action,
        "db": {arm: str(v[0]) for arm, v in devices.items()},
    }
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", CHILD, str(ROOT)],
        input=p.encode(job),
        stdout=subprocess.PIPE,
        timeout=3,
        check=True,
        env={"PATH": os.defpath},
    )
    return {"exit": result.returncode, "devices": p.parse(result.stdout)}


def submit(arm, db, screen, logs, seq, packet, carts):
    def emit(items, cutoff):
        ((sku, total, origin),) = items
        key = old.panel(((sku, total),))
        start = old.now()
        need(key in old.PANELS and start < cutoff)
        ident = screen.send(key, timeout=3500)
        logs.append(
            {
                "start": start,
                "at": old.now(),
                "id": ident,
                "key": key,
                "origin": origin,
                "cutoff": cutoff,
            }
        )
        return True

    if arm.startswith("resume"):
        return w.deliver(db, carts[SKUS[0]][1], emit, allowed=lambda: True)
    request = {
        "series": SERIES,
        "through": seq,
        "deadline": min(packet["firm"], packet["sale"]),
        "carts": {k: v[1] for k, v in carts.items()},
    }

    def current_emit(items, cutoff):
        return emit(tuple((sku, price, seq) for sku, price in items), cutoff)

    with patch.object(old.gate, "MARGIN", 3630):
        return old.gate.deliver(db, request, current_emit, allowed=lambda: True)


def reconnect(site, workers, devices, name, tables, seq, sale):
    result = {}
    if seq > 2:
        result["confirmed"] = base.quotes(site, workers)
        need(
            {k: v[1]["total"] for k, v in result["confirmed"].items()} == tables[-1][1]
        )
    at = old.now()
    packet = result["packet"] = publish(tables, at, min(at + 5000, sale), sale)
    result["review"] = rec(process, devices, "receive", seq=seq, packet=packet)
    # The reviewing process has exited. Reopen its commits on the display host.
    result["reopened"] = {
        arm: rec(w.status, db)
        for arm, (db, _, _) in devices.items()
        if arm.startswith("resume")
    }
    if name == "withdraw":
        result["withdraw"] = {
            arm: rec(w.withdraw if arm.startswith("resume") else p.withdraw, db)
            for arm, (db, _, _) in devices.items()
        }
    if name == "expired" and seq == 2:
        old.until(packet["firm"] + 10)
    carts = result["carts"] = base.quotes(site, workers)
    attempts = result["attempts"] = {arm: {"notify": []} for arm in ARMS}
    for stage in ("first", "retry"):
        for arm, (db, screen, _) in devices.items():
            panel = attempts[arm]
            panel[stage] = rec(
                submit, arm, db, screen, panel["notify"], seq, packet, carts
            )
        if stage == "first":
            time.sleep(0.110)
    return result


def trial(site, workers, screens, index, name, prices):
    row = {"case": name, "steps": [], "rounds": [], "screens": {}}
    devices = {}
    for j, arm in enumerate(ARMS):
        screen = (index + j) % len(ARMS)
        devices[arm] = site.dir / f"resume-{index}-{arm}.db", screens[screen], screen
        row["screens"][arm] = {"screen": screen, "samples": []}
    extended = site.dir / "extended.php"
    if index == 0:
        extended.write_bytes(lab.lab.php())
    started, done = Event(), Event()
    task = workers.submit(
        old.prior.monitor,
        devices,
        {k: d["samples"] for k, d in row["screens"].items()},
        started,
        done,
    )
    try:
        need(started.wait(2))
        tables = []
        for i, pair in enumerate(prices):
            final = i == len(prices) - 1
            if final:
                old.until((old.now() // 1000 + 1) * 1000 + 10)
            with patch.object(base, "PHP", extended if final else base.PHP):
                edit = rec(base.call, site, "edit", "new", *pair, *base.NORMAL)
            carts = base.quotes(site, workers)
            row["steps"].append({"edit": edit, "carts": carts})
            board = lab.source.live.checked(edit[1], carts)[1]
            tables.append((edit[1]["at"], board))
            if not i:
                row["enroll"] = rec(
                    process,
                    devices,
                    "enroll",
                    epoch=edit[1]["at"],
                    opening=paths.encode("current_html", board).decode(),
                )
            need(old.now() < edit[1]["until"])
        sale = row["steps"][-1]["edit"][1]["until"]
        for seq in (2, 3) if name in RENEW else (2,):
            row["rounds"].append(
                reconnect(site, workers, devices, name, tables, seq, sale)
            )
        old.until(row["rounds"][-1]["packet"]["firm"] + 10)
        row["rise"] = rec(base.call, site, "edit", "new", *base.H, *base.NORMAL)
        row["rise_carts"] = base.quotes(site, workers)
    finally:
        done.set()
        task.result(timeout=3)
    print(
        name,
        [sum(len(a["notify"]) for a in r["attempts"].values()) for r in row["rounds"]],
        flush=True,
    )
    return row


def measure():
    with patch.multiple(base, ARMS=ARMS, CASES=CASES, sources=sources, run_case=trial):
        return base.measure()


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    result = measure()
    raw = canonical(result)
    with FILE.open("xb") as out:
        out.write(raw)
    print(len(raw), digest(raw))
