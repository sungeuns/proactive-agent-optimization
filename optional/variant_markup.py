"""Independently decode raw ProductGroup blocks in the fixed trial messages."""

import json
import re

from tools.basket_choice import unique
from tools.variants import require, validate


def products(body):
    tag = '<script type="application/ld+json">'
    require(body.count(tag) == 1 and body.endswith("</script>"))
    data = json.loads(body.split(tag)[1][:-9], object_pairs_hook=unique)
    require(
        type(data) is dict
        and data.get("@context") == "https://schema.org"
        and data.get("@type") == "ProductGroup"
        and data.get("variesBy") == ["https://schema.org/size"]
    )
    rows = data.get("hasVariant")
    require(type(rows) is list and 1 <= len(rows) <= 128)
    items = []
    until = None
    for row in rows:
        require(type(row) is dict and row.get("@type") == "Product")
        offer = row.get("offers")
        require(
            type(offer) is dict
            and offer.get("@type") == "Offer"
            and offer.get("priceCurrency") == "KRW"
        )
        price = offer.get("price")
        require(type(price) is str and re.fullmatch("[1-9][0-9]{0,8}", price))
        availability = offer.get("availability")
        require(
            availability
            in ("https://schema.org/InStock", "https://schema.org/OutOfStock")
        )
        if until is None:
            until = offer.get("validThrough")
        require(type(until) is str and offer.get("validThrough") == until)
        items.append(
            {
                "sku": row.get("sku"),
                "size": row.get("size"),
                "price": int(price),
                "stock": availability == "https://schema.org/InStock",
            }
        )
    # Revision and shipping are absent from this structured block.
    check = {"group": data.get("productGroupID"), "items": items, "until": until}
    validate(check | {"revision": 1, "terms": None})
    return check
