"""Replay a separate retail calendar against fresh, anonymous WooCommerce carts."""

import json
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import catch_detour_shop as fixture
from .lantern_latch_pulse_http import ROOT, digest, need

shop = fixture.shop
PLAN = ROOT / "research/catch-ledger-woo-plan.ko.md"
FILE = ROOT / "results/measured/catch-ledger-woo.json"
PHP = Path(__file__).with_suffix(".php")
BUDGETS = (95000, 100000, 110000)
QUANTITIES = (1, 2, 3, 4)

# Fixed truth from the merchant, not inferred from the coupon table.
# Campaign, create object, code, action, amount, minimum, quantity limit, fee, live.
CALENDAR = (
    ("R1", True, "a", "fixed_product", 25000, 0, 0, 4000, True),
    ("R1", False, "b", "fixed_product", 25000, 0, 0, 4000, True),
    ("R1", True, "c", "fixed_product", 25000, 0, 0, 4000, True),
    ("R1", False, "c", "fixed_product", 25000, 0, 0, 4000, False),
    ("R1", False, "c", "fixed_product", 25000, 0, 0, 4000, True),
    ("R2", False, "c", "fixed_product", 25000, 0, 0, 4000, True),
    ("R2", False, "c", "fixed_product", 25000, 0, 0, 7000, True),
    ("R2", False, "c", "fixed_product", 25000, 0, 0, 1000, True),
    ("R2", False, "c", "fixed_product", 25500, 0, 0, 1000, True),
    ("R2", False, "c", "fixed_product", 26000, 0, 0, 1000, True),
    ("R2", False, "c", "fixed_product", 27000, 0, 1, 1000, True),
    ("R2", False, "c", "fixed_cart", 27000, 0, 0, 1000, True),
    ("R3", True, "d", "fixed_cart", 27000, 0, 0, 1000, True),
    ("R3", False, "d", "fixed_product", 27000, 0, 0, 1000, True),
    ("R3", False, "d", "fixed_product", 27000, 130000, 0, 1000, True),
    ("R3", False, "d", "fixed_product", 29000, 130000, 2, 1000, True),
    ("R3", False, "d", "fixed_product", 29000, 130000, 0, 1000, True),
    ("R3", False, "d", "fixed_product", 29000, 0, 0, 1000, True),
    ("R1", False, "d", "percent", 20, 0, 0, 4000, True),
    ("R4", False, "d", "percent", 20, 0, 0, 4000, True),
    ("R4", False, "d", "percent", 25, 250000, 0, 4000, True),
    ("R4", True, "e", "percent", 25, 0, 0, 4000, True),
    ("R4", False, "e", "percent", 25, 0, 0, 1000, True),
    ("R4", False, "e", "percent", 25, 0, 0, 1000, True),
    ("R5", False, "e", "percent", 25, 0, 0, 1000, True),
    ("R5", False, "e", "percent", 25, 0, 0, 1000, False),
    ("R5", False, "e", "percent", 25, 0, 0, 1000, True),
    ("R6", True, "f", "fixed_product", 30000, 0, 0, 1000, True),
    ("R6", False, "f", "fixed_product", 31000, 0, 0, 1000, True),
    ("R6", False, "f", "fixed_product", 31000, 0, 0, 1000, True),
)


def encode(x):
    return json.dumps(
        x, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def exact(x, y):
    need(encode(x) == encode(y))


def worker():
    raw = fixture.replace(
        fixture.WORKER,
        b"!in_array($op, ['95000 4000', '95000 7000', '98000 4000', 'export', 'quote', 'products'],true)",
        rb"(!in_array($op,['edit','read'],true) && !preg_match('/^cart [1-4] ow-ledger-[a-z]$/D',$op))",
    )
    start = raw.index(b"if ($op === 'export') {")
    end = raw.index(b"exit(0);", start)
    return (
        raw[:start]
        + rb"""require $lab.'/ledger.php';
            $data = ow_l_run($op);
            if (ob_get_clean() !== '') throw new RuntimeException();
            fwrite(STDOUT,json_encode($data,JSON_THROW_ON_ERROR)."\n");
            """
        + raw[end:]
    )


class Store(shop.Shop):
    def __init__(self, site, stack):
        self.lab = site.root
        with (site.root / "ledger.php").open("xb") as f:
            f.write(PHP.read_bytes())
        super().__init__(site, stack)

    def snapshot(self, plan):
        key, fresh, code, *terms = plan
        (self.lab / "ledger-local.json").write_bytes(
            encode([fresh, "ow-ledger-" + code, *terms, key])
        )
        saved = self._call("edit")
        coupon = self._call("read")
        calls = [f"cart {n} {coupon['code']}" for n in QUANTITIES]
        carts = list(self.jobs.map(self._call, calls))
        return {"saved": saved, "coupon": coupon, "carts": carts}


@contextmanager
def store():
    with TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
        path = Path(tmp) / "ledger-worker.php"
        path.write_bytes(worker())
        with (
            patch.object(shop, "PHP", path),
            patch.object(shop, "Shop", Store),
            patch.object(shop, "COUNT", 3),
            shop.store() as site,
        ):
            yield site


def sources():
    return {
        "python": digest(Path(__file__).read_bytes()),
        "php": digest(PHP.read_bytes()),
        "plan": digest(PLAN.read_bytes()),
        "worker": digest(worker()),
        "base": shop.sources(),
        "fixture": digest(Path(fixture.__file__).read_bytes()),
        "seed": digest(Path(shop.prior.__file__).read_bytes()),
        "calendar": digest(encode(CALENDAR)),
    }


def measure():
    hashes = sources()
    with store() as site:
        rows = [site.snapshot(entry) for entry in CALENDAR]
    return {
        "versions": site.versions,
        "before": site.before,
        "after": site.after,
        "rows": rows,
        "sources": hashes,
    }


def price(entry, qty):
    _, _, _, kind, amount, minimum, limit, fee, public = entry
    eligible = public and 120000 * qty >= minimum
    off = 0
    if eligible:
        if kind == "percent":
            off = 1200 * qty * amount
        elif kind == "fixed_product":
            off = amount * min(qty, limit or qty)
        else:
            need(kind == "fixed_cart")
            off = amount
    return {
        "ok": eligible,
        "plain": 120000 * qty + fee,
        "fee": fee,
        "discount": off,
        "total": 120000 * qty + fee - off,
    }


def validate(doc):
    exact(doc["sources"], sources())
    exact(doc["before"], doc["after"])
    need(doc["before"]["orders"] == 0 and doc["versions"]["timezone"] == "Asia/Seoul")
    seen = set()
    prior = 0
    end = 0
    for event, row in zip(CALENDAR, doc["rows"], strict=True):
        key, fresh, code, kind, amount, minimum, limit, fee, public = event
        c = row["coupon"]
        id_ = row["saved"]["id"]
        need(type(id_) is int and id_ > 0)
        need(id_ not in seen if fresh else id_ == prior)
        prior = id_
        seen.add(id_)
        need(end <= row["saved"]["at"] <= c["at"])
        exact(
            c,
            {
                "id": id_,
                "code": "ow-ledger-" + code,
                "kind": kind,
                "amount": amount,
                "minimum": minimum,
                "limit": limit,
                "fee": fee,
                "public": public,
                "campaign": key,
                "at": c["at"],
            },
        )
        for qty, cart in zip(QUANTITIES, row["carts"], strict=True):
            need(c["at"] <= cart["start"] <= cart["end"])
            expected = price(event, qty)
            expected.update(
                {
                    "qty": qty,
                    "code": c["code"],
                    "start": cart["start"],
                    "end": cart["end"],
                }
            )
            exact(cart, expected)
            end = max(end, cart["end"])


INTENTS = ("campaign", "saving")
POLICIES = ("code", "id", "campaign", "reentry", "previous", "saving", "union")
PROBES = ("all", "campaign", "amount", "rules", "local", "lag")
KEYS = ("campaign", "public", "amount", "kind", "limit", "minimum", "fee")


# Each arm receives the same quote when it chooses to inspect. A quote under a
# superseded board is held instead of borrowing the new price or identity.
def labels(intent, qty, cap):
    eligible = {}
    money = {}
    for pos, event in enumerate(CALENDAR):
        cart = price(event, qty)
        if cart["ok"] and cart["total"] <= cap:
            eligible.setdefault(event[0], pos)
            money[pos] = cart["total"]
    if intent == "campaign":
        return set(eligible.values())
    need(intent == "saving")
    out = []
    for i, total in money.items():
        if not out or money[out[-1]] - total >= qty * 1000:
            out.append(i)
    return set(out)


def estimate(c, qty):
    spend = qty * 120000
    if not c["public"] or spend < c["minimum"]:
        return None
    units = min(qty, c["limit"]) if c["limit"] else qty
    if c["kind"] == "fixed_product":
        reduction = c["amount"] * units
    elif c["kind"] == "fixed_cart":
        reduction = c["amount"]
    else:
        need(c["kind"] == "percent" and not c["limit"])
        reduction = spend * c["amount"] // 100
    return spend - reduction + c["fee"]


def run(rows, qty, cap, policy, probe="all"):
    need(policy in POLICIES and probe in PROBES)
    need(probe == "all" or policy in INTENTS)
    selected = set()
    known = set()
    last = previous = prior = None
    inside = False
    calls = 0
    for i, row in enumerate(rows):
        public = rows[i - 1]["coupon"] if probe == "lag" and i else row["coupon"]
        fields = 1 if probe == "campaign" else 3 if probe == "amount" else len(KEYS)
        # Publication/draft is observable in all these feeds.
        signature = (public["public"], *(public[k] for k in KEYS[:fields]))
        changed = signature != prior
        prior = signature
        if not public["public"]:
            inside = False
            continue
        if probe in ("local", "lag"):
            guess = estimate(public, qty)
            if guess is None or guess > cap:
                continue
            if policy == "campaign" and public["campaign"] in known:
                continue
            if policy == "saving" and last is not None and last - guess < qty * 1000:
                continue
        elif probe != "all" and not changed:
            continue
        calls += 1
        if probe == "lag" and any(
            public[k] != row["coupon"][k] for k in (*KEYS, "code", "id")
        ):
            continue
        cart = row["carts"][qty - 1]
        total = cart["total"]
        if not cart["ok"] or total > cap:
            inside = False
            continue
        key = public[policy] if policy in ("id", "code") else public["campaign"]
        better = last is None or last - total >= qty * 1000
        if policy == "saving":
            choose = better
        elif policy == "previous":
            choose = previous is None or total < previous
        elif policy == "reentry":
            choose = not inside
        else:
            choose = key not in known or (policy == "union" and better)
        previous = total
        inside = True
        if choose:
            selected.add(i)
            known.add(key)
            last = total
    return selected, calls


def score(rows, intent, policy, probe="all"):
    counts = {
        "target": 0,
        "hits": 0,
        "miss": 0,
        "extra": 0,
        "calls": 0,
        "correct_profiles": 0,
    }
    for q in QUANTITIES:
        for limit in BUDGETS:
            target = labels(intent, q, q * limit)
            got, calls = run(rows, q, q * limit, policy, probe)
            counts["target"] += len(target)
            counts["hits"] += len(target & got)
            counts["miss"] += len(target - got)
            counts["extra"] += len(got - target)
            counts["calls"] += calls
            counts["correct_profiles"] += int(target == got)
    return counts


def analyze(doc):
    validate(doc)
    rows = doc["rows"]
    return {
        intent: {
            "rules": {p: score(rows, intent, p) for p in POLICIES},
            "probes": {s: score(rows, intent, intent, s) for s in PROBES},
        }
        for intent in INTENTS
    }


def verify(doc):
    result = analyze(doc)
    exact(doc["summary"], result)
    return result


def main():
    args = sys.argv[1:]
    need(args in ([], ["--measure"], ["--replay"]))
    if args:
        doc = measure()
        doc["summary"] = analyze(doc)
        verify(doc)
        if args == ["--measure"]:
            with FILE.open("xb") as f:
                f.write(encode(doc) + b"\n")
        else:
            prior = json.loads(FILE.read_bytes())
            exact(prior["versions"], doc["versions"])
            exact(doc["summary"], verify(prior))
    else:
        doc = json.loads(FILE.read_bytes())
    print(json.dumps(verify(doc)))


if __name__ == "__main__":
    main()
