=== OfferWatch Coverage — Local trial ===
Requires at least: 7.2
Requires PHP: 8.2
Requires Plugins: woocommerce, offerwatch-allowance
Stable tag: 0.1.0
License: GPL-2.0-or-later

Local synthetic stores only. Set up Delivery, then Allowance first. This add-on is
silent until the owner separately opts in. It publishes a campaign label,
fixed amount and per-product applicability for the already approved product
list. These fields can reveal which products are excluded and the shipping
threshold. Never use a secret or a coupon code as the label. The host must
already know which permitted code corresponds to the public label.

Test only one KRW fixed-cart discount with no extra rules, per-user conditions,
usage limits, custom hooks, free-shipping privilege, taxes or other discounts.
An active product or exclusion list is optional. Verify actual single-item guest
carts for each product first. No arbitrary shop or coupon can be queried by ID.

For a disposable local shop with explicit authorization, enter the synthetic
coupon's post ID instead of 0 and set the exact amount in won before WordPress loads.
    define( 'OFFERWATCH_COVERAGE', [
        'profile' => 'KR-one-public-1', 'label' => 'LAB-LIGHTS',
        'coupon_id' => 0, 'amount' => 10000,
    ] );
Use an anonymous GET with a new offerwatch_check request tag and select
extensions.offerwatch-coverage and extensions.offerwatch-allowance. Do not
send the code or a private budget on this read. Missing data means unknown.
Confirm the actual cart separately with the shopper's permission. Remove the
constant or deactivate the add-on to stop it. Expiry also follows Delivery.
