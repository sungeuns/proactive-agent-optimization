=== OfferWatch Window – Local trial ===
Requires at least: 7.2
Requires PHP: 8.2
Stable tag: 0.1.0
License: GPLv2 or later

Use a disposable, single-site, local WordPress installation with WooCommerce, synthetic products and no visitors. Never change a live site's environment for this trial.

1. Create a visible, in-stock, physical simple KRW product. Set an active sale with an explicit start and end. Disable coming soon in the isolated store. Note the numeric product ID.
2. In the local wp-config.php before WordPress loads, add a public campaign label. Replace 123 with your test ID.
define( 'OFFERWATCH_WINDOW', [ 123 => 'lamp-dec' ] );
3. Activate this plugin and save the product again with standard WooCommerce tools. With an empty guest cart, one unit, and a synthetic delivery destination, include X-OfferWatch-Check with 32 fresh lowercase hexadecimal digits in the existing Store API add-item request.
4. Read items[0].extensions["offerwatch-window"]. The keys are campaign, instance (public sale UUID), from, until, read (UTC epoch seconds for the last three) and check (echo). Treat the end as exclusive. Use the same campaign label for end corrections. Change the label for every different promotion, even if the SKU and start match. Never put customer details, coupons or keys in labels or headers.
5. Remove the constant and deactivate the plugin to stop. The plugin keeps one public UUID in _offerwatch_window_instance on a selected product. It rotates after a saved cancellation and restart or a new start time. Keep the approved UUID with the user. Direct database writes or a missed cancellation can bypass this mechanism. Dispose of the entire test store after use. A cart request itself alters the test session.

An echo binds an ordinary response to a new request in this lab. It proves neither authenticity nor the freshness of the underlying data. Use trusted origins and uncached guest responses. Require an exact item, price, delivery, consent and timing match before considering any alert. No notifications, ordering, public feed, or production support.
