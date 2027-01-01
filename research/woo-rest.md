# Cross-check a guest price through the WooCommerce Store API

A 10,000 KRW coupon raised a synthetic cart from 100,000 to **105,000 KRW**. The discount put the cart below the free shipping threshold. The default rate then cost 15,000 KRW. Switching the [threshold calculation](https://woocommerce.com/document/free-shipping/) to the amount before discounts lowered the same basket to **90,000 KRW**. A price watch should compare the complete totals with and without the coupon.

[The REST client](../optional/woo/rest.php) uses [WordPress internal dispatch](https://developer.wordpress.org/reference/functions/rest_do_request/) on WordPress 7.2 and WooCommerce 11.4.1. It checks the exact [product or variation](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/), starts with an empty [cart](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/), sets the guest destination, adds one unit and optionally applies a coupon. Each write uses the latest [response nonce](https://developer.woocommerce.com/docs/apis/store-api/nonce-tokens/). It returns no customer address, headers, cart key, raw errors or coupon code.

## Reproduce the comparison

Run the following Python from the project root with the [optional lab dependencies](../optional/woo/runtime.py) available. Each request runs in a fresh CLI process. The assertions compare both paths to amounts specified before the run.

```python
from optional.woo.runtime import store

with store() as run:
    item = {"sku": "A", "price": 100000, "regular": 130000}
    product = run("seed", items=[item])["ids"]["A"]
    fields = ("status", "currency", "decimals", "count", "coupon_applied",
              "shipping", "discount", "tax", "total")
    for before, code, freight, discount, total in [
        (False, "", 0, 0, 100000),
        (False, "one", 15000, 1, 114999),
        (False, "save10", 15000, 10000, 105000),
        (True, "save10", 0, 10000, 90000),
    ]:
        run("terms", before_coupon=before)
        for path in ("rest", "cart"):
            quote = run(path, id=product, postcode="04524", coupon=code)
            assert tuple(quote[f] for f in fields) == (
                "ready", "KRW", 0, 1, bool(code), freight, discount, 0, total
            ), (path, quote)
            if path == "rest":
                assert quote["sku"] == "A"
    assert run("orders") == {"count": 0}
```

## Coverage and limits

Only `ready` carries a quote. Shipping and discount exclude tax. The total already includes the reported tax. A physical item needs a calculated, selected rate. A virtual item can have zero shipping.

Run `python3 -B -m optional.woo.observe rest` for the [full fixture](../optional/woo/observe.py). All 40 KRW cases at postcode 04524 matched the direct cart on shared fields. All 15 shared controls matched on status and, where available, amounts. The API returned no usable rate for the Japanese destination outside the shipping zone. Unknown, expired and email-restricted coupons failed for this guest. No orders were created.

The REST client accepts only the fixture's two destinations, named coupons, one unit and default rate. It checks stock and variation identity on the product route before trying to add the item. An explicitly mismatched variation and a nonexistent requested rate are two additional controls tested only in the direct cart. No eligibility is inferred for other destinations, customers or codes.

The [direct cart](woo-cart.md) and REST paths share WooCommerce's pricing engine. Agreement tests API handling and field interpretation within this store. It cannot establish independent pricing accuracy, HTTP session continuity, UCP support, order acceptance, alert delivery or real shopper outcomes. No checkout or external request is needed.
