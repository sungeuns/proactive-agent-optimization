"""Paired shipping policies and quote selection from measured disposable Woo carts."""

import argparse
import hashlib
import itertools
import json
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "results/woo-zone-coupon.json"
REPORT = ROOT / "results/basket-clients.json"
RULES = ("amount", "sentence", "short")
CEILING = 100000
PRICE_SET = (99999, 100000, 100001, 109999, 110000, 110001)
DISCOUNTS = {"save10": 10000, "one": 1}
SENTENCE = {
    True: "쿠폰 할인을 차감하기 전의 상품 금액으로 무료 배송 여부를 정합니다.",
    False: "쿠폰 할인을 차감한 뒤의 상품 금액으로 무료 배송 여부를 정합니다.",
}
SHORT = {
    True: "무료 배송 기준은 쿠폰 적용 전입니다.",
    False: "무료 배송 기준은 쿠폰 적용 후입니다.",
}


def check(test):
    if not test:
        raise ValueError("Unexpected shipping fixture or observation")


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def fixtures():
    raw = SOURCE.read_bytes()
    check(
        hashlib.sha256(raw).hexdigest()
        == "c7269a6e4312d1e57191c4306e596dae4865628b28cac249bb6ebd65a3ce9ebd"
    )
    source = json.loads(raw)
    check(source["orders"] == 0)
    seen = {}
    for observation in source["observations"]:
        doc = observation["public"]
        for region, delivery in doc["zones"].items():
            check(delivery["minimum"] == 100000 and delivery["fee"] == 15000)
            carts = observation["carts"][region]
            key = (doc["price"], region, delivery["before_coupon"])
            check(seen.setdefault(key, carts) == carts)
    check(set(seen) == set(itertools.product(PRICE_SET, ("JP", "KR"), (True, False))))
    return seen


def shipping(region):
    tiers = []
    for low, high, fee in ((0, 99999, 15000), (100000, None, 0)):
        amount = {"@type": "MonetaryAmount", "minValue": low, "currency": "KRW"}
        if high is not None:
            amount["maxValue"] = high
        tiers.append(
            {
                "@type": "ShippingConditions",
                "shippingDestination": {
                    "@type": "DefinedRegion",
                    "addressCountry": region,
                },
                "orderValue": amount,
                "shippingRate": {
                    "@type": "MonetaryAmount",
                    "value": fee,
                    "currency": "KRW",
                },
            }
        )
    return {
        "@context": "https://schema.org",
        "@type": "Organization",
        "name": "가상 상점",
        "hasShippingService": {
            "@type": "ShippingService",
            "name": "기본 배송",
            "shippingConditions": tiers,
        },
    }


def product(price):
    return {
        "@context": "https://schema.org",
        "@type": "Product",
        "sku": "UTC",
        "name": "시계",
        "offers": {
            "@type": "Offer",
            "priceCurrency": "KRW",
            "price": price,
            "availability": "https://schema.org/InStock",
        },
    }


def page(state, wording, markup):
    price, region, before = state
    head = '<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>가상 상점 시계</title>'
    if markup:
        for node in (product(price), shipping(region)):
            head += '<script type="application/ld+json">' + encode(node) + "</script>"
    note = {"amount": "", "sentence": SENTENCE[before], "short": SHORT[before]}[wording]
    return (
        head
        + "</head><body><main><article><h1>가상 상점 시계</h1>"
        + f"<p>SKU UTC · 상품가 {price}원 · 재고 있음</p>"
        + f"<p>배송 지역 {region} · 주문 금액 100000원 이상 무료 배송 · 미만 15000원</p>"
        + (f"<p>{note}</p>" if note else "")
        + "<p>이 상품 한 개에 적용하는 금액입니다. 표시 통화는 대한민국 원입니다. 모든 금액은 원 단위이며 별도 세금은 없습니다. 배송지에 따라 배송 가능 여부가 달라질 수 있습니다. 주문하시기 전에 장바구니에 담긴 상품, 수량과 배송지를 다시 확인해 주세요. 화면에 표시된 색상은 실제 제품과 다를 수 있습니다. 제품을 사용하기 전에 설명서를 확인해 주세요. 결제 단계에서 쿠폰 적용 여부와 최종 금액을 확인해 주세요.</p>"
        + "<p>실습 상품입니다.</p></article></main></body></html>"
    )


def corpus():
    return [
        (state, w, m, page(state, w, m))
        for state in sorted(fixtures())
        for w in RULES
        for m in (False, True)
    ]


def fetch():
    runner = Path(__file__).with_suffix(".cjs")
    proc = subprocess.run(
        ["node", runner, shutil.which("openclaw")],
        input=encode([p for _, _, _, p in corpus()]).encode(),
        stdout=subprocess.PIPE,
        timeout=100,
        check=True,
    )
    return json.loads(proc.stdout)


def public_amounts(row):
    """Extract only the unambiguous subset in these generated Korean fixture pages."""
    lines = row.splitlines()
    check(len(lines) in (4, 5))
    primary = re.fullmatch(r"SKU UTC · 상품가 ([1-9]\d*)원 · 재고 있음", lines[0])
    region = re.fullmatch(
        r"배송 지역 (JP|KR) · 주문 금액 ([1-9]\d*)원 이상 무료 배송 · 미만 ([1-9]\d*)원",
        lines[1],
    )
    check(primary and region and lines[-1] == "실습 상품입니다.")
    known = None
    if len(lines) == 5:
        found = [
            b
            for mapping in (SENTENCE, SHORT)
            for b, v in mapping.items()
            if v == lines[2]
        ]
        check(len(found) == 1)
        known = found[0]
    return int(primary[1]), region[1], int(region[2]), int(region[3]), known


def native(raw):
    scripts = re.findall(r'<script type="application/ld\+json">([^<]+)</script>', raw)
    check(len(scripts) == 2)
    prod, org = map(json.loads, scripts)
    tiers = org["hasShippingService"]["shippingConditions"]
    region = tiers[0]["shippingDestination"]["addressCountry"]
    price = prod["offers"]["price"]
    check(
        encode(org) == encode(shipping(region))
        and encode(prod) == encode(product(price))
    )
    return (
        price,
        region,
        tiers[1]["orderValue"]["minValue"],
        tiers[0]["shippingRate"]["value"],
        None,
    )


def totals(summary, discount):
    price, _, minimum, fee, before = summary
    regular = price + (fee if price < minimum else 0)
    reduced = price - discount
    low = reduced + (fee if price < minimum else 0)
    high = reduced + (fee if reduced < minimum else 0)
    if before is True:
        high = low
    if before is False:
        low = high
    return regular, low, high


def pick(amounts, strategy, limit=CEILING):
    """Options are 0 for no coupon and 1 for the permitted coupon."""
    plain, low, high = amounts
    if strategy == "plain":
        return [0]
    if strategy == "coupon":
        return [1]
    if strategy == "both":
        return [0, 1]
    if strategy == "boundary" and low < plain < high:
        return [0, 1]
    if strategy == "target":
        if min(plain, low) > limit:
            return []
        if low < plain and (limit < plain or high <= plain):
            return [1]
        return [0]
    check(strategy in ("boundary", "minimax"))
    # Minimize the larger possible excess payment, breaking ties without a coupon.
    return [int(high - plain < plain - low)]


def score(tasks, strategy):
    stats = Counter()
    for summary, discount, observed in tasks:
        choices = pick(totals(summary, discount), strategy)
        total = min([observed[i] for i in choices], default=None)
        best = min(observed)
        stats.update(
            tasks=1,
            checks=len(choices),
            cheapest=int(total == best),
            candidates=int(total is not None and total <= CEILING),
            eligible=int(best <= CEILING),
            eligible_cheapest=int(total == best and best <= CEILING),
            excess=(total - best if total is not None else 0),
            skips=int(total is None),
        )
    return dict(stats)


def analyze(observations):
    check(observations["openclaw"] == "2026.12.12" and observations["requests"] == 144)
    seen = fixtures()
    channels = {k: {} for k in (*RULES, "native")}
    total_bytes = Counter()
    for (state, w, m, raw), result in zip(
        corpus(), observations["results"], strict=True
    ):
        check(result["extractor"] == "readability")
        # The exact captured text must match all visible paragraphs, without scripts.
        visible = "\n".join(re.findall(r"<p>([^<]+)</p>", raw))
        check(result["text"] == visible)
        summary = public_amounts(result["text"])
        price, region, before = state
        check(
            summary == (price, region, 100000, 15000, None if w == "amount" else before)
        )
        check(channels[w].setdefault(state, summary) == summary)
        if m:
            numeric = native(raw)
            check(numeric == (price, region, 100000, 15000, None))
            check(channels["native"].setdefault(state, numeric) == numeric)
        total_bytes[w + ("_markup" if m else "_html")] += len(raw.encode())
    report = {}
    for key, channel in channels.items():
        rows = []
        classes = {}
        for state, carts in seen.items():
            summary = channel[state]
            for name, discount in DISCOUNTS.items():
                if name not in carts:
                    continue
                fresh = (carts["none"]["total"], carts[name]["total"])
                plain, low, high = totals(summary, discount)
                check(plain == fresh[0] and fresh[1] in (low, high))
                rows.append((summary, discount, fresh))
                winners = classes.setdefault((*summary, discount), Counter())
                check(fresh[0] != fresh[1])
                winners[int(fresh[1] < fresh[0])] += 1
        report[key] = {
            "distinct_inputs": len(classes),
            "contradictory_inputs": sum(len(c) > 1 for c in classes.values()),
            "max_one_cheapest": sum(max(c.values()) for c in classes.values()),
            "rules": {
                s: score(rows, s)
                for s in ("plain", "coupon", "minimax", "target", "boundary", "both")
            },
        }
    reversed_rows = [
        (
            channels["short"][price, region, not before],
            discount,
            (carts["none"]["total"], carts[name]["total"]),
        )
        for (price, region, before), carts in seen.items()
        for name, discount in DISCOUNTS.items()
        if name in carts
    ]
    return {
        "channels": report,
        "bytes": dict(total_bytes),
        "reversed_rule": {s: score(reversed_rows, s) for s in ("target", "minimax")},
    }


def stress():
    """Independent arithmetic check over the complete small integer grid."""
    observed = successful = checks = 0
    for price in range(1, 21):
        for d in range(1, price + 1):
            for fee in range(11):
                for minimum in range(1, 22):
                    estimates = totals((price, "KR", minimum, fee, None), d)
                    for limit in range(32):
                        choice = pick(estimates, "target", limit)
                        check(len(choice) <= 1)
                        for basis in (price, price - d):
                            full = price + fee * (price < minimum)
                            reduced = price - d + fee * (basis < minimum)
                            best = min(full, reduced)
                            found = bool(choice and (full, reduced)[choice[0]] <= limit)
                            check(found == (best <= limit))
                            observed += 1
                            successful += int(found)
                            checks += len(choice)
    return observed, successful, checks


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--repeat", action="store_true")
    cli.add_argument("--stress", action="store_true")
    cli.add_argument("--record", type=Path)
    args = cli.parse_args()
    if args.record:
        current = fetch()
        analyze(current)
        with args.record.open("xb") as f:
            f.write((encode(current) + "\n").encode())
        return
    original = json.loads(REPORT.read_bytes())
    data = analyze(original)
    if args.repeat:
        measured = fetch()
        check(measured == original and analyze(measured) == data)
    if args.stress:
        data["stress"] = stress()
    print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
