"""Synthetic Woo 11.4.1 cart checks. No network, cart credentials or delivery."""

import json
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.lantern_cart import Watch, candidate, confirm

START = 1_800_000_000
WATCH = Watch(25, "L-BULK006", "save10", "KR", "", "04524", 94200, START, START + 30)


def ucp_cart():
    """Selected public fields of a successful coupon application, no destination."""
    return {
        "ucp": {"version": "2026-04-08", "status": "success"},
        "currency": "KRW",
        "line_items": [
            {
                "item": {"id": "25", "price": 104200},
                "quantity": 1,
                "totals": [
                    {"type": "subtotal", "amount": 104200},
                    {"type": "total", "amount": 94200},
                ],
            }
        ],
        "discounts": {
            "codes": ["save10"],
            "applied": [{"code": "save10", "title": "save10", "amount": 10000}],
        },
        "totals": [
            {"type": "subtotal", "amount": 104200},
            {"type": "discount", "amount": -10000},
            {"type": "tax", "amount": 0},
            {"type": "total", "amount": 94200},
        ],
    }


def store_cart(shipping=0):
    """Separate guest's final Store API response, projected to the fields we check."""
    krw = {"currency_code": "KRW", "currency_minor_unit": 0}
    address = {"country": "KR", "state": "", "postcode": "04524"}
    item = {
        "key": "demo-line",
        "id": 25,
        "sku": "L-BULK006",
        "type": "simple",
        "quantity": 1,
        "backorders_allowed": False,
        "show_backorder_badge": False,
        "totals": {
            **krw,
            "line_subtotal": "104200",
            "line_subtotal_tax": "0",
            "line_total": "94200",
            "line_total_tax": "0",
        },
    }
    coupon = {
        "code": "save10",
        "discount_type": "fixed_cart",
        "totals": {**krw, "total_discount": "10000", "total_discount_tax": "0"},
    }
    package = {
        "destination": address.copy(),
        "items": [{"key": "demo-line", "quantity": 1}],
        "shipping_rates": [
            {**krw, "selected": True, "price": str(shipping), "taxes": "0"}
        ],
    }
    return {
        "errors": [],
        "fees": [],
        "items": [item],
        "items_count": 1,
        "coupons": [coupon],
        "needs_shipping": True,
        "has_calculated_shipping": True,
        "shipping_address": address,
        "shipping_rates": [package],
        "totals": {
            **krw,
            "total_items": "104200",
            "total_items_tax": "0",
            "total_discount": "10000",
            "total_discount_tax": "0",
            "total_shipping": str(shipping),
            "total_shipping_tax": "0",
            "total_fees": "0",
            "total_fees_tax": "0",
            "total_tax": "0",
            "total_price": str(94200 + shipping),
        },
    }


def trial(*, replayed=False, shipping=0, revoked=False, elapsed=1):
    """Each case has its own approved watch and a simulated host clock in seconds."""
    now = START
    approved = True
    reads = 0

    def fresh():
        nonlocal now, approved, reads
        reads += 1
        now += elapsed
        approved = not revoked
        return store_cart(shipping)

    # An actual host must authorize the initial UCP request independently.
    possible = candidate(WATCH, ucp_cart(), replayed=replayed)
    price = None
    if possible:
        price = confirm(
            WATCH, clock=lambda: now, permitted=lambda: approved, fresh=fresh
        )
    # The host must recheck consent and time, then deduplicate before any display.
    return {"candidate": possible, "guestChecks": reads, "confirmedKRW": price}


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("No arguments accepted")
    print(
        json.dumps(
            {
                "synthetic": True,
                "externalDeliveries": 0,
                "atLimit": trial(),
                "paidShipping": trial(shipping=15000),
                "replayed": trial(replayed=True),
                "revokedDuringCheck": trial(revoked=True),
                "slowResponse": trial(elapsed=6),
            },
            indent=2,
        )
    )
