"""Cross-check public HTML, committed changes, new agent processes and Dunst pixels."""

import argparse
import gzip
import json
from pathlib import Path

from . import lantern_peak_drop as drop
from . import lantern_peak_final as final
from . import lantern_peak_run as run
from .lantern_forecast_trial import canonical, exact, frames
from .lantern_peak_run import MODES, ROOT, VISITS, agent, base, need
from .lantern_terms_trial import timed

FILE = ROOT / "results/measured/lantern-peak.json"
PIN = "767747aa3f599e888d743a360f945da896d9986014d1e8337d54ef836ea888ff"
SECOND = FILE.with_name("lantern-peak-final.json")
PIN2 = "ab5715d0f91af3ef38713958a326b512f91a96d613289017770bede7cb8943c7"
THIRD = FILE.with_name("lantern-peak-drop.json")
PIN3 = "9c1ae0f9b820d0c7ab47d334eebd20bdc97e08ea9096b63e2e417ff23c0f69a0"
BUDGET = 100000


def load(path=None, again=False, *, declines=False):
    source, pin = (
        (THIRD, PIN3) if declines else (SECOND, PIN2) if again else (FILE, PIN)
    )
    raw = (path or source).read_bytes()
    if path is None:
        exact(base.digest(raw), pin)
    data = json.loads(raw)
    exact(raw == canonical(data), True)
    return data


def witness(seq, kind):
    """Independent oracle using complete price runs. Valid for this untruncated peak trace."""
    runs = [
        [i, value] for i, value in enumerate(seq, 1) if i == len(seq) or seq[i] != value
    ]
    if kind == "current":
        return [], len(seq) - 1
    if kind == "two":
        return runs[:-1][-2:], runs[-4][0] if len(runs) > 3 else 0
    need(kind == "peaks")
    peaks = []
    for j in range(1, len(runs) - 1):
        stamp, total = runs[j]
        if runs[j - 1][1] < total and total > max(seq[stamp:]):
            peaks.append([stamp, total])
    need(len(peaks) <= 8)
    return peaks, 0


def check_quote(entry, i, total, lo, hi):
    unit = 95000 if i <= 12 else total - 3000
    fee = total - unit
    data = timed(entry, lo, hi)
    receipt = agent.core.cart.receipt(data["after"])
    exact(data["after"]["id"], 10)
    exact(
        [receipt[k] for k in ("sku", "unit", "shipping", "total")],
        ["LOC01", unit, fee, total],
    )
    exact(data["after"]["packages"][0]["rates"][0]["method_id"], "flat_rate")
    exact([p for p, _, _ in data["sizes"]], ["", "/update-customer", "/add-item"])
    need(
        all(
            type(a) is int and type(b) is int and 20 < b < a < 100000
            for _, a, b in data["sizes"]
        )
    )
    return data


def read_page(entry, i, seq, kind, plain, lo, hi, again):
    page = timed(entry, lo, hi)
    exact(page["path"], run.ROUTE)
    if again:
        exact(sorted(page), ["html", "path"])
    else:
        exact(page["header"], 0)
    raw = page["html"].encode()
    price, msg = agent.parse(raw, run.WATCH, kind)
    total = seq[-1]
    unit, fee = run.amounts(i, total)
    exact(price, {"sku": "LOC01", "unit": unit, "shipping": fee, "total": total})
    if msg is not None:
        exposed, cut = witness(seq, kind)
        expected = {
            "v": 1,
            "series": "ShopTrial",
            "id": 10,
            "sku": "LOC01",
            "unit": unit,
            "fee": fee,
            "mode": kind,
            "prior": exposed,
            "cut": cut,
            "rev": len(seq),
        }
        exact(msg, expected)
        need(raw.split(agent.BEGIN)[0] + agent.TAIL == plain)
    return msg, len(raw), len(gzip.compress(raw, compresslevel=6, mtime=0))


def expected(msg, mode, last, seq):
    total = seq[-1]
    stamp = msg["rev"] if msg else None
    above = None
    if msg:
        above = max(
            (r for r, v in msg["prior"] if r > last and v > BUDGET), default=None
        )
    if not last:
        reason = "baseline"
    elif total > BUDGET:
        reason = "outside"
    elif seq[last - 1] > BUDGET:
        reason = "entered"
    elif above is not None:
        reason = "returned"
    elif mode == "every":
        reason = "every"
    else:
        reason = "inside" if msg and msg["cut"] <= last else "unknown"
    return {
        "rev": stamp,
        "status": reason,
        "total": total,
        "check": reason in ("entered", "returned", "every"),
        "above": above,
    }


def outcome(screen, total, lo, at, hi):
    sent, samples = screen
    key = f"LOC01-{total}exact"
    need(all(value in ("blank", "unknown", key) for _, value, _ in samples))
    simple = [[t, "exact" if v == key else v, e] for t, v, e in samples]
    measure = frames([sent, simple], lo, hi)
    need(measure["gap"] <= 100)
    for field in ("first", "cleared"):
        if measure[field] is not None:
            measure[field] -= at
    return measure


def verify(data, smoke=False, again=False, *, declines=False):
    if declines:
        need(not smoke)
        again = True
    visits = drop.visits() if declines else VISITS
    exact(
        data["sources"],
        drop.sources() if declines else final.sources() if again else run.sources(),
    )
    plugin = final.plugin if again else run.store.plugin
    exact(data["package"], base.digest(plugin.package()))
    processes = []

    def process(op, body):
        raw = body.encode()
        processes.append([op, len(raw), base.digest(raw), 0])

    exact(data["orders"], {"count": 0})
    exact(
        data["store"],
        {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "Asia/Seoul",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        },
    )
    exact(data["servers"], ["1.12.2 (2025-03-05)"] * 5)
    for mode in MODES:
        exact(data["templates"][mode], data["templates"]["plain"])
        exact(sorted(data["templates"][mode].values()), sorted([*run.PANELS, "blank"]))
    case = data["case"]
    exact(case["plugin"], {"enabled": True, "theme": "ipsum"})
    exact(case["denied"], [[v, 0] for v in ["series", "sku", "ended", "off", "old"]])
    lo = 0
    seq = []
    trace = []
    for i, (visit, row) in enumerate(
        zip(visits[:4] if smoke else visits, case["reads"], strict=True)
    ):
        # Price changes switch from shipping to unit cost at revision 31.
        phase = 0 if len(seq) < 30 else 13
        need(len(seq) + len(visit) <= 30 or len(seq) >= 30)
        at = row["epoch"]
        hi = at + 5000
        need(lo <= at and hi < case["cutoff"] * 1000)
        last = len(seq)
        entrances = []
        for j, (total, r) in enumerate(zip(visit, row["steps"], strict=True)):
            stop = hi if j == len(visit) - 1 else at + 1
            if j == len(visit) - 1:
                need(lo <= at)
                lo = at
            unit = 95000 if phase == 0 else total - 3000
            exact(
                timed(r["change"], lo, stop),
                {
                    "unit": unit,
                    "rule": {
                        "before_coupon": False,
                        "fee": total - unit,
                        "minimum": 200000,
                    },
                },
            )
            if seq and total <= BUDGET < seq[-1]:
                entrances.append(len(seq) + 1)
            seq.append(total)
            process("publish", str(len(seq)))
            exact(timed(r["publish"], r["change"][2], stop), {"revision": len(seq)})
            truth = check_quote(r["truth"], phase, total, r["publish"][2], stop)
            lo = r["truth"][2]
        active = seq[-1] <= BUDGET
        event = bool(active and entrances)
        facts = {
            "states": list(visit),
            "end": len(seq),
            "new": entrances,
            "live": event,
            "missed": len(entrances) - int(event),
            "lanes": {},
        }
        pages = {}
        plain = row["pages"]["plain"][1]["html"].encode()
        exact(sorted(row["pages"]), sorted(agent.MODES))
        exact(sorted(row["attempts"]), sorted(MODES))
        for mode in MODES[i % 5 :] + MODES[: i % 5]:
            kind = mode if mode != "every" else "plain"
            if kind not in pages:
                entry = row["pages"][kind]
                pages[kind] = read_page(entry, phase, seq, kind, plain, lo, hi, again)
                process("read", entry[1]["html"])
                lo = entry[2]
            msg, size, z = pages[kind]
            decision = expected(msg, mode, last, seq)
            item = row["attempts"][mode]
            exact(timed(item["read"], lo, hi), decision)
            lo = item["read"][2]
            hit = decision["check"]
            exact(
                sorted(item),
                sorted(["read", "cart", "claim", "screen"] if hit else ["read"]),
            )
            action = {
                "status": decision["status"],
                "above": decision["above"],
                "cart": int(hit),
                "ok": 0,
                "duplicate": 0,
                "shown": 0,
                "html": size,
                "gzip": z,
                "cart_gzip": 0,
                "prior": msg["prior"] if msg else [],
                "cut": msg["cut"] if msg else None,
            }
            if hit:
                need(active)
                paid = check_quote(item["cart"], phase, seq[-1], lo, hi)
                exact(paid, truth)
                exact(
                    timed(item["claim"], item["cart"][2], hi),
                    {"sku": "LOC01", "matched_krw": seq[-1]},
                )
                lo = item["claim"][2]
                need(lo + 950 < hi)
                timing = outcome(item["screen"], seq[-1], lo, at, hi)
                action.update(timing)
                action["shown"] = timing["ok"] * int(event)
                action["duplicate"] = int(not event)
                action["cart_gzip"] = sum(b for _, _, b in paid["sizes"])
            facts["lanes"][mode] = action
        need(lo <= row["finish"] < hi)
        trace.append(facts)
        lo = hi
    if again:
        actual = data["processes"]
        exact(actual[:-5], processes)
        # Series and opt-out keep the plain card. A mismatched SKU yields
        # no body. Expiration falls back to a full WordPress product page.
        last_card = ["read", len(plain), base.digest(plain), 0]
        exact(actual[-5], last_card)
        exact(actual[-4], ["read", 0, base.digest(b""), 0])
        exact(actual[-2], last_card)
        for op, n, digest, errors in actual[-3:-2]:
            exact([op, errors], ["read", 0])
            need(
                type(n) is int
                and n > 4096
                and len(digest) == 64
                and bytes.fromhex(digest).hex() == digest
            )
        process("publish", "0")
        exact(actual[-1], processes[-1])
        if declines:
            rows = load(again=True)["case"]["reads"]

            def quotes(reads):
                return [
                    [step[k][1] for k in ("change", "publish", "truth")]
                    for row in reads
                    for step in row["steps"]
                ]

            exact(quotes(case["reads"]), quotes(rows))
            expected_visits = (
                [1]
                + [j + 1 for j in range(1, len(seq)) if seq[j] < seq[j - 1]]
                + [len(seq)]
            )
            exact([r["end"] for r in trace], expected_visits)
            for row in trace[1:-1]:
                day = row["end"]
                prior = row["lanes"]["two"]["prior"][-1]
                exact(prior, [day - 1, seq[day - 2]])
                exact(row["live"], seq[day - 1] <= BUDGET < prior[1])
                exact(bool(row["lanes"]["two"]["cart"]), row["live"])
            return trace
        original = load()
        first = verify(original)
        for row, old, observations, baseline in zip(
            case["reads"], original["case"]["reads"], trace, first, strict=not smoke
        ):
            for key, page in row["pages"].items():
                exact(page[1]["html"], old["pages"][key][1]["html"])
            for mode, item in row["attempts"].items():
                prior = old["attempts"][mode]
                exact(sorted(item), sorted(prior))
                for key in ("read", "cart", "claim"):
                    if key in item:
                        exact(item[key][1], prior[key][1])
                for key in ("shown", "ok", "duplicate"):
                    exact(
                        observations["lanes"][mode][key], baseline["lanes"][mode][key]
                    )
    return trace


def report(trace):
    cols = ("cart", "ok", "shown", "duplicate", "html", "gzip", "cart_gzip")
    return {
        mode: {k: sum(r["lanes"][mode][k] for r in trace) for k in cols}
        for mode in MODES
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fresh", type=Path)
    p.add_argument("--smoke", action="store_true")
    route = p.add_mutually_exclusive_group()
    route.add_argument("--final", action="store_true")
    route.add_argument("--drops", action="store_true")
    args = p.parse_args()
    trace = verify(
        load(args.fresh, args.final, declines=args.drops),
        args.smoke,
        args.final,
        declines=args.drops,
    )
    print(
        "entries",
        sum(len(r["new"]) for r in trace),
        "observable",
        sum(r["live"] for r in trace),
    )
    print(report(trace))
