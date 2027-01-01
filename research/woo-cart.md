# How the WooCommerce cart check works

The [cart function](../optional/woo/cart.php) asks WooCommerce to price one unit in a fresh, anonymous [local fixture](../optional/woo/bootstrap.php). The comparison can expose differences between a published offer and the amount WooCommerce calculates with shipping, a coupon and tax. A successful calculation gives no assurance of a later checkout, payment, delivery, notification or human response.

## Match the intended purchase

Supply a simple product ID, a variation ID, or a parent ID and a specific `variation_id`. Products must be purchasable with current stock. A parent without its variation, a mismatched child, a wildcard attribute and backordered inventory cannot supply a quote. Set the same country, state, postcode and city for billing and shipping. The default country is KR. Other location fields default to empty strings. The caller must supply any fields its store needs to price the destination. A guest simulation cannot establish account entitlements, so the check declines coupons tied to email or per-user limits.

For a physical item the check requires a single package with a flat rate or free shipping. WooCommerce normally selects a default from the offered rates. Pass a full method ID such as `flat_rate:3` to test a specific service. Missing or unmatched methods produce no amount. A virtual item can have no shipping method. Confirm both the method and amount when comparing runs.

Try an item whose price exactly meets the free shipping threshold. Then apply an ordinary coupon that takes the subtotal just below the threshold. WooCommerce's [minimum order rule](https://woocommerce.com/document/free-shipping/) can use the subtotal before or after the coupon. If shipping costs more than the coupon saves, the delivered total can increase. A [free-shipping coupon](https://woocommerce.com/document/coupon-management/) introduces a separate condition. The lab lets WooCommerce calculate rates after coupon application.

## Read the result

Use the quote only when `status` is `ready`, `eligible` is true and one item is present. In this function eligibility means the guest cart yielded a supported quote. A watch still needs its own permission, target amount, matching terms and deadline.

| Field | Interpretation |
|---|---|
| `total` | WooCommerce's final cart amount in units of 10 to the power of minus `decimals` in `currency` |
| `subtotal`, `discount` | Merchandise before coupon and applied discount, both excluding tax |
| `shipping_method`, `shipping`, `fee` | Chosen method and pre-tax shipping and fees |
| `tax`, `shipping_tax`, `discount_tax` | Total tax charged, shipping portion already included, and tax reduction attributable to discounts |

The cart rounds the total and its components. Use the final total directly. Adding shipping tax again double counts it. Never translate a null amount into zero. The PHP CLI calls the [cart implementation](https://woocommerce.github.io/code-reference/classes/WC-Cart.html) directly. The [Store API](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/) is a separate path and has its own session model.
