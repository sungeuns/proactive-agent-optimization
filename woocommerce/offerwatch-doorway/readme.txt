=== OfferWatch Doorway – Local trial ===
Requires at least: 7.2
Requires PHP: 8.2
Stable tag: 0.1.0
License: GPL-2.0-or-later

Use only with synthetic local products, WooCommerce and the matching OfferWatch Prices
0.1.0 trial. Use a single site, KRW with zero decimals and taxes disabled. Disable page
caching. Activate the plugins and add one line to the local WordPress configuration.

    define( 'OFFERWATCH_DOORWAY', true );

For the description-only control, replace true with 'link'. Remove the definition or
deactivate Doorway to stop advertising the method. Clear any cached pages on withdrawal.

Clean guests can discover the GET method on visible simple product pages even when
the merchant has stopped sharing prices. The description contains no item, price,
selection state or expiry. Check a fresh anonymous Prices response for the exact
product ID, SKU, stock and expiration. Treat a closed or missing list as unavailable.
Confirm shipping and other charges separately. The link gives no permission to send
alerts. Doorway creates no watches, orders, accounts or external requests.
