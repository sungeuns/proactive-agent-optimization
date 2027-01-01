"""Read anonymous REST responses from an isolated, real WooCommerce installation."""

import json
import re
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import catch_ledger_woo as ledger

ROOT, need, digest, exact = ledger.ROOT, ledger.need, ledger.digest, ledger.exact
PLUGIN = ROOT / "tools/offerwatch_catch_beacon_woo.php"
FIXTURE = Path(__file__).with_suffix(".php")
PLAN = ROOT / "research/catch-beacon-woo-plan.ko.md"
FILE = ROOT / "results/measured/catch-beacon-woo.json"
SCOPE = {"store": "demo", "channel": "web", "currency": "KRW", "sku": "OW-LEDGER-01"}
shop = ledger.shop


def worker():
    raw = ledger.fixture.replace(
        ledger.worker(),
        b"['edit','read']",
        b"['edit','head','offer','post','query','publish','guest','scope','off','expired','extra','unrelated','private','clear','block','enable','out','back','denied','cheaper','normal']",
    )
    return ledger.fixture.replace(
        raw,
        b"$data = ow_l_run($op);",
        b"require $lab.'/beacon.php'; $data = ow_b_run($op);",
    )


def now():
    return time.time_ns() // 1000000


class Store(ledger.Store):
    def __init__(self, site, stack):
        shop.woo._check(site)
        folder = site.site / "wp-content/mu-plugins"
        folder.mkdir(exist_ok=True)
        need(folder.resolve() == folder)
        for filename, src in (
            (folder / PLUGIN.name, PLUGIN),
            (site.root / "beacon.php", FIXTURE),
        ):
            with filename.open("xb") as out:
                out.write(src.read_bytes())
            need(filename.read_bytes() == src.read_bytes())
        super().__init__(site, stack)
        self.deadline = now() + 600000

    def edit(self, event):
        need(event in ledger.CALENDAR)
        campaign, fresh, code, *terms = event
        (self.lab / "ledger-local.json").write_bytes(
            ledger.encode([fresh, "ow-ledger-" + code, *terms, campaign])
        )
        return self._call("edit")

    def commit(self, end_ms=None):
        deadline = self.deadline if end_ms is None else end_ms
        need(type(deadline) is int and deadline > now())
        (self.lab / "beacon-expiry").write_text(str(deadline))
        value = self._call("publish")
        need(type(value) is int and value > 0)
        return value

    def publish(self, event, end_ms=None):
        self.edit(event)
        return self.commit(end_ms)

    def read(self, kind):
        need(kind in ("head", "offer"))
        result = self._call(kind)
        need(result["status"] == 200 and "no-store" in result["cache"])
        return result["data"]

    def cart(self, qty, code):
        need(
            type(qty) is int
            and qty in ledger.QUANTITIES
            and re.fullmatch("ow-ledger-[a-z]", code)
        )
        return self._call(f"cart {qty} {code}")


@contextmanager
def store():
    with TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
        path = Path(tmp) / "beacon-worker.php"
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
        "plugin": digest(PLUGIN.read_bytes()),
        "lab": digest(FIXTURE.read_bytes()),
        "runner": digest(Path(__file__).read_bytes()),
        "worker": digest(worker()),
        "plan": digest(PLAN.read_bytes()),
        "ledger": ledger.sources(),
    }


DENIALS = ("scope", "off", "extra", "expired", "guest")
CHANGES = ("out", "back", "block", "enable", "cheaper", "normal")
CACHE = "private, no-store, max-age=0, must-revalidate"


def measure():
    def pair():
        return [site._call("head"), site._call("offer")]

    rows = []
    hashes = sources()
    with store() as site:
        for event in ledger.CALENDAR:
            saved = site.edit(event)
            gap = pair()
            revision = site.commit()
            polls = [pair() for _ in range(5)]
            coupon = polls[0][1]["data"]
            carts = []
            if coupon["active"]:
                carts = list(
                    site.jobs.map(
                        lambda q, code=coupon["code"]: site.cart(q, code),
                        ledger.QUANTITIES,
                    )
                )
            rows.append(
                {
                    "at": saved["at"],
                    "gap": gap,
                    "revision": revision,
                    "polls": polls,
                    "carts": carts,
                }
            )
        checks = {op: site._call(op) for op in (*DENIALS, "post", "query", "unrelated")}
        checks["unchanged"] = pair()
        need(site._call("private") is True)
        checks["private"] = pair()
        checks["denied"] = site._call("denied")
        need(site._call("clear") is True)
        checks["restored"] = pair()
        for op in CHANGES:
            need(site._call(op) is True)
            checks[op] = [pair(), site.commit(), pair()]
        until = now() + 1500
        checks["timeout"] = [until, site.commit(until), pair()]
        time.sleep(max(0, until - now() + 10) / 1000)
        checks["late"] = pair()
    return {
        "versions": site.versions,
        "before": site.before,
        "after": site.after,
        "deadline": site.deadline,
        "rows": rows,
        "checks": checks,
        "sources": hashes,
    }


def expected(revision, event, deadline):
    campaign, _, code, kind, amount, minimum, limit, fee, public = event
    info = SCOPE | {"revision": revision, "active": public}
    if public:
        info.update(
            stock=True,
            unit=120000,
            campaign=campaign,
            code="ow-ledger-" + code,
            kind=kind,
            amount=amount,
            minimum=minimum,
            limit=limit,
            fee=fee,
            end_ms=deadline,
        )
    return info


def check_pair(pair, status, offer, stamp):
    head = {k: offer[k] for k in (*SCOPE, "revision")} if status == 200 else None
    for reply, data in zip(pair, (head, offer), strict=True):
        data = data if status == 200 else {"active": False}
        need(type(reply["start"]) is type(reply["end"]) is int)
        need(stamp <= reply["start"] <= reply["end"])
        stamp = reply["end"]
        exact(
            reply,
            {
                "start": reply["start"],
                "end": stamp,
                "status": status,
                "cache": CACHE,
                "bytes": len(ledger.encode(data)),
                "data": data,
            },
        )
        if status == 200 and offer["active"]:
            need(stamp < offer["end_ms"])
    return stamp


def check_controls(checks, latest, stamp):
    exact(
        sorted(checks),
        sorted(
            (
                *DENIALS,
                *CHANGES,
                "post",
                "query",
                "unrelated",
                "unchanged",
                "private",
                "denied",
                "restored",
                "timeout",
                "late",
            )
        ),
    )
    for op in (*DENIALS, "denied"):
        need(checks[op] is False)
    need(checks["unrelated"] is True)
    post = checks["post"]
    need(post["status"] == 404 and stamp <= post["start"] <= post["end"])
    q = checks["query"]
    need(
        post["end"] <= q["start"] <= q["end"]
        and q["status"] == 409
        and q["cache"] == CACHE
    )
    exact(q["data"], {"active": False})
    for op in ("unchanged", "private", "restored"):
        stamp = check_pair(checks[op], 409 if op == "private" else 200, latest, stamp)
    current = latest
    for op in CHANGES:
        gap, n, fresh = checks[op]
        stamp = check_pair(gap, 200 if op == "enable" else 409, current, stamp)
        exact(n, current["revision"] + 1)
        current = latest | {
            "revision": n,
            "stock": op != "out",
            "unit": 119000 if op == "cheaper" else 120000,
        }
        if op == "block":
            current = SCOPE | {"revision": n, "active": False}
        stamp = check_pair(fresh, 200, current, stamp)
    end, n, last = checks["timeout"]
    exact(n, current["revision"] + 1)
    need(type(end) is int and stamp < end < latest["end_ms"])
    stamp = check_pair(last, 200, latest | {"revision": n, "end_ms": end}, stamp)
    check_pair(checks["late"], 409, None, max(end, stamp))


def analyze(doc):
    exact(doc["sources"], sources())
    exact(doc["before"], doc["after"])
    need(doc["after"]["orders"] == 0 and doc["versions"]["timezone"] == "Asia/Seoul")
    deadline = doc["deadline"]
    need(type(deadline) is int and len(str(deadline)) == 13)
    gap_counts = {
        "unpublished": 0,
        "hold": 0,
        "dormant": 0,
        "campaign_only": 0,
        "repeat": 0,
    }
    changes = 0
    mismatches = recovered = held = 0
    carts = 0
    ok = 0
    stamp = 0
    previous = None
    for i, (event, row) in enumerate(zip(ledger.CALENDAR, doc["rows"], strict=True), 1):
        offer = expected(i, event, deadline)
        exact(row["revision"], i)
        need(type(row["at"]) is int and stamp <= row["at"] < deadline)
        if previous is None:
            status, case = 404, "unpublished"
        else:
            # Woo cannot observe a change of a merchant's separate campaign key.
            differs = previous | {"revision": i} != offer
            changes += int(differs)
            if not previous["active"]:
                status, case = 200, "dormant"
            elif not differs:
                status, case = 200, "repeat"
            elif previous | {"revision": i, "campaign": event[0]} == offer:
                status, case = 200, "campaign_only"
            else:
                status, case = 409, "hold"
        gap_counts[case] += 1
        stamp = check_pair(row["gap"], status, previous, row["at"])
        need(len(row["polls"]) == 5)
        for pair in row["polls"]:
            stamp = check_pair(pair, 200, offer, stamp)
        head, body = (reply["data"] for reply in row["polls"][0])
        if previous and previous["revision"] != head["revision"]:
            mismatches += 1
            held += int(previous | head != previous)
            recovered += int(body | head == body == offer)
        previous = body
        start = stamp
        for qty, cart in zip(
            ledger.QUANTITIES if offer["active"] else (), row["carts"], strict=True
        ):
            need(type(cart["start"]) is type(cart["end"]) is int)
            need(start <= cart["start"] <= cart["end"] < deadline)
            stamp = max(stamp, cart["end"])
            exact(
                cart,
                ledger.price(event, qty)
                | {
                    "qty": qty,
                    "code": offer["code"],
                    "start": cart["start"],
                    "end": cart["end"],
                },
            )
            carts += 1
            ok += int(cart["ok"])
    check_controls(doc["checks"], previous, stamp)
    traffic = {}
    for n in (1, 5):
        full = small = refresh = 0
        for row in doc["rows"]:
            for head, body in row["polls"][:n]:
                full += body["bytes"]
                small += head["bytes"]
            refresh += row["polls"][0][1]["bytes"]
        traffic[str(n)] = {
            "full_bytes": full,
            "full_reads": n * i,
            "head_bytes": small,
            "refresh_bytes": small + refresh,
            "refresh_reads": (n + 1) * i,
        }
    return {
        "revisions": i,
        "gap": gap_counts,
        "carts": carts,
        "accepted": ok,
        "traffic": traffic,
        "old_cache": {
            "comparisons": i - 1,
            "wrong_terms": changes,
            "revision_mismatches": mismatches,
            "held_only": held,
            "recovered": recovered,
        },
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
            with FILE.open("xb") as out:
                out.write(ledger.encode(doc) + b"\n")
        else:
            prior = json.loads(FILE.read_bytes())
            exact(doc["versions"], prior["versions"])
            exact(doc["summary"], verify(prior))
    else:
        doc = json.loads(FILE.read_bytes())
    print(json.dumps(verify(doc)))


if __name__ == "__main__":
    main()
