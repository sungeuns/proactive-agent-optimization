"""Four private local displays, two persistent watches, one isolated shop."""

import sys
import time
from threading import Event
from unittest.mock import patch

from tools import lantern_latch_pulse_gap_window_pair as pair

from . import lantern_latch_pulse_gap_window_resume_shop_run as prior
from .lantern_forecast_trial import canonical
from .lantern_latch_pulse_http import ROOT, digest, need

base, old, rec, w = prior.base, prior.old, prior.rec, prior.w
SKUS, p, paths = prior.SKUS, prior.p, prior.paths
STEM = "lantern-latch-pulse-gap-window-pair-shop"
FILE = ROOT / "results/measured" / f"{STEM}.json"
PLAN = f"research/{STEM}-plan.ko.md"
PLAN_SHA = "6419ffa15992c45908fd7916a786e7558c5b54db0bc37fe53ef360c046a08ca5"
METHODS = ("current", "history")
ROLES = ("primary", "backup")
ARMS = tuple(f"{method}_{role}" for method in METHODS for role in ROLES)
ORDINARY = (base.H, base.A)
CASES = (
    ("online", ORDINARY),
    ("backup", ORDINARY),
    ("return", (base.A, base.H, base.A)),
    ("early", ORDINARY),
    ("late", ORDINARY),
    ("revoked", ORDINARY),
    ("ambiguous", ORDINARY),
    ("withdraw", ORDINARY),
    ("quiet", (base.A, (98000, 102000), base.A)),
)
RENEW = ("online", "return", "ambiguous")


def sources():
    need(digest((ROOT / PLAN).read_bytes()) == PLAN_SHA)
    return prior.sources() | {
        PLAN: PLAN_SHA,
        **{
            name: digest((ROOT / name).read_bytes())
            for name in (
                "tools/lantern_latch_pulse_gap_window_pair.py",
                "optional/lantern_latch_pulse_gap_window_pair_shop_run.py",
            )
        },
    }


def availability(name, stage):
    """Prespecified host inputs. A connected screen may still lack consent."""
    online = set(ROLES)
    if name in ("early", "late"):
        online = set() if stage == "first" else {"backup"}
    elif name == "return":
        online = {"backup"} if stage == "first" else {"primary"}
    elif name in ("backup", "revoked") or (
        name in ("ambiguous", "online") and stage != "first"
    ):
        online = {"backup"}
    return {
        role: {
            "online": role in online,
            "authorized": not (name == "revoked" and role == "backup"),
        }
        for role in ROLES
    }


def issue(tables, at, sale):
    """Omit intermediate edits only in the explicitly synthetic comparison arm."""
    ends = []
    for t, board in (tables[0], tables[-1]):
        html = paths.encode("current_html", board)
        ends.append((t, paths.decode("current_html", html)))
    result = {}
    for method, path in (("current", ends), ("history", tables)):
        raw = w.snapshot(
            prior.SERIES,
            path[0][0],
            prior.ITEMS,
            prior.history(path),
            prior.WIDTH,
            0,
            at,
            min(sale, at + 5000),
            sale,
        )
        result[method] = {"raw": raw.decode("ascii"), "pin": p.digest(p.parse(raw))}
    return result


def submit(db, method, name, stage, devices, quote, pin):
    inputs = availability(name, stage)
    log = {"before": rec(w.status, db), "inputs": inputs, "checks": [], "notify": []}

    def allowed(requested):
        result = requested == pin and name != "withdraw"
        log["checks"].append([old.now(), "pin", result])
        return result

    def ready(role):
        role_state = inputs[role]
        result = role_state["authorized"] and role_state["online"]
        log["checks"].append([old.now(), role, result])
        return result

    def emit(role, cards, cutoff):
        ((sku, total, origin),) = cards
        key = old.panel(((sku, total),))
        need(
            name != "withdraw" and inputs[role]["authorized"] and inputs[role]["online"]
        )
        start = old.now()
        need(key in old.PANELS and start < cutoff)
        screen = devices[f"{method}_{role}"][1]
        ident = screen.send(key, timeout=3500)
        ack = name != "ambiguous"
        log["notify"].append(
            {
                "start": start,
                "at": old.now(),
                "id": ident,
                "key": key,
                "origin": origin,
                "role": role,
                "cutoff": cutoff,
                "ack": ack,
            }
        )
        return ack

    log["submit"] = rec(
        pair.deliver, db, quote, pin=pin, allowed=allowed, ready=ready, emit=emit
    )
    log["after"] = rec(w.status, db)
    return log


def round_trip(site, workers, dbs, devices, tables, sale, name, renew):
    cycle = {}
    if renew:
        cycle["confirmed"] = base.quotes(site, workers)
        need({k: v[1]["total"] for k, v in cycle["confirmed"].items()} == tables[-1][1])
    at = cycle["at"] = old.now()
    packets = cycle["packets"] = issue(tables, at, sale)
    cycle["review"] = {
        method: rec(
            w.receive, db, packets[method]["raw"].encode(), packets[method]["pin"]
        )
        for method, db in dbs.items()
    }
    if name == "withdraw":
        cycle["withdraw"] = {method: rec(w.withdraw, db) for method, db in dbs.items()}
    carts = cycle["carts"] = base.quotes(site, workers)
    for stage in ("renew",) if renew else ("first", "retry"):
        if stage == "retry":
            if name == "late":
                old.until(at + 5010)
                carts = cycle["late_carts"] = base.quotes(site, workers)
            else:
                time.sleep(0.110)
        cycle[stage] = {
            method: submit(
                db,
                method,
                name,
                stage,
                devices,
                carts[SKUS[0]][1],
                packets[method]["pin"],
            )
            for method, db in dbs.items()
        }
    return cycle


def trial(site, workers, screens, index, name, prices):
    row = {"case": name, "steps": [], "rounds": [], "screens": {}}
    dbs = {m: site.dir / f"pair-{index}-{m}.db" for m in METHODS}
    devices = {}
    for i, arm in enumerate(ARMS):
        screen = (index + i) % 4
        devices[arm] = (None, screens[screen], screen)
        row["screens"][arm] = {"screen": screen, "samples": []}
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
                    m: rec(
                        w.enroll,
                        db,
                        prior.SERIES,
                        edit[1]["at"],
                        prior.ITEMS,
                        watch,
                        prior.WIDTH,
                    )
                    for m, db in dbs.items()
                }
            need(old.now() < edit[1]["until"])
        sale = row["steps"][-1]["edit"][1]["until"]
        for renewal in (False, True) if name in RENEW else (False,):
            row["rounds"].append(
                round_trip(site, workers, dbs, devices, tables, sale, name, renewal)
            )
        old.until(max(min(row["rounds"][-1]["at"] + 5000, sale) + 10, old.now() + 850))
        row["rise"] = rec(base.call, site, "edit", "new", *base.H, *base.NORMAL)
        row["rise_carts"] = base.quotes(site, workers)
    finally:
        done.set()
        task.result(timeout=3)
    print(
        name,
        [
            attempt["submit"][1]["status"]
            for cycle in row["rounds"]
            for stage in ("first", "retry", "renew")
            for attempt in cycle.get(stage, {}).values()
        ],
        flush=True,
    )
    return row


def measure():
    with patch.multiple(base, ARMS=ARMS, CASES=CASES, sources=sources, run_case=trial):
        return base.measure()


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"] and FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(measure())
    with FILE.open("xb") as stream:
        stream.write(raw)
    print(len(raw), digest(raw))
