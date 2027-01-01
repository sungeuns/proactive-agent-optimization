"""Opt-in isolated WooCommerce, four loopback readers and rotated private displays."""

import sys
import time
from collections import Counter
from functools import partial
from itertools import pairwise
from threading import Event
from unittest.mock import patch

from tools import lantern_latch_pulse_gap_window_recheck as recheck

from . import lantern_latch_pulse_gap_window_pair_shop_run as paired
from . import lantern_latch_pulse_http as http
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

base, old, rec, w = paired.base, paired.old, paired.rec, paired.w
prior, p, SKUS = paired.prior, paired.p, paired.SKUS
STEM = "lantern-latch-pulse-gap-window-recheck-shop"
FILE = ROOT / "results/measured" / f"{STEM}.json"
PLAN = f"research/{STEM}-plan.ko.md"
PLAN_SHA = "6b3645177ea96c1f23b9d23192234625bb276802290e0e439a445a4ef44619c0"
ARMS = ("current_html", "current_json", "pulse_html", "pulse_json")
CASES = (
    ("direct", paired.ORDINARY),
    *((f"return{i}", (base.A, base.H, base.A)) for i in range(1, 5)),
    ("quiet", (base.A, (98000, 102000))),
    ("other", (base.H, (102000, 98000))),
    ("revoked", paired.ORDINARY),
    ("late", paired.ORDINARY),
    ("withdraw", paired.ORDINARY),
    ("ambiguous", paired.ORDINARY),
)


def sources():
    need(digest((ROOT / PLAN).read_bytes()) == PLAN_SHA)
    return paired.sources() | {
        PLAN: PLAN_SHA,
        **{
            name: digest((ROOT / name).read_bytes())
            for name in (
                "tools/lantern_latch_pulse_gap_window_recheck.py",
                "optional/lantern_latch_pulse_gap_window_recheck_shop_run.py",
            )
        },
    }


def payload(arm, tables):
    """Only the merchant-side producer can see intermediate carts."""
    if arm.startswith("current"):
        return tables[-1][1].copy()
    steps = []
    for seq, ((_, before), (at, prices)) in enumerate(pairwise(tables), 2):
        rows = [[k, before[k], prices[k]] for k in SKUS if prices[k] != before[k]]
        steps.append([seq, at, rows, p.checkpoint(prior.SERIES, seq, at, prices)[2]])
    return {
        "series": prior.SERIES,
        "v": 1,
        "base": p.checkpoint(prior.SERIES, 1, *tables[0]),
        "steps": steps,
    }


def decode(arm, doc, opening, applied):
    if arm.startswith("current"):
        p.totals(doc)
        need(set(doc) == set(SKUS))
        return [opening, (applied, doc)]
    first, prices = opening
    p.validate(doc, prior.SERIES, "base steps")
    head = p.checkpoint(prior.SERIES, 1, first, prices)
    need(doc["base"] == head)
    state = {
        "series": prior.SERIES,
        "head": head,
        "prices": prices.copy(),
        "pending": {},
        "caps": {},
    }
    result = [opening]
    for step in doc["steps"]:
        p.changes(state, step)
        result.append((step[1], state["prices"].copy()))
    need(result[-1][0] == applied)
    return result


def packet(tables, at, end):
    return w.snapshot(
        prior.SERIES,
        tables[0][0],
        prior.ITEMS,
        prior.history(tables),
        prior.WIDTH,
        0,
        at,
        min(at + 5000, end),
        end,
    )


def release(tables, sale):
    at = tables[-1][0]
    return recheck.notice(
        prior.SERIES,
        tables[0][0],
        prior.ITEMS,
        prior.history(tables),
        prior.WIDTH,
        0,
        at,
        at + 5000,
        sale,
    )


def available(name, retry=False):
    if retry:
        return ("backup",) if name == "direct" else ("primary",)
    if name == "direct":
        return ("primary", "backup")
    return () if name == "revoked" else ("backup",)


def read_group(link, arm, tables, at, end, ticket, db, name):
    # Compute the expected pin on the trusted side independently of the transport.
    full = tables if arm.startswith("pulse") else [tables[0], tables[-1]]
    pin = p.digest(p.parse(packet(full, at, end)))
    data = payload(arm, tables)
    applied = tables[-1][0]
    counts = Counter()
    need(name != "withdraw" and available(name) and old.now() < ticket["until"])
    call = rec(
        http.request, link, data, arm, f"/{ticket['scope']}", applied, {}, counts
    )
    result = call[1]
    path = decode(arm, result, tables[0], applied)
    raw = packet(path, at, end)
    return {
        "call": [call[0], http.render(result, arm).decode(), call[2]],
        "counts": counts,
        "pin": pin,
        "snapshot": raw.decode(),
        "receive": rec(w.receive, db, raw, pin),
    }


def attempt(db, name, ticket, pin, quote, screen, retry):
    roles = available(name, retry)
    checks, notify = [], []

    def allowed(value):
        accepted = value == pin and name != "withdraw"
        checks.append([old.now(), "pin", accepted])
        return accepted

    def ready(role):
        checks.append([old.now(), role, role in roles])
        return role in roles

    def emit(role, cards, cutoff):
        ((sku, price, origin),) = cards
        key = old.panel(((sku, price),))
        start = old.now()
        need(role in roles and key in old.PANELS and start < cutoff)
        ident = screen.send(key, timeout=3500)
        ack = name != "ambiguous"
        notify.append(
            {
                "role": role,
                "start": start,
                "at": old.now(),
                "id": ident,
                "origin": origin,
                "key": key,
                "ack": ack,
                "cutoff": cutoff,
            }
        )
        return ack

    submitted = rec(
        recheck.deliver,
        db,
        ticket,
        quote,
        pin=pin,
        allowed=allowed,
        ready=ready,
        emit=emit,
    )
    return {
        "roles": roles,
        "checks": checks,
        "notify": notify,
        "submit": submitted,
        "after": rec(w.status, db),
    }


def reconnect(row, link, site, workers, devices, tables, sale):
    name = row["case"]
    raw = release(tables, sale)
    pin = p.digest(p.parse(raw))
    row.update(notice=raw.decode(), pin=pin)
    row["remember"] = {
        k: rec(recheck.remember, db, raw, pin, unavailable=True)
        for k, (db, _, _) in devices.items()
    }
    if name == "withdraw":
        row["withdraw"] = {k: rec(w.withdraw, d[0]) for k, d in devices.items()}
    old.until(sale - 4200 if name == "late" else tables[-1][0] + 5010)
    returned = row["returned"] = old.now()
    requests = row["requests"] = {}
    for arm, (db, _, _) in devices.items():
        requests[arm] = [
            rec(
                recheck.request,
                db,
                returned,
                allowed=lambda: name != "withdraw",
                ready=available(name).__contains__,
            )
            for _ in range(2)
        ]
    tickets = {
        arm: r[0][1] for arm, r in requests.items() if r[0][1]["status"] == "refresh"
    }
    until = old.now() + 850
    if tickets:
        confirmed = row["confirmed"] = base.quotes(site, workers)
        need({k: v[1]["total"] for k, v in confirmed.items()} == tables[-1][1])
        at = row["at"] = old.now()
        end = min(sale, *(t["until"] for t in tickets.values()))
        review = row["review"] = {
            arm: read_group(link, arm, tables, at, end, t, devices[arm][0], name)
            for arm, t in tickets.items()
        }
        carts = row["carts"] = base.quotes(site, workers)
        for stage in ("first", "retry"):
            if stage == "retry":
                time.sleep(0.110)
            row[stage] = {
                arm: attempt(
                    devices[arm][0],
                    name,
                    ticket,
                    review[arm]["pin"],
                    carts[SKUS[0]][1],
                    devices[arm][1],
                    stage == "retry",
                )
                for arm, ticket in tickets.items()
            }
        until = max(min(at + 5000, end) + 10, old.now() + 850)
    old.until(until)


def trial(link, site, workers, screens, index, name, prices):
    order = ARMS[index % 4 :] + ARMS[: index % 4]
    row = {"case": name, "steps": [], "screens": {}, "order": order}
    devices = {}
    for arm in order:
        k = (ARMS.index(arm) + index) % 4
        devices[arm] = (site.dir / f"recheck-{index}-{arm}.db", screens[k], k)
        row["screens"][arm] = {"screen": k, "samples": []}
    extended = site.dir / "extended.php"
    if index == 0:
        extended.write_bytes(prior.lab.lab.php())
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
        for i, amounts in enumerate(prices):
            final = i == len(prices) - 1
            if final:
                old.until((old.now() // 1000 + 1) * 1000 + 10)
            with patch.object(base, "PHP", extended if final else base.PHP):
                edit = rec(base.call, site, "edit", "new", *amounts, *base.NORMAL)
            carts = base.quotes(site, workers)
            row["steps"].append({"edit": edit, "carts": carts})
            board = prior.lab.source.live.checked(edit[1], carts)[1]
            tables.append((edit[1]["at"], board))
            if not i:
                watch = f"{prior.topics.WATCH}\n{SKUS[0]},100000,\n".encode()
                row["enroll"] = {
                    k: rec(
                        w.enroll,
                        d[0],
                        prior.SERIES,
                        edit[1]["at"],
                        prior.ITEMS,
                        watch,
                        prior.WIDTH,
                    )
                    for k, d in devices.items()
                }
            need(old.now() < edit[1]["until"])
        reconnect(
            row,
            link,
            site,
            workers,
            devices,
            tables,
            row["steps"][-1]["edit"][1]["until"],
        )
        row["rise"] = rec(base.call, site, "edit", "new", *base.H, *base.NORMAL)
        row["rise_carts"] = base.quotes(site, workers)
    finally:
        done.set()
        task.result(timeout=3)
    print(
        name,
        [r[0][1]["status"] for r in row["requests"].values()],
        [x["submit"][1]["status"] for x in row.get("first", {}).values()],
        flush=True,
    )
    return row


def measure():
    with (
        http.loopback() as link,
        patch.multiple(
            base,
            ARMS=ARMS,
            CASES=CASES,
            sources=sources,
            run_case=partial(trial, link),
        ),
    ):
        return base.measure()


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(measure())
    with FILE.open("xb") as stream:
        stream.write(raw)
    print(len(raw), digest(raw))
