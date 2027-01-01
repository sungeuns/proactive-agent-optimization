=== OfferWatch Lantern — local trial ===
Requires at least: 7.2
Requires PHP: 8.2
Requires Plugins: woocommerce
Stable tag: 0.1.0
License: GPL-2.0-or-later

Disposable test stores only, WooCommerce 11.4.1, root installation and pretty
permalinks. No checkout, allocation, or automatic notification. Nothing
is enabled by default. Activate this ZIP only on an authorized local shop.

Use one public individual-use fixed-cart coupon on non-taxable KRW simple
products, one unit, single domestic KR zone, flat fee and free shipping
over a threshold. Disable extras and third-party fees or coupon rules.
Use an unpublished synthetic code and an unrelated approved public label.
Only publish items, prices, fee conditions and targeting that may be public.

Before WordPress loads, set a fixed authorization expiry (Unix seconds, at
most a day away). The disabled placeholders below must be replaced locally.

 define( 'OFFERWATCH_LANTERN', [
    'profile' => 'KR-local-watch-1', 'approved' => false, 'until' => 0,
    'coupon_id' => 0, 'label' => 'LAB-LIGHTS', 'amount' => 10000,
    'items' => [ 25 => 'L-BULK006', 31 => 'L-BULK012' ],
 ] );

GET /wp-json/offerwatch-lantern/v1/current?offerwatch_check=<32 lowercase hex>
No cookies, credentials, coupon codes, user criteria or extra parameters.
Use a new random check per read. The whole configured list is public.
Missing, expired or unsupported observations mean hold. The 10-second
observation is not a promise that the coupon or price will remain valid.
The 'targets' field describes merchandise only. Always verify an authorized
single-item cart and repeat the observation before considering a display.

For 'customer', hold unless an authorized merchant-side integration checks
the same isolated guest cart and verified billing context, with explicit
consent. verify_customer() is an internal PHP helper, not a public endpoint.
Never test real users. No stock, price or redemption rights are reserved.
Remove the constant or deactivate to stop publishing. The ZIP includes
local versions of the Delivery and Allowance calculators without their hooks.
