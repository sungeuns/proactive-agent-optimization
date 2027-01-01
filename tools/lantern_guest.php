<?php
/** One synthetic, anonymous Store API cart in a new WP-CLI process. No checkout. */
if (PHP_SAPI !== 'cli' || !defined('WP_CLI') || WP_CLI !== true || !defined('ABSPATH')) exit(2);

function ow_guest_check($ok): void {
    if (!$ok) throw new RuntimeException('Unconfirmed guest estimate');
}

function ow_guest_ms(): int {
    return (int) floor(microtime(true) * 1000);
}

/** Read the publication and dirty token together, bypassing the request's options cache. */
function ow_guest_snapshot(int $id, array $scope, int $rev, int $expires): array {
    global $wpdb;
    $history = OfferWatch\Tag\history_name($id);
    $name = 'offerwatch_local_tap_' . $id;
    $dirty = 'offerwatch_local_tap_dirty_' . $id;
    $state = get_option($name, null);
    $signal = OfferWatch\Tag\tap_signal($id);
    $price = get_option($history, null);
    ow_guest_check($scope === OfferWatch\Tag\tap_scope($id) && $scope && $signal !== null
        && is_array($state) && is_array($price) && $price['scope'] === $scope
        && $price['rev'] === $rev && $state['history'] === $price && $state['token'] === $signal[1]
        && is_int($state['due']) && ($state['due'] === 0 || $expires < $state['due'])
        && $expires <= $scope[3] && $expires > time() && $expires <= time() + 15);
    $expected = [$history => serialize($price), $name => serialize($state)];
    if ($signal[1] !== '') $expected[$dirty] = serialize($signal);
    $rows = $wpdb->get_results($wpdb->prepare(
        "SELECT option_name,option_value FROM {$wpdb->options} WHERE option_name IN (%s,%s,%s)",
        $history, $name, $dirty
    ), ARRAY_A);
    $actual = array_column($rows, 'option_value', 'option_name');
    ksort($actual);
    ksort($expected);
    ow_guest_check(!$wpdb->last_error && $actual === $expected);
    return $state;
}

function ow_guest_address(array $place): void {
    ow_guest_check($place['country'] === 'KR' && $place['postcode'] === '04524');
    unset($place['country'], $place['postcode']);
    foreach ($place as $value) ow_guest_check($value === '');
}

function ow_guest_receipt(array $body, array $q): array {
    ow_guest_check($body['items_count'] === 1 && count($body['items']) === 1
        && $body['needs_shipping'] === true && $body['has_calculated_shipping'] === true
        && count($body['shipping_rates']) === 1);
    $item = $body['items'][0];
    $package = $body['shipping_rates'][0];
    ow_guest_address($package['destination']);
    ow_guest_check($item['quantity'] === 1 && $item['id'] === $q['id'] && $item['sku'] === $q['sku']
        && $item['show_backorder_badge'] === false && $item['variation'] === [] && $item['item_data'] === []
        && $package['package_id'] === 0
        && count($package['items']) === 1 && $package['items'][0]['quantity'] === 1
        && is_string($item['key']) && $item['key'] !== '' && $package['items'][0]['key'] === $item['key']
        && count($package['shipping_rates']) === 1);
    $line = $item['totals'];
    $total = $body['totals'];
    $rate = $package['shipping_rates'][0];
    foreach ([$line, $total, $rate] as $money) {
        ow_guest_check($money['currency_code'] === 'KRW' && $money['currency_minor_unit'] === 0);
    }
    $method = $q['threshold'] !== null && $q['unit'] >= $q['threshold'] ? 'free_shipping' : 'flat_rate';
    ow_guest_check($rate['selected'] === true && $rate['method_id'] === $method
        && preg_match('/^' . $method . ':[1-9][0-9]{0,11}$/D', $rate['rate_id'])
        && $rate['taxes'] === '0' && $rate['price'] === (string) $q['shipping']
        && $total['total_shipping'] === $rate['price'] && $total['total_price'] === (string) $q['total']
        && $line['line_total'] === (string) $q['unit'] && $line['line_subtotal'] === $line['line_total']
        && $line['line_total_tax'] === '0' && $line['line_subtotal_tax'] === '0'
        && $total['total_items'] === $line['line_total'] && $total['tax_lines'] === []);
    foreach (['items_tax', 'fees', 'fees_tax', 'discount', 'discount_tax', 'shipping_tax', 'tax'] as $key) {
        ow_guest_check($total['total_' . $key] === '0');
    }
    $pick = static fn($row, $keys) => array_intersect_key($row, array_flip(explode(' ', $keys)));
    return [
        'id' => $item['id'], 'sku' => $item['sku'], 'quantity' => $item['quantity'],
        'unit' => $line['line_total'], 'address_matches' => true, 'errors' => $body['errors'],
        'has_calculated_shipping' => true, 'needs_shipping' => true,
        'totals' => $pick($total, 'currency_code currency_minor_unit total_price total_shipping total_fees total_tax'),
        'packages' => [['id' => 0, 'rates' => [
            $pick($rate, 'rate_id method_id price taxes selected currency_code currency_minor_unit'),
        ]]],
    ];
}

function ow_guest_run(array $args): array {
    ow_guest_check(count($args) === 4 && !get_current_user_id() && !$_COOKIE && !$_POST && !$_GET
        && wp_get_environment_type() === 'local' && WP_HTTP_BLOCK_EXTERNAL && DISABLE_WP_CRON
        && !WC()->session->has_session() && WC()->customer->get_id() === 0 && WC()->cart->is_empty());
    foreach (['HTTP_AUTHORIZATION','REDIRECT_HTTP_AUTHORIZATION','PHP_AUTH_USER','HTTP_COOKIE',
        'HTTP_CART_TOKEN','HTTP_NONCE','HTTP_X_WP_NONCE'] as $key) ow_guest_check(!isset($_SERVER[$key]));
    foreach ([0, 2, 3] as $i) ow_guest_check(preg_match('/^[1-9][0-9]{0,11}$/D', $args[$i]));
    [$id, $series, $rev, $expires] = [(int) $args[0], $args[1], (int) $args[2], (int) $args[3]];
    add_filter('pre_http_request', static fn() => new WP_Error('offline'), PHP_INT_MAX);
    add_filter('pre_wp_mail', '__return_true', PHP_INT_MAX);
    $scope = OfferWatch\Tag\tap_scope($id);
    ow_guest_check($scope && $series === $scope[2]);
    $state = ow_guest_snapshot($id, $scope, $rev, $expires);
    $q = OfferWatch\Tag\estimate(wc_get_product($id));
    ow_guest_check($q && $q['id'] === $id && $q['sku'] === $scope[1]
        && $q['unit'] === $state['history']['unit'] && $q['shipping'] === $state['history']['fee']);
    $nonce = null;
    $sizes = [];
    $request = static function ($suffix, $payload = null) use (&$nonce, &$sizes) {
        $r = new WP_REST_Request($payload ? 'POST' : 'GET', '/wc/store/v1/cart' . $suffix);
        if ($payload) {
            ow_guest_check(is_string($nonce) && $nonce !== '');
            $r->set_header('Nonce', $nonce);
            $r->set_header('Content-Type', 'application/json');
            $r->set_body(wp_json_encode($payload));
        }
        $res = rest_do_request($r);
        ow_guest_check($res->get_status() === ($suffix === '/add-item' ? 201 : 200));
        $nonce = $res->get_headers()['Nonce'] ?? null;
        $raw = wp_json_encode($res->get_data());
        $sizes[] = strlen($raw);
        $body = json_decode($raw, true, 64, JSON_THROW_ON_ERROR);
        ow_guest_check($body['errors'] === [] && $body['coupons'] === [] && $body['fees'] === []
            && !get_current_user_id() && WC()->customer->get_id() === 0);
        if ($suffix !== '/add-item') ow_guest_check($body['items_count'] === 0 && $body['items'] === []);
        if ($payload) {
            ow_guest_address($body['shipping_address']);
            ow_guest_address($body['billing_address']);
        }
        return $body;
    };
    $hook = 'internal_woocommerce_cart_item_added_from_user_request';
    ow_guest_check(!did_action($hook));
    $at = ow_guest_ms();
    try {
        $request('');
        $addr = ['country'=>'KR', 'postcode'=>'04524', 'city'=>'', 'state'=>''];
        $request('/update-customer', ['shipping_address'=>$addr, 'billing_address'=>$addr]);
        $cart = ow_guest_receipt($request('/add-item', ['id'=>$id, 'quantity'=>1]), $q);
    } finally {
        // Only the fresh, initially empty guest may be discarded.
        if (!get_current_user_id() && WC()->customer->get_id() === 0) WC()->session->destroy_session();
    }
    $adds = did_action($hook);
    ow_guest_check($adds === 1 && ow_guest_snapshot($id, $scope, $rev, $expires) === $state);
    $queries = get_num_queries();
    $end = ow_guest_ms();
    ow_guest_check($at <= $end && $end < $expires * 1000);
    return compact('cart', 'at', 'end', 'queries', 'sizes', 'adds', 'series', 'rev');
}

ob_start();
try {
    $reply = json_encode(ow_guest_run($args), JSON_THROW_ON_ERROR);
    ow_guest_check(ob_get_contents() === '');
    ob_end_clean();
    echo $reply, "\n";
} catch (Throwable $e) {
    ob_end_clean();
    fwrite(STDERR, "Hold. No verified guest quote.\n");
    exit(2);
}
