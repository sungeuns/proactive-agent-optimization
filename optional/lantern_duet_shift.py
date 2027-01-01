"""Partner disappearance in anonymous history, plus isolated synthetic AB/AA decisions."""

import json
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path

from examples.lantern import board
from examples.lantern import duet as demo
from tests import test_lantern_duet_cart as fixture
from tools import lantern_duet as agent
from tools import lantern_duet_cart as validator
from tools.sale_times import require, unique

from . import lantern_duet_history as history

OUT = history.OUT.parents[1] / "lantern-duet-shift.json"
PIN = "029752804117ade6ebff32a87fef26394a7a46ec8fd690ccd16458fa0aaed72b"
CHOICES = (agent.Basket((1, 1), 200000), agent.Basket((2, 0), 200000))
POLICIES = ("original", "count", "selected", "catalog", "catalog_strict")
FATES = ("detected", "missed", "unnecessary_for_membership", "retained")


def sources():
    return {
        p.name: history.h.r.w.digest(p)
        for p in (
            history.OUT,
            *(
                Path(mod.__file__)
                for mod in (
                    history,
                    board,
                    demo,
                    fixture,
                    agent,
                    validator,
                    agent.ranked,
                )
            ),
        )
    }


def membership(rows):
    """Evaluate only list membership. Price and legal applicability are unknown."""
    totals = Counter()
    blocks = {name: Counter(dict.fromkeys(FATES, 0)) for name in POLICIES}
    for row in rows:
        if not row["next"]:
            continue
        event, changed, resized, linked, _, _, same, strict, left, _ = row["next"]
        n = row["units"][0]
        if same != n:
            continue
        require(event and linked == n)
        others = row["full"] - n
        require(0 <= left <= others)
        totals.update(
            groups=1,
            with_partners=int(others > 0),
            affected=int(left > 0),
            unchanged_count_loss=int(left > 0 and not resized),
            pairs=n * others,
            lost=n * left,
        )
        decisions = {
            "original": False,
            "count": bool(resized),
            "catalog": bool(changed),
            "catalog_strict": bool(changed or strict < n),
        }
        for missing, size in ((True, n * left), (False, n * (others - left))):
            for name, hold in (decisions | {"selected": missing}).items():
                field = (
                    ("detected" if hold else "missed")
                    if missing
                    else ("unnecessary_for_membership" if hold else "retained")
                )
                blocks[name][field] += size
    for result in blocks.values():
        require(sum(result.values()) == totals["pairs"])
        require(result["detected"] + result["missed"] == totals["lost"])
    return {"cohort": dict(totals), "policies": {k: dict(v) for k, v in blocks.items()}}


def historical(doc):
    sellers = {
        s: [r for group in b["days"].values() for r in group]
        for s, b in doc["sellers"].items()
    }
    sellers["combined"] = [r for group in sellers.values() for r in group]
    report = {s: membership(rows) for s, rows in sellers.items()}
    counts = doc["summary"]["combined"]["all"]["counts"]
    matched = report["combined"]["cohort"]
    require(
        (matched["groups"], matched["pairs"], matched["lost"])
        == (counts["both_all"], counts["stable_pairs"], counts["stable_pairs_at_risk"])
    )
    return report


@dataclass(frozen=True)
class Page:
    members: str
    scope: str = "pool"
    limit: int = 0
    bad_sku: bool = False
    omitted: bool = False

    def response(self, mode):
        ids = {"A": 51, "B": 52, "C": 53}
        data = demo.audit(self.scope, self.limit, False)
        data["items"] = [
            [i, f"TEA-{i}", 104200] for i in ids.values() if i != 52 or not self.omitted
        ]
        if self.bad_sku:
            data["items"][1][1] = "TEA-99"
        data["members"] = [ids[c] for c in self.members]
        return board.snapshot(agent.render(agent.terms(data, mode), mode, public=True))


@dataclass(frozen=True)
class Scenario:
    name: str
    prior: Page
    now: Page
    later: Page | None = None
    wrong_cart: bool = False


A, AB, AC, C, ABC = map(Page, ("A", "AB", "AC", "C", "ABC"))
SAME = replace(AB, scope="same")
CASES = (
    Scenario("new_pair", A, AB),
    Scenario("unchanged", AB, AB),
    Scenario("partner_swapped_before", AB, AC),
    Scenario("partner_removed_before", AB, A),
    Scenario("new_aa", C, AC),
    Scenario("omitted_before", C, replace(AC, omitted=True)),
    Scenario("remapped_before", C, replace(AC, bad_sku=True)),
    Scenario("scope_change_only", SAME, AB),
    Scenario("new_same_only", C, SAME),
    Scenario("swapped_during", C, AB, AC),
    Scenario("removed_during", C, AB, A),
    Scenario("remapped_during", C, AB, replace(AC, bad_sku=True)),
    Scenario("omitted_during", C, AB, replace(AC, omitted=True)),
    Scenario("unrelated_during", C, ABC, AB),
    Scenario("scope_during", C, AB, SAME),
    Scenario("cap_during", C, AB, replace(AB, limit=2)),
    Scenario("unauthorized_partner_in_cart", C, AB, wrong_cart=True),
)


def run_case(case, mode):
    """Change only the fixture page during the guest call; keep the grant immutable."""
    grant = demo.request(mode, CHOICES)
    attempts = []
    pages = []
    current = case.prior

    def fetch(path):
        require(path == board.PAGE.path())
        pages.append(current)
        return current.response(mode)

    def guest(lines, code):
        nonlocal current
        require(not attempts and code == board.SALE.code.lower())
        label = {
            CHOICES[0].lines(grant.plan): "AB",
            CHOICES[1].lines(grant.plan): "AA",
        }[lines]
        attempts.append(label)
        before = current
        require(set(label) <= set(before.members))
        if case.later is not None:
            current = case.later
        if case.wrong_cart:
            lines = (lines[0], (53, "TEA-53", 1))
        return demo.quote(lines, code, before.scope, before.limit)

    options = {
        "clock": lambda: board.NOW,
        "permitted": lambda r: r == grant,
        "fetch": fetch,
    }
    with closing(sqlite3.connect(":memory:")) as db:
        agent.enroll(db, grant, **options)
        current = case.now
        status, payload = agent.wake(db, grant, read_cart=guest, **options)
        reads = len(pages)
        repeat, duplicate = agent.wake(db, grant, read_cart=guest, **options)
        require(len(pages) == reads and duplicate is None)
        require(repeat == ("spent" if status == "ready" else "closed"))
    selected = None
    if status == "ready":
        selected = attempts[0]
        require(
            payload
            == {
                "sku": "TEA-51×1 + TEA-52×1" if selected == "AB" else "TEA-51×2",
                "coupon": board.SALE.code,
                "without": 208400,
                "krw": 198400,
                "until": demo.END * 1000,
            }
        )
    else:
        require(payload is None)
    valid = (
        selected is not None
        and set(selected) <= set(current.members)
        and (selected == "AA" or current.scope == "pool")
    )
    return {
        "state": status,
        "attempt": attempts[0] if attempts else None,
        "shown": selected,
        "stale": bool(selected and not valid),
        "page_reads": reads,
        "repeat": repeat,
    }


def gather():
    doc = history.load()
    return {
        "sources": sources(),
        "license": doc["license"],
        "historical": historical(doc),
        "synthetic": {
            case.name: {mode: run_case(case, mode) for mode in agent.MODES}
            for case in CASES
        },
    }


def check(data):
    require(data == gather())
    return data


def load():
    require(history.h.r.w.digest(OUT) == PIN)
    return check(json.loads(OUT.read_bytes(), object_pairs_hook=unique))


def main():
    data = load()
    print("partner membership", data["historical"]["combined"])
    print(
        "synthetic",
        len(CASES) * len(agent.MODES),
        "stale",
        [
            (case, mode)
            for case, results in data["synthetic"].items()
            for mode, row in results.items()
            if row["stale"]
        ],
    )


if __name__ == "__main__":
    main()
