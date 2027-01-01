"""Offline cache-key experiment. No HTTP server, checkouts, or notifications."""

import argparse
import json
from dataclasses import dataclass, replace
from pathlib import Path

from tools.notice_changes import tag
from tools.sale_times import parse_time
from tools.woo_watch import load

from .woo.personal_reader import decode, estimate, markup, profiles

REPORT = Path(__file__).resolve().parents[1] / "results/meaningful-etag.json"
SOURCE = REPORT.with_name("woo-personal.json")
FIELDS = ("price", "schedule", "stock", "identity", "shipping", "coupon")
KEYS = (*FIELDS, "body")
POLICIES = ("check_selected", "check_all", "trust_304", "stop_304")


@dataclass(frozen=True)
class Notice:
    price: int
    schedule: tuple
    stock: bool
    identity: tuple
    shipping: object
    coupon: int
    recorded_body: str | None = None
    decoration: str = ""

    def validator(self, key):
        # Compare hypothetical representations. Only "body" covers the full page.
        if key == "body":
            return tag(self.recorded_body or json.dumps(vars(self), sort_keys=True))
        values = [getattr(self, k) for k in FIELDS[: FIELDS.index(key) + 1]]
        return tag(json.dumps(values, sort_keys=True, separators=(",", ":")))


@dataclass(frozen=True)
class Buyer:
    name: str
    limit: int
    prior: int | None
    current: int | None
    actual: int | None
    revoked: str | None = None


@dataclass(frozen=True)
class Transition:
    label: str
    before: Notice
    after: Notice
    changed: bool
    buyers: tuple = ()


def fits(amount, limit):
    return amount is not None and amount <= limit


def decide(person, unchanged, policy):
    """Return proposed amount and number of hypothetical private checks."""
    if policy not in POLICIES:
        raise ValueError("Unknown policy")
    predicted = person.prior if unchanged else person.current
    if unchanged and policy == "stop_304":
        return None, 0
    if unchanged and policy == "trust_304":
        # Broken control. Reuses the original approval and public estimate.
        return (predicted if fits(predicted, person.limit) else None), 0
    if person.revoked == "before" or (
        policy != "check_all" and not fits(predicted, person.limit)
    ):
        return None, 0
    if person.revoked == "later" or not fits(person.actual, person.limit):
        return None, 1
    return person.actual, 1


def classify(person, proposal):
    eligible = person.revoked is None and fits(person.actual, person.limit)
    if not eligible:
        return "quiet" if proposal is None else "false_positive"
    if proposal is None:
        return "miss"
    return "correct" if proposal == person.actual else "wrong_amount"


def score(transitions):
    result = {}
    for key in KEYS:
        changed = []
        missed = []
        extra = []
        fields = (
            "correct",
            "miss",
            "wrong_amount",
            "false_positive",
            "quiet",
            "revoked_proposals",
            "private_checks",
        )
        outcomes = {p: dict.fromkeys(fields, 0) for p in POLICIES}
        for event in transitions:
            unchanged = event.before.validator(key) == event.after.validator(key)
            if not unchanged:
                changed.append(event.label)
                if not event.changed:
                    extra.append(event.label)
            elif event.changed:
                missed.append(event.label)
            for policy, stats in outcomes.items():
                for buyer in event.buyers:
                    amount, checks = decide(buyer, unchanged, policy)
                    stats[classify(buyer, amount)] += 1
                    stats["private_checks"] += checks
                    stats["revoked_proposals"] += int(
                        amount is not None and buyer.revoked is not None
                    )
        result[key] = {
            "invalidated": changed,
            "hidden_changes": missed,
            "irrelevant_invalidations": extra,
            "simulated": outcomes,
        }
    return result


def observed(row):
    """Use parsed public reads and independent WooCommerce totals from arm F."""
    case, method = row["spec"]
    if method != "current_data":
        raise ValueError("Expected current_data")
    public = [
        row["prime"]["public"],
        row["reviewed"]["reads"]["public"],
        row["decision"]["reads"]["public"],
    ]
    notices = []
    prior = None
    for r, publication in zip(public, row["history"], strict=True):
        view = publication["view"]
        body = markup(view, True)
        digest = tag(body)
        status = 304 if digest == prior else 200
        if (r["prior"], r["tag"], r["status"], r["bytes"], r["view"]) != (
            prior,
            digest,
            status,
            0 if status == 304 else len(body.encode()),
            decode(body, True),
        ):
            raise ValueError("Invalid public read")
        terms = r["view"]["terms"]
        start = int(parse_time(r["view"]["when"]).timestamp()) * 1000
        notices.append(
            Notice(
                terms["price"],
                (start,),
                terms["stock"],
                (terms["sku"],),
                terms["zones"],
                0,
                body,
            )
        )
        prior = digest
    first, review, final = notices
    old = public[1]["view"]["terms"]
    new = public[2]["view"]["terms"]
    buyers = []
    for k, profile in profiles(case == "sparse").items():
        country, code, limit = profile
        total = row["oracle"][country + "." + code]["cart"]["total"]
        revoked = {"P13": "before", "P14": "later"}.get(k)
        if row["screens"][k]["total"] != total or (
            row["audit"][k][0] == "revoked"
        ) != bool(revoked):
            raise ValueError("Inconsistent checkout or authorization")
        buyers.append(
            Buyer(
                k, limit, estimate(old, profile), estimate(new, profile), total, revoked
            )
        )
    # Hold the actual decision time fixed for the shipping replay. Do not invent
    # screen times or checkout latency after a hypothetical missed clock change.
    if (
        first.schedule[0] - review.schedule[0] != 4000
        or final.schedule != review.schedule
        or row["reviewed"]["due"] != review.schedule[0] + 150
    ):
        raise ValueError("Inconsistent sale clock")
    end = row["history"][-1]["saved"]["end"] * 1000
    observations = {
        "case": case,
        "statuses": [r["status"] for r in public],
        "confirmed": sum(s["score"]["confirmed"] for s in row["screens"].values()),
        "eligible": sum(s["eligible"] for s in row["screens"].values()),
        "private_checks": len(row["applied"]),
        "remaining_ms": end - row["reviewed"]["due"],
        "advance_ms": first.schedule[0] - review.schedule[0],
    }
    return observations, [
        Transition(case + "_start", first, review, True),
        Transition(case + "_final", review, final, case == "flip", tuple(buyers)),
    ]


IDENTITY = ("market-a", "watch-7", "blue")
AT = 2000
BASE = Notice(72000, (1000, 3000), True, IDENTITY, 3900, 4000)
LIMITS = (67999, 68000, 71899, 71900, 72000, 75900, 90000)


def advertised(n):
    if not (n.stock and n.identity == IDENTITY and n.schedule[0] <= AT < n.schedule[1]):
        return None
    return n.price + n.shipping - n.coupon


def stress_cases():
    # Expected final amounts are specified separately from the public estimator.
    # Some private conditions are intentionally absent from BOTH public pages.
    base = BASE
    cases = (
        ("steady", base, base, 71900, False),
        ("copy", base, replace(base, decoration="editorial"), 71900, False),
        ("private_credit", base, base, 68000, False),
        ("private_fee", base, base, 75900, False),
        ("private_unavailable", base, base, None, False),
        ("price_cut", replace(base, price=80000), base, 71900, True),
        ("price_rise", base, replace(base, price=80000), 79900, True),
        ("start_earlier", replace(base, schedule=(2500, 3000)), base, 71900, True),
        ("end_extended", replace(base, schedule=(1000, 2000)), base, 71900, True),
        ("end_reached", base, replace(base, schedule=(1000, 2000)), None, True),
        ("restocked", replace(base, stock=False), base, 71900, True),
        ("sold_out", base, replace(base, stock=False), None, True),
        (
            "sku_corrected",
            replace(base, identity=("market-a", "watch-8", "blue")),
            base,
            71900,
            True,
        ),
        (
            "other_seller",
            base,
            replace(base, identity=("market-b", "watch-7", "blue")),
            None,
            True,
        ),
        (
            "other_variant",
            base,
            replace(base, identity=("market-a", "watch-7", "red")),
            None,
            True,
        ),
        ("delivery_free", base, replace(base, shipping=0), 68000, True),
        ("delivery_rise", base, replace(base, shipping=7900), 75900, True),
        ("coupon_added", replace(base, coupon=0), base, 71900, True),
        ("coupon_removed", base, replace(base, coupon=0), 75900, True),
    )
    transitions = []
    for label, before, after, amount, changed in cases:
        people = [(str(limit), limit, None) for limit in LIMITS]
        people.extend([("withdrawn", 90000, "before"), ("inflight", 90000, "later")])
        buyers = tuple(
            Buyer(k, limit, advertised(before), advertised(after), amount, revoked)
            for k, limit, revoked in people
        )
        transitions.append(Transition(label, before, after, changed, buyers))
    return transitions


def run():
    records, transitions = [], []
    for row in load(SOURCE)["trials"]:
        if row["spec"][1] == "current_data":
            readings, events = observed(row)
            records.append(readings)
            transitions.extend(events)
    if [r["case"] for r in records] != ["stable", "flip", "sparse"]:
        raise ValueError("Expected three trial conditions")
    stress = stress_cases()
    return {
        "source": SOURCE.name,
        "recorded": records,
        "cumulative_key_fields": list(FIELDS),
        "simulated_remaining_ms_if_unrevised": [
            r["remaining_ms"] - r["advance_ms"] for r in records
        ],
        "replay": score(transitions),
        "synthetic": {
            "limits": list(LIMITS),
            "transitions": len(stress),
            "by_key": score(stress),
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    result = run()
    encoded = json.dumps(result, indent=2) + "\n"
    if parser.parse_args().check:
        if REPORT.read_text(encoding="utf8") != encoded:
            raise SystemExit("Cache replay differs from the saved evidence")
    else:
        REPORT.write_text(encoded, encoding="utf8")
    print(
        "Replayed 3 recorded conditions and",
        result["synthetic"]["transitions"],
        "synthetic changes.",
    )
