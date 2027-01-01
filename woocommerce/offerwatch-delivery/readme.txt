=== OfferWatch Delivery — Local trial ===
Requires at least: 7.2
Requires PHP: 8.2
Requires Plugins: woocommerce
Stable tag: 0.1.0
License: GPL-2.0-or-later

Local research only. Tested with WooCommerce 11.4.1 on a disposable, single-site
WordPress installation. No account, webhook, checkout or remote API is required.
No private order data, address or coupon code belongs here.

1. Use a local test site with synthetic data. Its existing environment type must
   be local. Do not change the environment of a real store. Install the ZIP in
   the test site's plugins screen and activate it. It is silent by default.
2. Verify a single KR country zone. Use a nontaxable fixed integer flat rate
   and optionally free shipping from an integer minimum. When free is enabled
   alongside paid shipping, hide paid rates when free is available. Use a simple
   non-taxable physical product with no shipping class or personal price.
3. Check a real one-item KR guest cart without any discount code, custom fees,
   other automatic adjustments or postcode exceptions. The store operator must
   attest those assumptions for each listed product. Hooks can be conditional.
   The extension cannot establish that a merchant has met this requirement.
4. For a local rehearsal, before WordPress loads, define a fixed expiration
   time less than one day ahead, and a map from published IDs to exact SKUs.
   Replace the placeholders. Use a fixed Unix timestamp. Do not extend it on
   every request. The declaration below is inactive until a future time is set.

define( 'OFFERWATCH_DELIVERY', [
    'profile' => 'KR-single-no-extras-v1',
    'until'   => 0,
    'items'   => [ 42 => 'LAMP-1' ],
] );

5. A product GET with a fresh 32-character lowercase hex offerwatch_check query
   requests extensions.offerwatch-delivery from the Store API. Omit that query
   for a normal read. The estimate describes a fresh public observation, not
   a guaranteed price through the listed cutoff. Recheck before purchase.
6. Remove the declaration and deactivate the test extension to end the trial.
   This does not erase past observations saved by other programs.
