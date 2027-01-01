=== OfferWatch Tag – Local trial ===
Stable tag: 0.1.0
Requires at least: 7.2
Requires PHP: 8.2
License: GPL-2.0-or-later

Local synthetic stores only. Disabled without a fixed approval in wp-config.php.
Use WP_ENVIRONMENT_TYPE local, WooCommerce and a product-price block.
Set OFFERWATCH_TAG to an array with profile KR-single-no-extras-v1, items mapping
approved product IDs to exact SKUs, and until set to a fixed Unix timestamp
in the next 24 hours. Do not use a rolling deadline. Remove to stop.
Only approve simple physical tax-free KRW goods with a single national KR zone,
a single flat rate and/or free shipping, no custom adjustments or other charges.
Disable shared caches. Use a new anonymous request to the canonical product URL,
optionally with ow_card=1. No amount is a guarantee. Check the fresh cart.
A missing fee is unknown. No order, external request, user tracking or notification.
