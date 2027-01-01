<?php
// Private CLI fixture. No installation URL, customer input, checkout or payment.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || !isset($role, $input)) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
if (!WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || wp_get_environment_type() !== 'local'
    || get_current_user_id() || !get_option('ow_methods') || $_COOKIE
    || get_option('active_plugins') !== ['woocommerce/woocommerce.php'] || wp_get_mu_plugins()
    || get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0
    || get_option('woocommerce_shipping_hide_rates_when_free') !== 'yes'
    || !wc_shipping_enabled()) exit(1);
require_once dirname(__DIR__).'/tools/zone.php';

function zone_setup(): void {
    offerwatch_meter_check(count(WC_Shipping_Zones::get_zones()) === 1);
    $base = WC_Shipping_Zones::get_zone_by('instance_id', get_option('ow_methods')['flat_rate']);
    $base->set_zone_order(10);
    $base->save();
    $special = new WC_Shipping_Zone();
    $special->set_zone_name('Synthetic KR exception');
    $special->set_zone_order(1);
    $special->add_location('KR', 'country');
    $special->add_location('63122', 'postcode');
    $special->save();
    foreach (['free_shipping','flat_rate'] as $type) {
        offerwatch_meter_check($special->add_shipping_method($type));
    }
    WC_Cache_Helper::get_transient_version('shipping', true);
}

// Check both the saved regions and WooCommerce's actual first-match routing.
// Addresses are limited to the two constant synthetic cart destinations.
function zone_methods(string $postcode): array {
    offerwatch_meter_check(in_array($postcode, ['04524','63122'], true)
        && count(WC_Shipping_Zones::get_zones()) === 2);
    $zone = WC_Shipping_Zones::get_zone_matching_package([
        'destination'=>['country'=>'KR','state'=>'','postcode'=>$postcode],
    ]);
    $locations = [];
    foreach ($zone->get_zone_locations() as $location) {
        $locations[] = $location->type.':'.$location->code;
    }
    sort($locations);
    $special = $postcode === '63122';
    offerwatch_meter_check($zone->get_id() && $zone->get_zone_order() === ($special ? 1 : 10)
        && $locations === ($special ? ['country:KR','postcode:63122'] : ['country:KR']));
    $methods = $zone->get_shipping_methods(true);
    $out = [];
    foreach ($methods as $method) $out[$method->id] = $method;
    offerwatch_meter_check(count($methods) === 2 && isset($out['free_shipping'], $out['flat_rate'])
        && get_class($out['free_shipping']) === 'WC_Shipping_Free_Shipping'
        && get_class($out['flat_rate']) === 'WC_Shipping_Flat_Rate');
    return $out;
}

function zone_set(array $zones): void {
    offerwatch_meter_check(count($zones) === 2 && isset($zones['default'], $zones['63122']));
    $writes = [];
    foreach (['04524','63122'] as $postcode) {
        $terms = $zones[$postcode === '63122' ? '63122' : 'default'];
        offerwatch_meter_check(is_array($terms) && count($terms) === 2 && isset($terms['fee'], $terms['threshold']));
        foreach ($terms as $value) offerwatch_meter_check(is_int($value) && $value >= 0 && $value < 1000000000);
        $methods = zone_methods($postcode);
        $writes[$methods['flat_rate']->get_instance_option_key()] = [
            'title'=>'Fixed','cost'=>(string)$terms['fee'],'tax_status'=>'none','type'=>'order',
        ];
        $writes[$methods['free_shipping']->get_instance_option_key()] = [
            'title'=>'Minimum','requires'=>'min_amount','min_amount'=>(string)$terms['threshold'],'ignore_discounts'=>'no',
        ];
    }
    offerwatch_meter_check(count($writes) === 4);
    foreach ($writes as $key=>$settings) update_option($key, $settings);
    WC_Cache_Helper::get_transient_version('shipping', true);
}

function zone_cart(string $postcode, int $id, string $sku, string $price): array {
    $nonce = null;
    $request = static function(string $path, ?array $body = null) use (&$nonce) {
        $req = new WP_REST_Request($body === null ? 'GET' : 'POST', '/wc/store/v1/cart'.$path);
        if ($body !== null) {
            offerwatch_meter_check(is_string($nonce) && $nonce !== '');
            $req->set_header('Nonce', $nonce);
            $req->set_header('Content-Type', 'application/json');
            $req->set_body(wp_json_encode($body));
        }
        $res = rest_do_request($req);
        $nonce = $res->get_headers()['Nonce'] ?? null;
        offerwatch_meter_check(in_array($res->get_status(), [200,201], true));
        $cart = json_decode(wp_json_encode($res->get_data()), true, 64, JSON_THROW_ON_ERROR);
        offerwatch_meter_check(empty($cart['errors']) && $cart['coupons'] === []);
        return $cart;
    };
    $empty = $request('');
    offerwatch_meter_check($empty['items'] === []);
    $address = ['country'=>'KR', 'postcode'=>$postcode, 'state'=>''];
    $request('/update-customer', ['shipping_address'=>$address,'billing_address'=>$address]);
    $cart = $request('/add-item', ['id'=>$id,'quantity'=>1]);
    $destination = $cart['shipping_address'];
    offerwatch_meter_check($cart['items_count'] === 1 && count($cart['items']) === 1
        && $cart['items'][0]['id'] === $id && $cart['items'][0]['sku'] === $sku
        && $cart['items'][0]['quantity'] === 1 && $cart['items'][0]['prices']['price'] === $price
        && $destination['country'] === 'KR' && $destination['state'] === ''
        && str_replace('-', '', $destination['postcode']) === $postcode
        && $cart['needs_shipping'] && $cart['has_calculated_shipping'] && count($cart['shipping_rates']) === 1);
    $rates = $cart['shipping_rates'][0]['shipping_rates'];
    $totals = $cart['totals'];
    $shipping = $totals['total_shipping'];
    $total = $totals['total_price'];
    offerwatch_meter_check(count($rates) === 1 && $rates[0]['selected'] === true
        && $rates[0]['price'] === $shipping && $totals['currency_code'] === 'KRW'
        && $totals['currency_minor_unit'] === 0 && $totals['total_items'] === $price
        && $totals['total_discount'] === '0' && $totals['total_tax'] === '0' && $totals['total_fees'] === '0'
        && (int)$price + offerwatch_meter_won($shipping) === offerwatch_meter_won($total));
    $wc = WC();
    $packages = $wc->shipping()->get_packages();
    $chosen = $wc->session->get('chosen_shipping_methods');
    offerwatch_meter_check(!$wc->cart->get_fees() && !$wc->cart->get_applied_coupons()
        && count($packages) === 1 && $chosen === [$rates[0]['rate_id']]
        && isset($packages[0]['rates'][$chosen[0]]));
    $rate = $packages[0]['rates'][$chosen[0]];
    $methods = zone_methods($postcode);
    offerwatch_meter_check(isset($methods[$rate->get_method_id()])
        && $rate->get_instance_id() === $methods[$rate->get_method_id()]->get_instance_id()
        && (float)$rate->get_cost() === (float)$shipping
        && (float)$wc->cart->get_shipping_total() === (float)$shipping);
    return [$sku, $price, $total, $shipping];
}

function zone_quote(array $skus, string $postcode): array {
    offerwatch_meter_check(in_array($postcode, ['04524','63122'], true) && array_is_list($skus)
        && count($skus) >= 1 && count($skus) <= 5);
    $ids = [];
    foreach ($skus as $sku) {
        offerwatch_meter_check(is_string($sku) && preg_match('/^A[0-4]$/D', $sku) && !isset($ids[$sku]));
        $ids[$sku] = 10 + (int)$sku[1];
    }
    $sorted = array_values($ids);
    sort($sorted, SORT_NUMERIC);
    $public = offerwatch_zone_read($sorted);
    $products = array_column($public['products'], null, 'sku');
    wc_load_cart();
    $wc = WC();
    remove_action('shutdown', [$wc->customer, 'save'], 10);
    $seen = $rows = [];
    try {
        foreach ($ids as $sku=>$id) {
            $product = $products[$sku] ?? null;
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
            $rows[] = $product['is_in_stock']
                ? zone_cart($postcode, $id, $sku, $product['prices']['price'])
                : [$sku, null, null, null];
            offerwatch_meter_check($wc->session->get_customer_id() === $guest
                && !get_current_user_id() && !$wc->customer->get_id());
        }
    } finally {
        $wc->session->destroy_session();
    }
    offerwatch_meter_check(!$wc->cart->get_cart());
    return $rows;
}

try {
    if ($role === 'zone_setup' && !$input) {
        zone_setup();
        ow_reply(['created'=>true]);
    }
    if ($role === 'zone_set' && array_keys($input) === ['zones']) {
        zone_set($input['zones']);
        ow_reply(offerwatch_zone_rules());
    }
    if ($role === 'zone_policy' && !$input) ow_reply(offerwatch_zone_rules());
    if ($role === 'zone_snapshot' && !$input) ow_reply(offerwatch_zone_read([10,11,12,13,14]));
    offerwatch_meter_check($role === 'zone_quote' && count($input) === 2
        && isset($input['skus'], $input['postcode']) && is_string($input['postcode']));
    ow_reply(zone_quote($input['skus'], $input['postcode']));
} catch (Throwable $error) {
    ow_reply(['rejected'=>true]);
}
