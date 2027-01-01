"""Offline guest and a merchant publishing after the user saved a product."""

import json
import sys
from datetime import datetime
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from examples.lantern.cart import store_cart
from tools.lantern_bulletin import KST
from tools.lantern_bulletin_agent import Subscription, check

NOW = int(datetime(2028, 7, 30, 12, tzinfo=KST).timestamp() * 1000)
RULE = Subscription(
    "demo-shop", 25, "BEAM-17", "KR", "", "04524", 94200, NOW - 60000, NOW + 86400000
)
HTML = (
    "<p>BEAM-17 한 개에 10,000원 할인 "
    "<strong data-ow-code>BEAM3172</strong><br />2028-07-30 23:59:59 KST까지</p>"
    "<p>다른 상품의 쿠폰 <strong>BLUE0314</strong>도 있습니다.</p>"
)


def preview(*, markup=HTML, source="demo-shop", shipping=0, revoked=False):
    """A controlled stub. A real host must verify the source and all cart steps."""
    calls = []
    allowed = True

    def current():
        calls.append("read")
        return source, markup

    def guest(code):
        nonlocal allowed
        calls.append("quote")
        allowed = not revoked
        if code != "beam3172":
            return None
        response = store_cart(shipping)
        response["items"][0]["sku"] = RULE.sku
        response["coupons"][0]["code"] = code
        return response

    result = check(
        RULE,
        clock=lambda: NOW,
        permitted=lambda: allowed,
        read_notice=current,
        read_cart=guest,
    )
    return {"reads": calls, "ready": result}


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("No external input")
    print(
        json.dumps(
            {
                "synthetic": True,
                "externalDeliveries": 0,
                "newCode": preview(),
                "unmarked": preview(markup=HTML.replace(" data-ow-code", "")),
                "wrongStore": preview(source="other"),
                "overLimit": preview(shipping=15000),
                "consentWithdrawn": preview(revoked=True),
            },
            indent=2,
        )
    )
