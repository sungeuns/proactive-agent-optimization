<?php
/**
 * Synthetic KR sample for one approved product. Run in a fresh, local WP-CLI
 * process. The publisher chooses public samples and checks its revision before
 * and after collecting them. No customer input, checkout or stored cart.
 * Store API request and receipt checks adapted from tools/lantern_guest.php.
 */
if (PHP_SAPI !== 'cli' || !defined('WP_CLI') || WP_CLI !== true || !defined('ABSPATH')) exit(2);

function ow_route_cart_check($ok): void {
    if (!$ok) throw new RuntimeException('Unconfirmed guest estimate');
}

function ow_route_cart_ms(): int {
    return (int) floor(microtime(true) * 1000);
}

function ow_route_cart_product(int $id, string $sku): int {
    $p = wc_get_product($id);
    $post = get_post($id);
    ow_route_cart_check($p instanceof WC_Product_Simple && $p->is_type('simple')
        && $p->get_id() === $id && $p->get_sku() === $sku && $post && $post->post_type === 'product'
        && $post->post_status === 'publish' && $post->post_password === ''
        && $p->get_catalog_visibility() === 'visible' && $p->is_visible() && $p->needs_shipping()
        && $p->is_purchasable() && $p->is_in_stock() && $p->has_enough_stock(1)
        && !$p->is_on_backorder(1) && !$p->get_shipping_class_id() && $p->get_tax_status() === 'none');
    $price = $p->get_price();
    ow_route_cart_check(OfferWatch\Tag\won($price) && $price !== '0'
        && $price === ($p->is_on_sale() ? $p->get_sale_price() : $p->get_regular_price()));
    return (int) $price;
}

/** Derive the zone from the returned destination. Reject an unrelated rate even at the same price. */
function ow_route_cart_zone(array $package, array $rate, int $unit): int {
    $match = WC_Shipping_Zones::get_zone_matching_package($package);
    $zone = $match->get_id();
    $methods = $match->get_shipping_methods(true);
    $instance = $rate['instance_id'];
    $method = $rate['method_id'];
    ow_route_cart_check(is_int($zone) && $zone >= 0 && is_int($instance) && $instance > 0
        && $instance < 1000000000000 && isset($methods[$instance]) && $rate['selected'] === true
        && in_array($method, ['flat_rate', 'free_shipping'], true)
        && $rate['rate_id'] === $method . ':' . $instance
        && OfferWatch\Tag\won($rate['price']) && $rate['taxes'] === '0');
    $chosen = $methods[$instance];
    ow_route_cart_check($chosen->id === $method && $chosen->get_instance_id() === $instance
        && $chosen->get_rate_id() === $rate['rate_id'] && $chosen->enabled === 'yes');
    $settings = get_option($chosen->get_instance_option_key());
    ow_route_cart_check(is_array($settings));
    if ($method === 'flat_rate') {
        ow_route_cart_check(get_class($chosen) === 'WC_Shipping_Flat_Rate'
            && $settings['tax_status'] === 'none' && $settings['cost'] === $rate['price']);
    } else {
        ow_route_cart_check(get_class($chosen) === 'WC_Shipping_Free_Shipping' && $rate['price'] === '0'
            && ($settings['requires'] === '' || ($settings['requires'] === 'min_amount'
            && OfferWatch\Tag\won($settings['min_amount']) && $unit >= (int) $settings['min_amount'])));
    }
    return $zone;
}

function ow_route_cart_address(array $place, string $sample): void {
    ow_route_cart_check($place['country'] === 'KR' && $place['postcode'] === $sample);
    unset($place['country'], $place['postcode']);
    foreach ($place as $value) ow_route_cart_check($value === '');
}

function ow_route_cart_receipt(array $body, int $id, string $sku, string $sample, int $unit): array {
    ow_route_cart_check($body['items_count'] === 1 && count($body['items']) === 1
        && $body['needs_shipping'] === true && $body['has_calculated_shipping'] === true
        && count($body['shipping_rates']) === 1);
    $item = $body['items'][0];
    $package = $body['shipping_rates'][0];
    ow_route_cart_address($package['destination'], $sample);
    ow_route_cart_check($item['quantity'] === 1 && $item['id'] === $id && $item['sku'] === $sku
        && $item['show_backorder_badge'] === false && $item['variation'] === [] && $item['item_data'] === []
        && $package['package_id'] === 0
        && count($package['items']) === 1 && $package['items'][0]['quantity'] === 1
        && is_string($item['key']) && $item['key'] !== '' && $package['items'][0]['key'] === $item['key']
        && count($package['shipping_rates']) === 1);
    $line = $item['totals'];
    $total = $body['totals'];
    $rate = $package['shipping_rates'][0];
    foreach ([$line, $total, $rate] as $money) {
        ow_route_cart_check($money['currency_code'] === 'KRW' && $money['currency_minor_unit'] === 0);
    }
    $zone = ow_route_cart_zone($package, $rate, $unit);
    $amount = $unit + (int) $rate['price'];
    ow_route_cart_check($amount < 1000000000000 && $total['total_shipping'] === $rate['price']
        && $total['total_price'] === (string) $amount
        && $line['line_total'] === (string) $unit && $line['line_subtotal'] === $line['line_total']
        && $line['line_total_tax'] === '0' && $line['line_subtotal_tax'] === '0'
        && $total['total_items'] === $line['line_total'] && $total['tax_lines'] === []);
    foreach (['items_tax', 'fees', 'fees_tax', 'discount', 'discount_tax', 'shipping_tax', 'tax'] as $key) {
        ow_route_cart_check($total['total_' . $key] === '0');
    }
    $pick = static fn($row, $keys) => array_intersect_key($row, array_flip(explode(' ', $keys)));
    return [$zone, [
        'id' => $item['id'], 'sku' => $item['sku'], 'quantity' => $item['quantity'],
        'unit' => $line['line_total'], 'address_matches' => true, 'errors' => $body['errors'],
        'has_calculated_shipping' => true, 'needs_shipping' => true,
        'totals' => $pick($total, 'currency_code currency_minor_unit total_price total_shipping total_fees total_tax'),
        'packages' => [['id' => 0, 'rates' => [
            $pick($rate, 'rate_id method_id price taxes selected currency_code currency_minor_unit'),
        ]]],
    ]];
}

function ow_route_cart_run(array $args): array {
    ow_route_cart_check(count($args) === 3 && !get_current_user_id() && !$_COOKIE && !$_POST && !$_GET
        && wp_get_environment_type() === 'local' && WP_HTTP_BLOCK_EXTERNAL && DISABLE_WP_CRON
        && !WC()->session->has_session() && WC()->customer->get_id() === 0 && WC()->cart->is_empty());
    foreach (['HTTP_AUTHORIZATION','REDIRECT_HTTP_AUTHORIZATION','PHP_AUTH_USER','HTTP_COOKIE',
        'HTTP_CART_TOKEN','HTTP_NONCE','HTTP_X_WP_NONCE'] as $key) ow_route_cart_check(!isset($_SERVER[$key]));
    [$key, $sku, $sample] = $args;
    ow_route_cart_check(is_string($key) && preg_match('/^[1-9][0-9]{0,11}$/D', $key)
        && is_string($sku) && $sku !== '0' && preg_match('/^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/D', $sku)
        && is_string($sample) && preg_match('/^[0-9]{5}$/D', $sample));
    $id = (int) $key;
    add_filter('pre_http_request', static fn() => new WP_Error('offline'), PHP_INT_MAX);
    add_filter('pre_wp_mail', '__return_true', PHP_INT_MAX);
    $plugins = get_option('active_plugins');
    sort($plugins, SORT_STRING);
    ow_route_cart_check($plugins === ['offerwatch-tag/offerwatch-tag.php', 'woocommerce/woocommerce.php']
        && !wp_get_mu_plugins() && !wp_using_ext_object_cache() && !is_multisite()
        && get_option('woocommerce_coming_soon') !== 'yes' && !OfferWatch\Tag\custom_rates()
        && get_woocommerce_currency() === 'KRW' && wc_get_price_decimals() === 0 && wc_shipping_enabled()
        && isset(WC()->countries->get_shipping_countries()['KR'], WC()->countries->get_allowed_countries()['KR']));
    $scope = OfferWatch\Tag\tap_scope($id);
    ow_route_cart_check($scope && $scope[0] === $id && $scope[1] === $sku
        && true === (OFFERWATCH_TAG['route'] ?? false));
    $series = $scope[2];
    $unit = ow_route_cart_product($id, $sku);
    $nonce = null;
    $sizes = [];
    $request = static function ($suffix, $payload = null) use (&$nonce, &$sizes, $sample) {
        $r = new WP_REST_Request($payload ? 'POST' : 'GET', '/wc/store/v1/cart' . $suffix);
        if ($payload) {
            ow_route_cart_check(is_string($nonce) && $nonce !== '');
            $r->set_header('Nonce', $nonce);
            $r->set_header('Content-Type', 'application/json');
            $r->set_body(wp_json_encode($payload));
        }
        $res = rest_do_request($r);
        ow_route_cart_check($res->get_status() === ($suffix === '/add-item' ? 201 : 200));
        $nonce = $res->get_headers()['Nonce'] ?? null;
        $raw = wp_json_encode($res->get_data());
        $sizes[] = strlen($raw);
        $body = json_decode($raw, true, 64, JSON_THROW_ON_ERROR);
        ow_route_cart_check($body['errors'] === [] && $body['coupons'] === [] && $body['fees'] === []
            && !get_current_user_id() && WC()->customer->get_id() === 0);
        if ($suffix !== '/add-item') ow_route_cart_check($body['items_count'] === 0 && $body['items'] === []);
        if ($payload) {
            ow_route_cart_address($body['shipping_address'], $sample);
            ow_route_cart_address($body['billing_address'], $sample);
        }
        return $body;
    };
    $hook = 'internal_woocommerce_cart_item_added_from_user_request';
    ow_route_cart_check(!did_action($hook));
    $at = ow_route_cart_ms();
    try {
        $request('');
        $addr = ['country'=>'KR', 'postcode'=>$sample, 'city'=>'', 'state'=>''];
        $request('/update-customer', ['shipping_address'=>$addr, 'billing_address'=>$addr]);
        $body = $request('/add-item', ['id'=>$id, 'quantity'=>1]);
        [$zone, $cart] = ow_route_cart_receipt($body, $id, $sku, $sample, $unit);
    } finally {
        // Only the fresh, initially empty guest may be discarded.
        if (!get_current_user_id() && WC()->customer->get_id() === 0) WC()->session->destroy_session();
    }
    $adds = did_action($hook);
    ow_route_cart_check($adds === 1 && OfferWatch\Tag\tap_scope($id) === $scope);
    $queries = get_num_queries();
    $end = ow_route_cart_ms();
    ow_route_cart_check($at <= $end && $end < $scope[3] * 1000);
    return compact('cart', 'at', 'end', 'queries', 'sizes', 'adds', 'series', 'zone', 'sample');
}

ob_start();
try {
    $reply = json_encode(ow_route_cart_run($args), JSON_THROW_ON_ERROR);
    ow_route_cart_check(ob_get_contents() === '');
    ob_end_clean();
    echo $reply, "\n";
} catch (Throwable $e) {
    ob_end_clean();
    fwrite(STDERR, "Hold. No verified guest quote.\n");
    exit(2);
}
