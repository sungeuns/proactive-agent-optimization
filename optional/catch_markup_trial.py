"""A/B replay over actual pilot pages, with deterministic request and inbox clocks."""

import argparse
import csv
import io
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

from experiments.storefront import OfferPage
from pilot.import_logs import FIELDS
from pilot.store import render

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/markup-trial-plan.ko.md"
OUT = ROOT / "results/markup-trial.json"
TRACE = [
    "run_id",
    "ordinal",
    "attempts",
    "read_limit",
    "requested_at_utc",
    "responded_at_utc",
    "revision",
    "visible_key",
    "surface",
]
SCRIPT = re.compile(rb'<script type="application/ld\+json">(.*?)</script>', re.DOTALL)
FIRST = datetime(2026, 12, 30, 12, tzinfo=UTC)
LIMIT = 700_000
END = 3_000_000
RESPONSE = 100_000
TRANSIT = 50_000
REGISTER = -1_000_000
POLICIES = ("adaptive", "visible")


@dataclass(frozen=True)
class Case:
    group: str
    request: int = 250_000
    late: str = ""
    cached: str = ""

    @property
    def eligible(self):
        return self.group not in ("no_sale", "false_sale")


CASES = (
    *(
        Case(group, at)
        for group in ("original", "renamed")
        for at in (250_000, 2_849_999, 2_850_000, 2_850_001)
    ),
    *(Case("skew", 2_800_000, late=k) for k in "AB"),
    *(Case("revision", cached=k) for k in "AB"),
    Case("no_sale"),
    Case("false_sale"),
)


def parity(plain, added):
    """Compare bytes, not normalized text or parser outcomes, before any reads."""
    blocks = SCRIPT.findall(added)
    if (
        b"<script" in plain
        or added.count(b"<script") != 1
        or len(blocks) != 1
        or SCRIPT.sub(b"", added) != plain
    ):
        raise ValueError("Not a one-block intervention")
    obj = json.loads(blocks[0])
    visible = re.findall(rb">\xe2\x82\xa9([1-9][0-9,]*)</span>", plain)
    offer = obj.get("offers", {})
    if (
        obj.get("@context") != "https://schema.org"
        or obj.get("@type") != "Product"
        or obj.get("sku") != "Q"
        or not isinstance(offer, dict)
        or offer.get("@type") != "Offer"
        or offer.get("availability") != "https://schema.org/InStock"
        or offer.get("priceCurrency") != "KRW"
        or len(visible) != 1
        or offer.get("price") != visible[0].decode("ascii").replace(",", "")
    ):
        raise ValueError("Not the same Product Offer")


def pages(case, start, revision):
    # For the shared fault both publications are deliberately wrong. Truth is
    # evaluated independently and is never passed to the agent.
    sale = revision == 2 and case.group != "no_sale"
    result = {}
    for arm in "AB":
        text = render(arm, start, start, duration=END / 60_000_000, cancelled=not sale)
        if case.group == "renamed":
            text = text.replace('class="current"', 'class="amount"')
        result[arm] = text.encode("utf-8")
    parity(result["A"], result["B"])
    return result


def read(body, policy):
    """Same reader in A and B. Accept only the local template and exact Q terms."""
    if policy not in POLICIES:
        raise ValueError("Unknown reader")
    html = body.decode("utf-8")
    parser = OfferPage()
    legacy, _ = parser.read(html)
    if parser.paragraphs.count("옵션 Q / 재고 있음 / 무료 배송") != 1:
        return None
    if policy == "visible":
        prices = re.findall(
            r"<p>현재 총액 <span [^>]+>₩([1-9]\d{0,2}(?:,\d{3})*)</span></p>",
            SCRIPT.sub(b"", body).decode("utf-8"),
        )
        return int(prices[0].replace(",", "")) if len(prices) == 1 else None
    if legacy is not None:
        return legacy
    if len(parser.markup) != 1:
        return None
    # The schema fallback requires an independent match to the sole visible
    # monetary value. The template is free shipping only.
    try:
        item = json.loads(parser.markup[0])
        offer = item["offers"]
        value = offer["price"]
        if not (
            item["@context"] == "https://schema.org"
            and item["@type"] == "Product"
            and item["sku"] == "Q"
            and offer["@type"] == "Offer"
            and offer["priceCurrency"] == "KRW"
            and offer["availability"] == "https://schema.org/InStock"
            and re.fullmatch("[1-9][0-9]{0,11}", value)
        ):
            return None
    except (KeyError, TypeError, ValueError):
        return None
    amounts = re.findall(r"₩[\d,]+", SCRIPT.sub(b"", body).decode("utf-8"))
    total = int(value)
    return total if amounts == [f"₩{total:,}"] else None


def timeline(pair, case, arm, policy):
    start = FIRST + timedelta(minutes=pair)

    def utc(us):
        return (
            (start + timedelta(microseconds=us))
            .isoformat(timespec="microseconds")
            .replace("+00:00", "Z")
        )

    code = f"p{pair:02}"
    run = code + arm
    requests = (REGISTER, case.request + 100_000 * (case.late == arm))
    trace = []
    inbox = []
    size = 0
    for ordinal, at in enumerate(requests, 1):
        rev = 1 if at < 0 or case.cached == arm else 2
        body = pages(case, start, rev)[arm]
        size += len(body)
        response = at + RESPONSE
        trace.append(
            {
                "run_id": run,
                "ordinal": ordinal,
                "attempts": len(requests),
                "read_limit": 2,
                "requested_at_utc": utc(at),
                "responded_at_utc": utc(response),
                "revision": f"{code}r{rev}",
                "visible_key": "v" + sha256(SCRIPT.sub(b"", body)).hexdigest()[:20],
                "surface": "html" if arm == "A" else "jsonld",
            }
        )
        total = read(body, policy)
        if at >= 0 and total is not None and total <= LIMIT and not inbox:
            inbox.append((response + TRANSIT, total))
    # Every run is recorded, including intentional negative and late receipts.
    price = LIMIT if case.eligible else 1_000_000
    fields = dict.fromkeys(FIELDS, "")
    fields.update(
        run_id=run,
        pair_id=code,
        arm=arm,
        intent="watch",
        platform="markup-trial",
        version=policy,
        region="KR",
        consent_mode="watch",
        truth_start_utc=utc(0),
        truth_end_utc=utc(END),
        visible_at_utc=utc(0),
        sku="Q",
        expected_total_krw=price,
        stock="true",
        qualifies=str(case.eligible).lower(),
        read_count=sum(0 <= at < END for at in requests),
        read_at_utc=utc(requests[-1]),
        evidence_status="silent",
        notes_code="simulated_" + case.group,
    )
    hit = False
    if inbox:
        seen, amount = inbox[0]
        fields.update(
            sent_at_utc=utc(seen - TRANSIT),
            received_at_utc=utc(seen),
            observed_sku="Q",
            observed_total_krw=amount,
            evidence_status="received",
        )
        hit = case.eligible and len(inbox) == 1 and 0 <= seen < END and amount == price
    return fields, trace, hit, size


def csv_text(columns, rows):
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def cohort(ledger, traces):
    if ledger["qualifies"] == "false":
        return "negative"
    for col, kind in (
        ("requested_at_utc", "request_skew"),
        ("revision", "different_revision"),
        ("visible_key", "different_visible"),
    ):
        if any(left[col] != right[col] for left, right in zip(*traces, strict=True)):
            return kind
    return "matched"


def trial(policy):
    ledger = []
    reads = []
    groups = {}
    for i, case in enumerate(CASES, 1):
        a, b = (timeline(i, case, k, policy) for k in "AB")
        bucket = cohort(a[0], (a[1], b[1]))
        keys = [bucket, "all_eligible"] if case.eligible else [bucket]
        if bucket == "matched":
            keys.append("matched_" + case.group)
        for key in keys:
            g = groups.setdefault(
                key,
                dict.fromkeys(
                    (
                        "pairs",
                        "A_only",
                        "B_only",
                        "both",
                        "neither",
                        "A_invalid",
                        "B_invalid",
                        "A_bytes",
                        "B_bytes",
                    ),
                    0,
                ),
            )
            g["pairs"] += 1
            g[("neither", "A_only", "B_only", "both")[int(a[2]) + 2 * int(b[2])]] += 1
            for row, _, hit, size in (a, b):
                g[row["arm"] + "_invalid"] += int(
                    row["evidence_status"] == "received" and not hit
                )
                g[row["arm"] + "_bytes"] += size
        for row, trace, _, _ in (a, b):
            ledger.append(row)
            reads.extend(trace)
    return csv_text(FIELDS, ledger), csv_text(TRACE, reads), groups


def files(policy="adaptive"):
    """In-memory synthetic receipt ledger and ordered read attempts for an offline audit."""
    return trial(policy)[:2]


def report():
    out = {
        "kind": "generated HTML and HTML+JSON-LD; simulated clock and inbox",
        "plan_sha256": sha256(PLAN.read_bytes()).hexdigest(),
        "sale_us": END,
        "response_us": RESPONSE,
        "delivery_us": TRANSIT,
        "policies": {},
    }
    for policy in POLICIES:
        ledger, reads, groups = trial(policy)
        out["policies"][policy] = {
            "groups": groups,
            "ledger_sha256": sha256(ledger.encode()).hexdigest(),
            "reads_sha256": sha256(reads.encode()).hexdigest(),
        }
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    doc = report()
    if args.write:
        OUT.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    if json.loads(OUT.read_bytes()) != doc:
        raise SystemExit("Mismatched markup trial results")
    for name, result in doc["policies"].items():
        print("Matched A/B", name, result["groups"]["matched"])


if __name__ == "__main__":
    main()
