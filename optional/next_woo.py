"""What does 'my first new sale' mean when a Woo merchant edits a live schedule?"""

import argparse
import itertools
import json
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import counter_woo as pages
from . import cutoff_woo as lab

REPORT = lab.REPORT.with_name("next-woo.json")
ROLE = "if ($role==='next_woo') {require __DIR__.'/../next_woo.php';exit(1);}\n"
CLEAR = {"sale": 0, "from": "", "to": ""}


@contextmanager
def store():
    native = lab.native
    runtime = native.runtime
    original = runtime.store
    plugin = runtime.ROOT / "woocommerce/offerwatch-window/offerwatch-window.php"

    @contextmanager
    def inject(*args, **kwargs):
        boot = runtime.HERE / "bootstrap.php"
        require(
            boot.parent.parent == Path("/tmp") and boot.parent.name.startswith("tmp")
        )
        marker = "ob_start();"
        src = boot.read_text()
        require(src.count(marker) == 1 and "'" not in str(plugin))
        block = """if ($role==='next_woo') {
    define('OFFERWATCH_WINDOW',[11=>'lamp']);
    $GLOBALS['wp_filter']['muplugins_loaded'][1][] = [
        'function'=>static function() { require 'PLUGIN'; },'accepted_args'=>0
    ];
}
"""
        boot.write_text(
            src.replace(marker, block.replace("PLUGIN", str(plugin)) + marker)
        )
        with original(*args, **kwargs) as ask:
            yield ask

    with (
        patch.object(native, "ROLE", native.ROLE + ROLE + pages.ROLE),
        patch.object(runtime, "store", inject),
        lab.store() as shop,
        ThreadPoolExecutor(max_workers=4) as pool,
    ):
        yield Merchant(shop, pool)


def stamp():
    return time.time_ns() // 1000000


def wait(ms):
    time.sleep(max(0, (ms - stamp()) / 1000))


def page(source):
    result = pages.read(source, "11")
    parser = pages.Reading()
    parser.feed(source["html"])
    parser.close()
    graph = json.loads(parser.ld_body)
    (items,) = list(pages.nested(graph, "offers"))
    offer = items[0] if isinstance(items, list) else items
    require(offer["@type"] == "Offer" and offer["priceCurrency"] == "KRW")
    return {
        "at": stamp(),
        "visible_prices": result["prices"],
        "text_sha256": result["text"],
        "offer": {k: offer.get(k) for k in ("price", "validFrom", "validThrough")},
        "offer_sha256": pages.digest(lab.clock.compact(offer)),
    }


class Merchant:
    def __init__(self, shop, pool):
        self.shop = shop
        self.pool = pool
        self.ask = shop.ask

    def write(self, fields):
        if not fields:
            return None
        return {"requested": fields, **self.ask("next_woo", op="put", fields=fields)}

    def inspect(self):
        return page(self.ask("counter_woo", id=11))

    def snap(self, label, fields=None):
        edit = self.write(fields)
        start = stamp()
        html = self.pool.submit(self.inspect)
        api = self.pool.submit(self.ask, "next_woo", op="public")
        manager = self.pool.submit(self.ask, "next_woo", op="admin")
        cart, _ = self.shop.quote()
        admin = self.shop.normalize(manager.result())
        result = {
            "name": label,
            "put": edit,
            "began": start,
            "html": html.result(),
            "api": api.result(),
            "admin": admin,
            "cart": {
                "values": cart["amount"],
                "window": cart["window"],
                "at": cart["arrived"],
            },
            "done": stamp(),
        }
        print(
            label,
            admin["from"],
            admin["to"],
            admin["instance"],
            result["api"]["active"],
            result["cart"]["values"][-1],
            flush=True,
        )
        return result


SEQUENCES = (
    "ongoing",
    "scheduled",
    "same_second",
    "backdated",
    "over_limit",
    "new_price",
    "undated",
    "move_future",
)


def terms(begin, end, amount=97500):
    return {"from": begin, "to": end, "sale": amount}


def run(shop, case):
    shop.write(CLEAR)
    rows = []

    def add(label, fields=None):
        rows.append(shop.snap(label, fields))

    now = stamp() // 1000
    old = now - 80
    end = now + 300
    if case in ("ongoing", "move_future"):
        base = terms(old, end)
    elif case == "scheduled":
        base = terms(now + 5, end)
    elif case == "over_limit":
        base = terms(old, end, 99000)
    else:
        base = None
    add("signup", base)
    if case == "same_second":
        wait((stamp() // 1000 + 1) * 1000 + 30)
    grant = stamp()
    shifted = grant // 1000 + 1
    if case == "ongoing":
        add("extended", {"to": end + 60})
        add("backward", {"from": old - 60})
        wait(shifted * 1000 + 70)
        add("forward", {"from": shifted})
        add("null_start", {"from": None})
        add("no_start", {"from": ""})
        add("start_restored", {"from": shifted})
        add("null_end", {"to": None})
        add("no_end", {"to": ""})
        add("end_restored", {"to": end + 60})
        add("off", CLEAR)
        add("same_again", terms(shifted, end + 60))
        add("again_plus", {"to": end + 70})
        add("off_again", CLEAR)
        add("second", terms(shifted, end + 60))
    elif case == "scheduled":
        add("postponed", {"from": now + 9})
        wait((now + 5) * 1000 + 200)
        add("old_date")
        wait((now + 9) * 1000 + 200)
        add("effective")
        add("extended", {"to": end + 60})
    elif case == "same_second":
        add("now", terms(grant // 1000, end))
    elif case == "backdated":
        wait(shifted * 1000 + 70)
        add("retro", terms(old, end))
        add("corrected", {"from": shifted})
        add("off", CLEAR)
        add("second", terms(shifted, end))
    elif case == "over_limit":
        add("price_only", {"sale": 97500})
        add("off", CLEAR)
        add("eligible", terms(old, end))
    elif case == "new_price":
        wait(shifted * 1000 + 70)
        add("above", terms(shifted, end, 99000))
        add("off", CLEAR)
        add("eligible", terms(stamp() // 1000, end))
    elif case == "undated":
        add("new_open", {"sale": 97500})
        add("off", CLEAR)
        add("second", terms(stamp() // 1000, end))
    elif case == "move_future":
        resume = grant // 1000 + 4
        add("paused", {"from": resume})
        wait(resume * 1000 + 200)
        add("effective")
    else:
        raise ValueError("Unexpected local test case")
    return {"grant": grant, "rows": rows}


def measure():
    shops = []
    for direction in (1, -1):
        with store() as shop:
            cases = {k: run(shop, k) for k in SEQUENCES[::direction]}
            shops.append({"cases": cases, "version": shop.ask("versions")})
    return {"stores": shops, "orders": 0}


TARGETS = dict(
    zip(
        SEQUENCES,
        (
            "same_again",
            "effective",
            "now",
            "retro",
            "eligible",
            "eligible",
            "new_open",
            "effective",
        ),
        strict=True,
    )
)
# Keep only these observations from signup to the last listed row.
PARTIAL = {
    "only_rewrite": ("ongoing", ("forward",)),
    "only_reopen": ("ongoing", ("same_again",)),
    "only_later_reopen": ("ongoing", ("second",)),
    "removed_start": ("ongoing", ("no_start", "start_restored")),
    "removed_end": ("ongoing", ("no_end", "end_restored")),
    "missed_first": ("ongoing", ("off", "second")),
    "missed_backdated": ("backdated", ("off", "second")),
    "missed_suspension": ("move_future", ("effective",)),
    "scheduled_only": ("scheduled", ("effective",)),
    "skipped_expensive": ("new_price", ("eligible",)),
    "missed_undated": ("undated", ("off", "second")),
    "missed_reset": ("over_limit", ("eligible",)),
}
METHODS = (
    "price",
    "total_cross",
    "offer",
    "changed",
    "both",
    "window_gap",
    "discount_gap",
    "discount_gap_dated",
    "gap_stop",
    "recover",
)


def iso(value):
    if value is None:
        return None
    dt = datetime.fromisoformat(value)
    require(dt.tzinfo is not None)
    return int(dt.timestamp())


def uid(row):
    w = row["cart"]["window"]
    return w["instance"] if w else None


def check(row):
    cart, api, html, admin = (row[k] for k in ("cart", "api", "html", "admin"))
    start, done = row["began"], row["done"]
    require(all(start <= v["at"] <= done for v in (cart, api, html, admin)))
    if row["put"]:
        p = row["put"]
        require(p["began"] <= p["saved"] <= start)
        require(all(p["began"] <= v <= p["saved"] for v in p["events"]))
    sale, begin, end = admin["sale"], admin["from"], admin["to"]
    live = (
        bool(sale)
        and (not begin or begin * 1000 <= start)
        and (not end or end * 1000 > done)
    )
    price = sale if live else 111000
    shipping = 2500 if live else 0
    require(sale in (0, 97500, 99000))
    require(api["active"] == live and not api["timing_fields"])
    require(api["unit"] == admin["unit"] == price == int(html["offer"]["price"]))
    require(cart["values"] == [price, shipping, 0, price + shipping])
    require(html["visible_prices"] == ([111000, price] if live else [111000]))
    require(iso(html["offer"]["validFrom"]) == (begin if live else None))
    require(iso(html["offer"]["validThrough"]) == (end if live else None))
    w = cart["window"]
    require(bool(w) == bool(live and begin and end))
    if w:
        require(set(w) == {"campaign", "instance", "from", "until", "read"})
        require(w["campaign"] == "lamp" and w["instance"] == admin["instance"])
        require(type(w["instance"]) is int and w["instance"] > 0)
        require(
            w["from"] == begin
            and w["until"] == end
            and start // 1000 <= w["read"] <= done // 1000
        )
    return live


def episodes(case, sequence):
    """Label the entire controlled timeline, including states hidden from the replay."""
    rows = case["rows"]
    grant = case["grant"]
    require(rows[0]["name"] == "signup" and rows[0]["done"] <= grant)
    labels = {}
    target = None
    n = 0
    last = False
    after = 0
    for i, r in enumerate(rows):
        require(r["name"] not in labels)
        effective = check(r)
        if i:
            require(after <= (r["put"]["began"] if r["put"] else r["began"]))
        if i and effective and not last:
            n += 1
        if effective and n and not target and r["cart"]["values"][-1] <= 100000:
            target = r["name"]
        labels[r["name"]] = n if effective else None
        after = max(grant, r["done"])
        last = effective
    require(target == TARGETS[sequence])
    return labels


def pick(seq, grant, method):
    first = seq[0]
    previous = first
    observed = False
    for row in seq[1:]:
        if not previous["api"]["active"]:
            observed = True
        cart = row["cart"]
        active = row["api"]["active"]
        dated = (iso(row["html"]["offer"]["validFrom"]) or 0) * 1000 > grant
        changed = uid(row) is not None and uid(row) != uid(first)
        permit = {
            "price": True,
            "total_cross": previous["cart"]["values"][-1] > 100000,
            "offer": dated,
            "changed": changed,
            "both": dated and changed,
            "window_gap": uid(previous) is None and uid(row) is not None,
            "discount_gap": observed,
            "discount_gap_dated": observed and dated and changed,
        }[method]
        if permit and active and cart["values"][-1] <= 100000:
            return row["name"]
        previous = row
    return None


def notices(rows, visible, recover):
    """Counterfactual: seller counts changes in on_sale or this public profile's total.

    Only the decision uses the private cap. Missed rows may restore chronology,
    never trigger an alert at a past price.
    """
    wanted = {v["name"] for v in visible[1:]}
    state = (rows[0]["api"]["active"], rows[0]["cart"]["values"][-1])
    last = state[0]
    pending = []
    episode = 0
    target = None
    for row in rows[1:]:
        current = (row["api"]["active"], row["cart"]["values"][-1])
        if current != state:
            pending.append(current)
            state = current
        if row["name"] not in wanted:
            continue
        if len(pending) > 1 and not recover:
            return None
        for active, amount in pending:
            if active and not last:
                episode += 1
            if active and episode and target is None and amount <= 100000:
                target = episode
            last = active
        pending.clear()
        if target:
            if not current[0] or target != episode:
                return None
            if current[1] <= 100000:
                return row["name"]
    return None


def evaluate(case, name, selected=None):
    labels = episodes(case, name)
    items = {r["name"]: r for r in case["rows"]}
    visible = [items[n] for n in ("signup", *selected)] if selected else case["rows"]
    require(all(i["done"] < j["done"] for i, j in itertools.pairwise(visible)))
    first = TARGETS[name]
    target = labels[first] if items[first]["done"] <= visible[-1]["done"] else None
    scores = {}
    for method in METHODS:
        chosen = (
            notices(case["rows"], visible, method == "recover")
            if method in ("gap_stop", "recover")
            else pick(visible, case["grant"], method)
        )
        if chosen is None:
            grade = "missed" if target else "silent"
        elif labels[chosen] == 0:
            grade = "old"
        elif labels[chosen] != target:
            grade = "later"
        else:
            grade = "first" if chosen == first else "same_episode"
        scores[method] = (grade, chosen)
    return scores


def histogram(groups):
    return {m: dict(Counter(row[m][0] for row in groups)) for m in METHODS}


def contrasts(cases):
    rows = {r["name"]: r for r in cases["ongoing"]["rows"]}
    spans = [rows[k] for k in ("forward", "same_again", "second")]
    require(len({s["html"]["text_sha256"] for s in spans}) == 1)
    require(len({s["html"]["offer_sha256"] for s in spans}) == 1)
    require(len({s["api"]["sha256"] for s in spans}) == 1)
    require(len({uid(s) for s in [rows["signup"], *spans]}) == 4)
    require(uid(rows["signup"]) == uid(rows["extended"]) != uid(rows["backward"]))
    require(rows["forward"]["admin"]["from"] * 1000 > cases["ongoing"]["grant"])
    for label in ("start", "end"):
        key = "from" if label == "start" else "to"
        require(rows["null_" + label]["admin"][key] == rows["forward"]["admin"][key])
        empty = rows["no_" + label]
        require(
            empty["admin"][key] is None and empty["api"]["active"] and not uid(empty)
        )
        require(uid(rows[label + "_restored"]) != uid(rows["null_" + label]))
    grant = cases["same_second"]["grant"]
    put = cases["same_second"]["rows"][1]["put"]
    require(
        grant < put["saved"]
        and grant // 1000 == put["saved"] // 1000 == put["requested"]["from"]
    )
    delays = []
    for c in ("scheduled", "move_future"):
        timeline = cases[c]["rows"]
        opening = next(i for i, r in enumerate(timeline) if r["name"] == "effective")
        before, active = timeline[opening - 1 : opening + 1]
        begin = active["admin"]["from"] * 1000
        require(before["done"] < begin <= active["began"] and active["put"] is None)
        require(not uid(before) and before["admin"]["instance"] == uid(active))
        require(active["admin"]["stored"] == 111000 and active["api"]["unit"] == 97500)
        delays.append(active["done"] - begin)
    return {"after_start_ms": delays, "saved_after_grant_ms": put["saved"] - grant}


def grade(data):
    require(data["orders"] == 0 and len(data["stores"]) == 2)
    complete = []
    sparse = []
    possible = Counter()
    counts = Counter()
    details = []
    for shop, ordering in zip(data["stores"], (1, -1), strict=True):
        cases = shop["cases"]
        details.append(contrasts(cases))
        require(
            tuple(cases) == SEQUENCES[::ordering]
            and shop["version"]["woocommerce"] == "11.4.1"
        )
        for name, case in cases.items():
            complete.append(evaluate(case, name))
            for row in case["rows"]:
                counts.update(
                    reads=1,
                    active=int(row["api"]["active"]),
                    window=int(bool(uid(row))),
                    dates=int(bool(row["html"]["offer"]["validFrom"])),
                    observed_updates=len(row["put"]["events"]) if row["put"] else 0,
                )
        for name, selected in PARTIAL.values():
            case = cases[name]
            sparse.append(evaluate(case, name, selected))
            rows = {r["name"]: r for r in case["rows"]}
            target = TARGETS[name]
            labels = episodes(case, name)
            if rows[target]["done"] > rows[selected[-1]]["done"]:
                possible["none"] += 1
            elif any(
                labels[k] == labels[target] and rows[k]["cart"]["values"][-1] <= 100000
                for k in selected
            ):
                possible["reachable"] += 1
            else:
                possible["elapsed"] += 1
    return {
        "counts": dict(counts),
        "timing": details,
        "complete": histogram(complete),
        "partial": histogram(sparse),
        "opportunity": dict(possible),
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        result = measure()
        grade(result)
        REPORT.write_bytes(lab.clock.compact(result) + b"\n")
    print(json.dumps(grade(json.loads(REPORT.read_bytes())), indent=2))
