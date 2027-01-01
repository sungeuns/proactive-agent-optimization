"""End-to-end, local synthetic price-drop email to timed private desktop display."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.inbox_lab import PIN as SERVER_PIN
from optional.inbox_lab import lab
from optional.native_trials import now, publish
from pao.core import Agent, require
from pao.demo import offer
from tools.basket_choice import verify_quote

from .basket import TimedSession
from .inbox_transport import checkpoint, watch
from .mail_store import PIN, store
from .pool_trial import clock
from .receipt_trial import wait
from .runtime import ROOT
from .skill_trial import compact

OUT = ROOT / "results/inbox-woo.json"
PARTIAL = ROOT / "artifacts/inbox-progress.json"
KEYS = ("poll", "often", "signal", "sync", "typed", "backup", "direct", "twice")
# Name, worker start offset, reconnect time, shipping regime.
CASES = (
    ("early", 200, 0, "yes"),
    ("middle", 1350, 0, "yes"),
    ("late", 2900, 0, "yes"),
    ("edge", 4400, 0, "yes"),
    ("missed", 200, 2400, "yes"),
    ("reopen", 1350, 3000, "yes"),
    ("returns", 3200, 1200, "yes"),
    ("terms", 200, 0, "switch"),
    ("terms_late", 3200, 0, "switch"),
    ("outside", 200, 0, "no"),
    ("stop", 1650, 0, "revoked"),
    ("held", None, 0, "yes"),
)


def enroll(home, keys=KEYS):
    watches = {}
    initial = offer(1, total=140000, sku="UTC")
    for k in keys:
        path = home / (k + ".db")
        a = Agent(path, clock)
        sid = a.propose(
            initial,
            "private",
            approved=True,
            ceiling=100000,
            kind="price",
            expires=clock() + 1800,
        )
        a.decide(sid, initial, 1, "setup", activate=True)
        watches[k] = path, sid
    return watches


def test_sale(case, rep, box, ask, pid, phones, folder):
    key, send, reopen, regime = case
    plain_idx = rep
    structured_idx = 1 - rep
    anchors = [checkpoint(box, i) for i in (0, 1)]
    require(
        ask("terms", before_coupon=regime == "yes")["before_coupon"]
        == (regime == "yes")
    )
    original = ask("rest", id=pid, coupon="save10")
    require(verify_quote(original, "UTC", 150000, 10000, "required") == ("use", 140000))
    watches = enroll(folder)
    start = clock() + 3
    base = start * 1000

    def stamp():
        return now() - base

    scheduled = ask(
        "discovery", op="schedule", first=start, end=start + 6, price=100000
    )
    require(scheduled == {"alarm": start, "end": start + 6})
    phones.start(start, KEYS, coverage_ms=6000)
    gate = 800 if rep == 0 else 3200

    def sender():
        wait(base, 15)
        begin = stamp()
        activation = ask("inbox", op="activate")
        ready = stamp()
        require(activation == {"started": [1, 1], "waiting": [2, 0]})
        if send is None:
            return [begin, ready, None]
        wait(base, send)
        packet = ask("inbox", op="dispatch", extra=structured_idx)
        require(packet["tasks"] == [2, 2])
        times = [{k: t - base for k, t in row.items()} for row in packet["mail"]]
        require(
            all(ready <= r["created"] <= r["start"] <= r["ack"] < 6000 for r in times)
        )
        return [begin, ready, times]

    def change():
        rev = None
        if regime == "revoked":
            wait(base, 1300)
            for path, sid in watches.values():
                Agent(path, clock).revoke(sid)
            rev = stamp()
        if regime not in ("revoked", "switch"):
            return None, rev
        wait(base, 3000)
        require(ask("terms", before_coupon=True)["before_coupon"])
        return stamp(), rev

    def quote():
        begin = stamp()
        q = ask("rest", id=pid, coupon="save10")
        end = stamp()
        _, val = verify_quote(
            q, "UTC", 100000 if q.get("total") != 140000 else 150000, 10000, "required"
        )
        return {"start": begin, "end": end, "total": val, "quote": q}

    def control():
        wait(base, 325)
        one = quote()
        wait(base, 3450)
        two = quote()
        return one, two

    def lane(k):
        checks = []
        path, sid = watches[k]

        def perform(why):
            a = Agent(path, clock)
            if a.watch(sid)["state"] != "active" or stamp() >= 5500:
                return False
            n = len(checks) + 2
            info = quote()
            total = info["total"]
            result = a.decide(
                sid, offer(n, total=total, sku="UTC", until=start + 6), n, str(n)
            )
            info.update(reason=why, decision=result, commit=stamp())
            checks.append(info)
            if result == "recorded" and stamp() <= 5500:
                require(phones.sent[k] is None and total == 90000)
                phones.sent[k] = stamp()
                phones.screens[KEYS.index(k)].send("woo_exact", timeout=300)
            return True

        if k in KEYS[:5]:
            record = futures[k].result()
            if record["read"] is not None:
                perform("mail")
        elif k == "backup":
            source = futures["sync"]
            wait_until = 3900 - stamp()
            try:
                packet = source.result(timeout=max(0, wait_until) / 1000)
            except TimeoutError:
                packet = None
            if packet is not None and packet["read"] is not None and stamp() < 3900:
                perform("mail")
            wait(base, 3900)
            perform("backup")
        else:
            if k == "twice":
                wait(base, 900)
                perform("early")
            wait(base, 3900)
            perform("direct")
        return checks

    with ThreadPoolExecutor(19) as pool:
        send_job = pool.submit(sender)
        control_job = pool.submit(control)
        term_job = pool.submit(change)
        futures = {}
        for k in (*KEYS[:5], "observer", "observer2"):
            typed = k in ("typed", "observer2")
            idx = structured_idx if typed else plain_idx
            observer = k.startswith("observer")
            futures[k] = pool.submit(
                watch,
                box,
                idx,
                anchors[idx],
                typed,
                base,
                0 if observer else reopen,
                "observer" if observer else k,
                gate,
            )
        work = {k: pool.submit(lane, k) for k in KEYS}
        delivery = send_job.result()
        changed, revoked = term_job.result()
        controls = control_job.result()
        readings = {k: v.result() for k, v in futures.items()}
        traces = {k: v.result() for k, v in work.items()}
    require(
        [r["total"] for r in controls]
        == [90000 if regime == "yes" else 105000, 105000 if regime == "no" else 90000]
    )
    wait(base, 6050)
    after = ask("rest", id=pid, coupon="save10")
    require(after == original)
    ask("discovery", op="cancel")
    closing = ask("mail", op="step", price=None, terms=None, fire=False, send=True)
    require(closing["price"] == 150000 and closing["calls"] == [])
    valid = regime in ("yes", "switch")
    screens = phones.finish(start=changed or 0, end=6000, eligible=valid)
    inbox = {
        k: [[s["version"], s["total"]] for s in Agent(path, clock).receipts()]
        for k, (path, _) in watches.items()
    }
    require(ask("orders") == {"count": 0})
    return {
        "case": key,
        "rep": rep,
        "phase": gate,
        "worker": delivery,
        "control": controls,
        "release": changed,
        "revoke": revoked,
        "readings": readings,
        "checks": traces,
        "unread_tasks": closing["tasks"],
        "screens": screens,
        "unknown": phones.errors,
        "inbox": inbox,
        "initial": original,
        "restored": after,
        "orders": 0,
    }


def measure(smoke):
    require(smoke or not OUT.exists())
    report = (
        json.loads(PARTIAL.read_bytes())
        if PARTIAL.exists() and not smoke
        else {"smtp": SERVER_PIN, "wpc": PIN, "rows": []}
    )
    plan = (
        [(rep, c) for rep in (0, 1) for c in CASES]
        if not smoke
        else [(0, CASES[0]), (1, CASES[4])]
    )
    require(
        [(r["rep"], r["case"]) for r in report["rows"]]
        == [(i, c[0]) for i, c in plan[: len(report["rows"])]]
    )
    with ExitStack() as stack, lab() as box:
        phones = TimedSession(stack)
        step = len(report["rows"]) % 8
        phones.screens = phones.screens[step:] + phones.screens[:step]
        last = None
        active = None
        for rep, case in plan[len(report["rows"]) :]:
            if active is None or last == "held":
                if active is not None:
                    active.close()
                active = stack.enter_context(ExitStack())
                ask, pid = active.enter_context(store(inbox=box))
                report["versions"] = ask("versions")
            else:
                for i in (0, 1):
                    require(ask("mail", op="enrol", index=i)["success"] is True)
            last = case[0]
            with TemporaryDirectory() as tmp:
                row = test_sale(case, rep, box, ask, pid, phones, Path(tmp))
            phones.screens.append(phones.screens.pop(0))
            report["rows"].append(row)
            if not smoke:
                publish(PARTIAL, compact(report))
            print(
                rep,
                last,
                row["worker"],
                [v["read"] for v in row["readings"].values()],
                [k for k in KEYS if row["screens"][k]["score"]["confirmed"]],
                flush=True,
            )
        if not smoke:
            with OUT.open("xb") as f:
                f.write(compact(report) + b"\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    actions = cli.add_mutually_exclusive_group(required=True)
    actions.add_argument("--measure", action="store_true")
    actions.add_argument("--smoke", action="store_true")
    measure(cli.parse_args().smoke)
