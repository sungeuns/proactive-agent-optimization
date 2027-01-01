"""Opt-in isolated store. Recheck after a private review and active consent only."""

import sys
from pathlib import Path
from threading import Event
from unittest.mock import patch

from . import catch_ring_shop_run as ring
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

lab, trial = ring.lab, ring.trial
base, shop, old, rec = trial.base, trial.shop, trial.old, trial.rec
SKU, PEER = base.SKUS
FILE = ROOT / "results/measured/catch-finish-shop.json"
PLAN = ROOT / "research/catch-finish-shop-plan.ko.md"
PLAN_SHA = "fcc3a7b019dd8369a3e37e741210a7305482c25b6a55730893a8c61e7c3734e0"
ARMS = ("all", "early", "only")
PRICES = ((120000, 99000), (110000, 98000), (101000, 100000))
CONDITIONS = (
    *(
        (f"{group}_{i}", pair, pause)
        for group, pause in (
            ("natural_a", 0),
            ("medium", 350),
            ("slow", 900),
            ("natural_b", 0),
        )
        for i, pair in enumerate(PRICES)
    ),
    *(
        (fault, PRICES[0], 0)
        for fault in ("shipping", "withdrawn", "revoked", "late", "expired")
    ),
    ("equal", (100000, 99000), 0),
)
CASES = tuple(
    (name, arm, pair, pause)
    for i, (name, pair, pause) in enumerate(CONDITIONS)
    for arm in ARMS[i % 3 :] + ARMS[: i % 3]
)


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    return {
        "plan": PLAN_SHA,
        "runner": digest(Path(__file__).read_bytes()),
        "fixture": digest(canonical(ring.sources())),
        "main": digest(shop.php()),
        "fee": digest(shop.php(True)),
    }


def observe(row, folder, site, workers, tables, value):
    change = rec(base.call, site, "edit", "new", value, 99000, *base.NORMAL)
    carts = base.quotes(site, workers)
    edit = change[1]
    at = edit["at"] // 1000
    board = shop.lab.prior.lab.source.live.checked(edit, carts)[1]
    tables.append((at, board))
    if len(tables) == 1:
        row["user"] = {
            "sku": SKU,
            "series": trial.SERIES,
            "cap": trial.CAP,
            "stop": at + 120,
        }
    public = rec(ring.publish, folder, "fresh", tables)
    body = "".join(step["public"][1] + "\n" for step in row["steps"]) + public[1] + "\n"
    user = row["user"] if not row["steps"] else None
    crash = rec(lab.start, folder, at, [["watch", user]])
    reader = rec(ring.recover, folder, "watch", at, body)
    row["steps"].append(
        {
            "edit": change,
            "carts": carts,
            "public": public,
            "crash": crash,
            "reader": reader,
        }
    )
    need(old.now() < edit["until"])
    return edit, reader[1]["ticket"]


def recheck(site, key, pause):
    receipt = rec(base.call, site, "quote", key)
    if pause:
        old.until(receipt[2] + pause)
    return receipt, old.now()


def finish(site, workers, screen, arm, name, pause, edit, ticket):
    if name == "late":
        old.until(edit["at"] + 1500)
    final = {}
    if name == "shipping":
        final["change"] = rec(base.call, site, "edit", "new", *shop.LOW, *base.NORMAL)
    consent = name != "withdrawn"
    firm = min(edit["at"] + 5000, edit["until"])
    at = old.now()
    allowed = consent and ticket is not None and at < firm
    final.update(
        authorized_at=at, authorized=allowed, initial_consent=consent, firm=firm
    )
    jobs = {}
    if allowed:
        need(ticket["status"] == "review" and ticket["observed"] == edit["at"] // 1000)
        jobs[SKU] = workers.submit(recheck, site, SKU, 0)
        if arm != "only":
            jobs[PEER] = workers.submit(recheck, site, PEER, pause)
    quote = jobs[SKU].result()[0][1] if jobs else None
    if arm == "all" and PEER in jobs:
        jobs[PEER].result()
    if name == "expired":
        old.until(edit["until"] + 10)
    final["consent"] = consent and name != "revoked"
    now = old.now()
    status = shop.gate.check(
        ticket,
        quote,
        sku=SKU,
        cap=trial.CAP,
        observed=edit["at"] // 1000,
        sale=edit["until"],
        firm=firm,
        now=now,
        consent=final["consent"],
    )
    decision = final["decision"] = {"at": now, "status": status}
    if status == "ready":
        key = old.panel(((SKU, ticket["total"]),))
        need(key in old.PANELS)
        decision.update(key=key, send=rec(screen.send, key, timeout=3500))
    # The early arm joins its other real request only after the terminal decision.
    final["carts"] = {k: job.result()[0] for k, job in jobs.items()}
    final["received"] = {k: job.result()[1] for k, job in jobs.items()}
    old.until(max(firm + 10, old.now() + 850))
    return final


def run_case(root, site, workers, screens, index, name, arm, pair, pause):
    folder = root / str(index)
    folder.mkdir(mode=0o700)
    main, fee = site.dir / "trial.php", site.dir / "fees.php"
    if not index:
        main.write_bytes(shop.php())
        fee.write_bytes(shop.php(True))
    k = (index // 3 + ARMS.index(arm)) % 3
    screen = screens[k]
    row = {"case": name, "arm": arm, "screen": k, "samples": [], "steps": []}
    started, done = Event(), Event()
    task = workers.submit(
        old.prior.monitor,
        {arm: (None, screen, k)},
        {arm: row["samples"]},
        started,
        done,
    )
    try:
        need(started.wait(2))
        tables = []
        with patch.object(base, "PHP", main):
            original, initial = observe(row, folder, site, workers, tables, pair[0])
            need(initial is None)
            old.until(original["at"] + 2100)
            edit, ticket = observe(row, folder, site, workers, tables, pair[1])
            with patch.object(base, "PHP", fee if name == "shipping" else main):
                row["final"] = finish(
                    site, workers, screen, arm, name, pause, edit, ticket
                )
            row["rise"] = rec(base.call, site, "edit", "new", *shop.HIGH, *base.NORMAL)
            row["rise_carts"] = base.quotes(site, workers)
    finally:
        done.set()
        task.result(timeout=3)
    decision = row["final"]["decision"]
    print(name, arm, decision["status"], decision["at"] - edit["at"], flush=True)
    return row


def measure():
    with (
        patch.object(trial, "run_case", run_case),
        patch.multiple(
            lab, ARMS=ARMS, CASES=CASES, sources=sources, WORKER=ring.WORKER
        ),
    ):
        return lab.measure()


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    initial = sources()
    doc = measure()
    need(doc["sources"] == initial == sources())
    raw = canonical(doc)
    with FILE.open("xb") as stream:
        stream.write(raw)
    print(len(raw), digest(raw))
