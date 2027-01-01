"""One trusted collector with private grants. No cache or page distribution."""

import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import lantern_circle as gate

from . import lantern_flare_run as store
from .lantern_flare_repeat_run import foil
from .lantern_flare_run import b, d, e, millis, prior, r, require, s

dependencies = store.sources
MODES = tuple(fmt + "_" + p for p in gate.POLICIES for fmt in ("html", "json"))
CASES = {
    "direct": "F",
    "same": "CCF",
    "scope": "DCF",
    "near": "NF",
    "both": "DNF",
    "none": "CDN",
    "revoke": "NF",
    "repeat": "FF",
}
A = s.CATALOG
RULES = {"C": (A, 2), "D": (A[:-1], 2), "N": ((51,) + A[2:], 0), "F": (A, 0)}


def sources():
    return dependencies() | {
        p: e.sha(p)
        for p in (
            "tools/lantern_circle.py",
            "optional/lantern_circle_run.py",
            "optional/lantern_flare_repeat_run.py",
            "research/lantern-circle-plan.ko.md",
        )
    }


def trial(ask, client, ids, pages, displays, seen, i, kind, folder):
    before = s.control(ask, client, "create", limit=2, members=A, seconds=120)
    code = before["code"]
    start = millis()
    people = {}
    target = f"w{(37 * i + 19) % 100:02}"
    for j in range(100):
        rank = (j - int(target[1:])) % 100
        ceiling = (
            297700
            if not rank
            else 302700
            if rank < 10
            else 297699
            if rank < 40
            else 296000
        )
        offset = 7 * j % 20
        people[f"w{j:02}"] = s.watches(
            ids, start, s.DESC[offset:] + s.DESC[:offset], ceiling
        )
    last_offer = {}
    order = MODES[i:] + MODES[:i]
    source = before
    rejected = set()

    def phase(key, registration):
        fmt, policy = key.split("_")
        page = pages[1 if fmt == "html" else 2]
        rec = {"start": millis(), "calls": [], "candidate": None}
        entry = rec["read"] = r.read(client, page)
        offer = b.t.parse(page.body(*s.raw(entry, page)), fmt)
        require(
            offer["code"] == code
            and offer["end"] == before["end"]
            and offer["items"] == b.t.terms(source, fmt)["items"],
            "Wrong binding",
        )
        amount = gate.floor(offer)
        path = Path(folder) / f"{key}.db"
        at = millis()
        with closing(sqlite3.connect(path)) as db:
            if registration:
                gate.register(
                    db,
                    "tea",
                    policy,
                    [(slot, opts[0].ceiling) for slot, opts in people.items()],
                    first=amount,
                    at=at,
                    until=offer["end"] * 1000,
                )
                hits, slots = 0, tuple(people)
            else:
                for slot in rejected:
                    gate.revoke(db, "tea", slot)
                hits, slots = gate.select(
                    db,
                    "tea",
                    amount=amount,
                    changed=offer != last_offer[key],
                    at=at,
                    permitted=lambda slot: slot not in rejected,
                    accept=lambda slot, n: people[slot][0].ceiling >= n,
                )
        last_offer[key] = offer
        rec.update(count=hits, price=amount, at=at)

        def job(slot):
            opts = people[slot]
            owner = b.Grant(
                d.agent.Plan(page, opts, fmt == "json", 1),
                fmt,
                "first",
                3 if policy == "all" else 1,
            )
            checks = []
            reads = 0

            def consent(grant):
                require(
                    grant is owner and slot not in rejected, "Unexpected private call"
                )
                checks.append(millis())
                return True

            def fetch(route):
                nonlocal reads
                require(route == page.path() and reads < 2, "Wrong page")
                reads += 1
                if reads == 1:
                    require(0 <= millis() - entry["start"] < 5000, "Stale processing")
                    return s.raw(entry, page)
                rec["fresh"] = r.read(client, page)
                return s.raw(rec["fresh"], page)

            def quote(lines, c):
                require(
                    slot == target
                    and lines == s.lines(ids, 51, 52)
                    and c == code.lower()
                    and "cart" not in rec,
                    "Wrong eligibility",
                )
                result, rec["cart"] = d.guest(client, seen, lines, opts, source)
                return result

            cfg = {"clock": millis, "permitted": consent, "fetch": fetch}
            with closing(sqlite3.connect(Path(folder) / f"{key}-{slot}.db")) as db:
                if registration:
                    b.enroll(db, owner, **cfg)
                    status = "enrolled"
                else:
                    status, out = b.wake(db, owner, read_cart=quote, **cfg)
                    if out is not None:
                        require(
                            slot not in rejected and rec["candidate"] is None,
                            "Ambiguous recipient",
                        )
                        rec["candidate"] = out
                        count = client.count
                        again = b.wake(db, owner, read_cart=quote, **cfg)
                        require(
                            again == ("spent", None) and count == client.count,
                            "Double work",
                        )
                        with closing(sqlite3.connect(path)) as index:
                            gate.revoke(index, "tea", slot)
            rec["calls"].append([slot, status, reads, checks])

        for slot in slots:
            job(slot)
        rec["finish"] = millis()
        return rec

    rounds = []
    for step, mark in enumerate("C" + CASES[kind]):
        if step:
            members, limit = RULES[mark]
            source = s.control(
                ask, client, "edit", limit=limit, code=code, members=members
            )
        if kind == "revoke" and step == 2:
            rejected.add(target)
        pair = (51, 53 if mark == "N" else 52)
        probe = d.guest(client, seen, s.lines(ids, *pair), people[target], source)[1]
        arms = {k: phase(k, not step) for k in order}
        row = {
            "edit": source if step else None,
            "probe": probe,
            "arms": arms,
            "lanes": None,
            "closed": None,
        }
        decisions = {k: arms[k]["candidate"] for k in MODES}
        if any(decisions.values()):

            def closed(row=row):
                row["closed"] = millis()

            with patch.object(prior, "MODES", MODES):
                row["lanes"] = prior.show(displays, decisions, source, closed)
        row["finish"] = millis()
        rounds.append(row)
    drop = s.control(ask, client, "drop")
    require(drop["finish"] < before["end"] * 1000, "Expired trial")
    print(
        kind,
        millis() - start,
        [key for key in MODES if any(z["arms"][key]["candidate"] for z in rounds)],
        flush=True,
    )
    return {
        "kind": kind,
        "before": before,
        "start": start,
        "rounds": rounds,
        "drop": drop,
    }


def measure():
    def temporary(*args, **kwargs):
        kwargs.setdefault("dir", s.lab.lab.ROOT / "artifacts")
        return TemporaryDirectory(*args, **kwargs)

    with (
        patch.object(store, "TemporaryDirectory", temporary),
        patch.object(store, "sources", sources),
        patch.object(store, "router", s.router),
        patch.object(store, "command", lambda *_: "Circle"),
        patch.object(store, "MODES", MODES),
        patch.object(store, "CASES", CASES),
        patch.object(store, "trial", trial),
        patch.object(d, "check_foil", foil),
    ):
        return dict(store.measure(), writer="circle")


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())
