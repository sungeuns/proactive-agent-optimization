=== OfferWatch Push for WooCommerce ===
Requires at least: 6.5
Requires PHP: 8.2
Stable tag: 0.1.0
License: GPL-2.0-or-later
License URI: https://www.gnu.org/licenses/old-licenses/gpl-2.0.html

Send a signed change event for one product. The OfferWatch bridge then reads the current price and availability over a separate authenticated connection.

== Installation ==

1. Use an HTTPS WordPress site with pretty permalinks, 64-bit PHP and active WooCommerce. Pick a published, publicly readable simple product or a specific variation with independent stock. Use whole positive KRW prices, no backorders and a store with tax calculations disabled.
2. Set up the OfferWatch bridge from integrations/push. Expose its /webhooks/woocommerce path at a public HTTPS URL with a valid certificate, no query string and no redirects. Keep the bridge and WordPress clocks synchronized.
3. Generate two different random secrets, for example by running openssl rand -hex 32 twice. Set OW_WOO_SECRET and OW_WOO_READ_TOKEN on the bridge and supply the same values privately to the PHP process. Each value must be 32–256 printable ASCII characters without spaces. Keep credentials out of URLs, request logs and the plugin ZIP.
4. Add these constants above the stop-editing line in wp-config.php. Replace 123 with the numeric product or variation ID and replace the example hostname with your own.

    define( 'OFFERWATCH_PRODUCT_ID', 123 );
    define( 'OFFERWATCH_WEBHOOK_URL', 'https://bridge.example.com/webhooks/woocommerce' );
    define( 'OFFERWATCH_WEBHOOK_SECRET', getenv( 'OW_WOO_SECRET' ) );
    define( 'OFFERWATCH_READ_TOKEN', getenv( 'OW_WOO_READ_TOKEN' ) );

5. Copy offerwatch-push/ to wp-content/plugins/ or zip that directory and upload it via Plugins > Add New Plugin > Upload Plugin. Activate OfferWatch Push for WooCommerce. Missing or invalid credentials disable delivery and reads.
6. On the bridge, set OW_WOO_PRODUCT_ID to the same ID and OW_WOO_QUOTE_URL to https://shop.example.com/wp-json/offerwatch/v1/quote on your site. Exclude that route from page caches. Ensure the reverse proxy preserves X-OfferWatch-Token and WordPress detects HTTPS.
7. Connect the agent, create a watch and change the product price in WooCommerce. Check for a signed POST at the bridge, a successful quote GET and an agent notification if the new terms match. Saving the same price may produce no event.

== What the bridge receives ==

A product save can fire several hooks. The plugin combines matching changes within one request and makes one POST during WordPress shutdown. The exact JSON body contains a decimal string product_id, UUID event_id and Unix timestamp in seconds. X-OfferWatch-Signature is a lowercase hex HMAC-SHA256 of those body bytes with OW_WOO_SECRET. No customer or order fields are sent.

The bridge checks the signature and event time, then requests GET /wp-json/offerwatch/v1/quote with X-OfferWatch-Token set to OW_WOO_READ_TOKEN. An example successful response follows.

    {"product_id":"123","currency":"KRW","price":700000,"stock":true}

A missing or wrong token denies access. Unsupported terms return HTTP 404. The bridge adds its configured shipping amount. Recheck the final amount and availability at checkout.

== Delivery limits ==

The POST has a three-second timeout. Network errors, HTTP 429 and server errors can schedule two WP-Cron retries after 30 and then 90 seconds, reusing the event ID and timestamp. Attempts expire after four minutes. WP-Cron can run late on quiet sites. Configure a reliable cron runner if retries matter. Delivery is best effort. A missed event can leave the watch stale until a new change or manual refresh.

Use normal WooCommerce product saves and stock updates. Direct database edits, parent-only edits and external pricing or stock systems may bypass these hooks. Multiple saves in one request expose only the final state. The quote reflects the stored item price and availability for one unit. It excludes personalized discounts, coupons, temporary checkout reservations, shipping calculations and cart-specific fees. A variation cannot inherit its stock management from the parent.

Deactivate the plugin to stop delivery and clear scheduled retries. Remove the four constants and revoke both credentials when uninstalling.
