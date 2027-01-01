=== OfferWatch Allowance — Local trial ===
Requires at least: 7.2
Requires PHP: 8.2
Requires Plugins: woocommerce, offerwatch-delivery
Stable tag: 0.1.0
License: GPL-2.0-or-later

Disposable local WooCommerce trial only. No external requests, orders or messages.
Install and configure OfferWatch Delivery first. Keep its original allow-list and
fixed expiry. This extension is silent by default. For a local synthetic store with
a single KR zone, a non-taxable fixed rate and a free rate using a minimum amount,
hide paid rates when free applies. Set the ignore-discounts choice explicitly.
Check a fresh guest cart for each allowed SKU before enabling. Ensure the actual
only eligible discounts are order discounts. Exclude free-shipping vouchers,
automatic adjustments, fees, taxes, shipping classes and conditional price rules.
An operator must confirm these constraints, which a callback cannot prove.
Do not enable on a real shop.

To also disclose the flat amount and the largest discount that preserves free
shipping for each approved item, explicitly set the following before WordPress
loads on the test installation. The two values can reveal a shipping threshold.
    define( 'OFFERWATCH_ALLOWANCE', 'KR-one-fixed-1' );
Remove that definition or deactivate this add-on to stop the extra fields.
Use an anonymous GET for the existing Store API products endpoint. Append
offerwatch_check with a fresh 32-character lowercase hexadecimal request tag.
Select extensions.offerwatch-allowance. The response is an expiring observation,
never permission to call a private cart, send an alert or make a purchase.
