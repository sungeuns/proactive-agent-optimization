<?php
// The fixed KR guest fixture is the only recipient. No checkout or payment.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || !isset($role, $input)) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
if (!WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || wp_get_environment_type() !== 'local'
    || get_current_user_id() || !get_option('ow_methods') || $_COOKIE
    || !in_array($role, ['fare_quote','fare_policy'], true)) exit(1);
require_once dirname(__DIR__).'/tools/meter.php';
require_once __DIR__.'/woo/rest.php';

function fare_rows(array $skus): array {
    offerwatch_meter_check(array_is_list($skus) && count($skus) > 0 && count($skus) <= 25);
    $ids = [];
    foreach ($skus as $sku) {
        offerwatch_meter_check(is_string($sku) && preg_match('/^(?:[AB][0-4]|C(?:[0-9]|1[0-4]))$/D', $sku)
            && !isset($ids[$sku]));
        $id = wc_get_product_id_by_sku($sku);
        offerwatch_meter_check(is_int($id) && $id > 0);
        $ids[$sku] = $id;
    }
    $sorted = array_values($ids);
    sort($sorted, SORT_NUMERIC);
    // Validate public SKUs and supported store configuration. Shipping itself
    // is always taken from the cart, independent of the forecast in the notice.
    $checked = offerwatch_meter_read($sorted);
    $allowed = array_column($checked['products'], null, 'sku');
    wc_load_cart();
    $wc = WC();
    remove_action('shutdown', [$wc->customer, 'save'], 10);
    $seen = $rows = [];
    try {
        foreach ($ids as $sku=>$id) {
            $product = $allowed[$sku] ?? null;
            offerwatch_meter_check($product && $product['id'] === $id);
            $wc->session->destroy_session();
            $wc->customer = new WC_Customer(0, true);
            $guest = $wc->session->get_customer_id();
            offerwatch_meter_check(is_string($guest) && $guest !== '' && !isset($seen[$guest])
                && !$wc->customer->get_id() && !$wc->customer->get_shipping_postcode()
                && !$wc->session->get('cart') && !$wc->session->get('shipping_for_package_0')
                && !$wc->cart->get_cart() && !$wc->cart->get_fees() && !$wc->cart->get_applied_coupons()
                && !$wc->shipping()->get_packages());
            $seen[$guest] = true;
            $receipt = offerwatch_rest($id, ['country'=>'KR','postcode'=>'04524','state'=>'']);
            offerwatch_meter_check($wc->session->get_customer_id() === $guest
                && !get_current_user_id() && !$wc->customer->get_id());
            if (!$product['is_in_stock']) {
                offerwatch_meter_check($receipt['status'] === 'unavailable' && !$wc->cart->get_cart());
                $rows[] = [$sku, null, null, null];
                continue;
            }
            offerwatch_meter_check($receipt['status'] === 'ready' && $receipt['sku'] === $sku
                && $receipt['currency'] === 'KRW' && $receipt['decimals'] === 0
                && $receipt['count'] === 1 && $receipt['discount'] === 0 && $receipt['tax'] === 0
                && !$receipt['coupon_applied'] && !$wc->cart->get_applied_coupons() && !$wc->cart->get_fees()
                && $wc->customer->get_shipping_country() === 'KR' && $wc->customer->get_shipping_state() === ''
                && str_replace('-', '', $wc->customer->get_shipping_postcode()) === '04524');
            $cart = array_values($wc->cart->get_cart());
            $price = $product['prices']['price'];
            offerwatch_meter_check(count($cart) === 1 && $cart[0]['product_id'] === $id && $cart[0]['quantity'] === 1
                && (float)$cart[0]['line_total'] === (float)$price && $wc->cart->needs_shipping());
            $packages = $wc->shipping()->get_packages();
            $chosen = $wc->session->get('chosen_shipping_methods');
            offerwatch_meter_check(count($packages) === 1 && is_array($chosen) && count($chosen) === 1
                && isset($chosen[0], $packages[0]['rates'][$chosen[0]]));
            $rate = $packages[0]['rates'][$chosen[0]];
            $shipping = $receipt['shipping'];
            offerwatch_meter_check(in_array($rate->get_method_id(), ['flat_rate','free_shipping'], true)
                && is_int($shipping) && $shipping >= 0
                && (float)$rate->get_cost() === (float)$shipping
                && (float)$wc->cart->get_shipping_total() === (float)$shipping
                && (int)$price + $shipping === $receipt['total']);
            $rows[] = [$sku, $price, (string)$receipt['total'], (string)$shipping];
        }
    } finally {
        $wc->session->destroy_session();
    }
    offerwatch_meter_check(!$wc->cart->get_cart());
    return $rows;
}

try {
    if ($role === 'fare_policy') {
        offerwatch_meter_check($input === []);
        ow_reply(offerwatch_meter_rules());
    }
    offerwatch_meter_check(array_keys($input) === ['skus']);
    ow_reply(fare_rows($input['skus']));
} catch (Throwable $error) {
    ow_reply(['rejected'=>true]);
}
