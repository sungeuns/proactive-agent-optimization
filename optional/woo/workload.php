<?php
/** Disposable WC CLI lab only. No public route, no checkout, one guest and coupon. */
require_once __DIR__ . '/terms_signal.php';
require_once __DIR__ . '/prices.php';
require_once __DIR__ . '/rest.php';
offerwatch_patch_guard();

function ow_workload_cpu(): int {
    $r = getrusage();
    return ($r['ru_utime.tv_sec'] + $r['ru_stime.tv_sec']) * 1000000
        + $r['ru_utime.tv_usec'] + $r['ru_stime.tv_usec'];
}

function ow_workload_existing(int $id, string $path): array {
    // The session is minted by the isolated fixture. Never return a token or raw cart.
    if (!is_file($path)) throw new RuntimeException('Missing lab cart');
    $_SERVER['HTTP_CART_TOKEN'] = file_get_contents($path);
    $response = rest_do_request(new WP_REST_Request('GET', '/wc/store/v1/cart'));
    $data = json_decode(wp_json_encode($response->get_data()), true, 64, JSON_THROW_ON_ERROR);
    $amounts = $data['totals'] ?? [];
    $dest = $data['shipping_address'] ?? [];
    if ($response->get_status() !== 200 || !empty($data['errors'])
        || $data['items_count'] !== 1 || $data['items'][0]['id'] !== $id
        || $data['items'][0]['sku'] !== 'UTC' || $data['items'][0]['quantity'] !== 1
        || array_column($data['coupons'], 'code') !== ['save10']
        || $dest['country'] !== 'KR' || $dest['postcode'] !== '04524'
        || !$data['needs_shipping'] || !$data['has_calculated_shipping']
        || count($data['shipping_rates']) !== 1
        || count(array_filter($data['shipping_rates'][0]['shipping_rates'], static fn($r) => $r['selected'] === true)) !== 1
        || $amounts['currency_code'] !== 'KRW' || $amounts['currency_minor_unit'] !== 0
        || $amounts['total_tax'] !== '0' || $amounts['total_discount'] !== '10000'
        || !ctype_digit($amounts['total_price']) || !ctype_digit($amounts['total_shipping'])) {
        throw new RuntimeException('Invalid persisted guest response');
    }
    return ['total'=>(int)$amounts['total_price'], 'shipping'=>(int)$amounts['total_shipping']];
}

function ow_workload(array $input): never {
    global $wpdb;
    $op = $input['op'];
    $id = $input['id'];
    if (get_current_user_id() !== 0 || !is_int($id) || $id < 1 || !WP_HTTP_BLOCK_EXTERNAL) {
        throw new RuntimeException('Expected synthetic user and product');
    }
    if ($op === 'session_count') {
        // Count distinct local carts without returning any identifiers.
        $handles = [];
        for ($i = 0; $i < 100; ++$i) {
            $file = getcwd().'/private-cart-'.$i;
            if (is_file($file)) $handles[] = file_get_contents($file);
        }
        ow_reply(['handles'=>count(array_unique($handles)),
            'sessions'=>(int)$wpdb->get_var("SELECT COUNT(DISTINCT session_key) FROM {$wpdb->prefix}woocommerce_sessions")]);
    }
    $path = getcwd().'/private-cart';
    if (array_key_exists('slot', $input)) {
        $slot = $input['slot'];
        if (!is_int($slot) || $slot < 0 || $slot >= 100 ||
            !in_array($op, ['prime', 'resume'], true)) {
            throw new RuntimeException('Invalid synthetic session slot');
        }
        $path .= '-'.$slot;
    }
    $dispatches = 0;
    $token = null;
    add_filter('rest_request_after_callbacks', static function ($result, $handler, $req)
        use (&$dispatches, &$token, $op) {
        ++$dispatches;
        if ($op === 'prime' && $req->get_route() === '/wc/store/v1/cart/apply-coupon') {
            $token = $result->get_headers()['Cart-Token'] ?? null;
        }
        return $result;
    }, 500, 3);
    $initial = $wpdb->num_queries;
    $cpu = ow_workload_cpu();
    $out = ['op'=>$op, 'boot_sql'=>$initial];
    if (in_array($op, ['price', 'attached', 'single_attached'], true)) {
        $list = ow_prices_read($op === 'single_attached' ? ['op'=>'native', 'ids'=>[$id]] : ['op'=>'read']);
        if ($list['status'] !== 200 || $list['batches'] !== 1) throw new RuntimeException('No price list');
        if ($op === 'single_attached') {
            $item = $list['data'][0];
            $out['item'] = [$item['id'], $item['sku'], (int)((array)$item['prices'])['price'],
                (int)($item['is_in_stock'] && $item['is_purchasable'] && !$item['is_on_backorder'])];
        } else {
            $rows = $list['data']['items'];
            if (count($rows) !== 100) throw new RuntimeException('Incomplete public list');
            $out['rows_sha256'] = hash('sha256', wp_json_encode($rows));
            $out['item'] = $rows[99];
            if ($op === 'attached' && ($input['include_public'] ?? false) === true) {
                $out['public'] = $list['data'];
            }
        }
    } elseif ($op === 'fresh' || $op === 'prime') {
        $cart = offerwatch_rest($id, ['coupon'=>'save10']);
        if ($cart['status'] !== 'ready' || $cart['sku'] !== 'UTC' ||
            $cart['tax'] !== 0 || $cart['discount'] !== 10000 || !$cart['coupon_applied']) {
            throw new RuntimeException('Invalid fresh cart');
        }
        $out['quote'] = ['total'=>$cart['total'], 'shipping'=>$cart['shipping']];
        if ($op === 'prime') {
            if (!$token || !file_put_contents($path, $token)) throw new RuntimeException('Missing lab session');
            chmod($path, 0600);
        }
    } elseif ($op === 'resume') {
        $out['quote'] = ow_workload_existing($id, $path);
    } elseif ($op !== 'terms') {
        throw new RuntimeException('Unknown operation');
    }
    if (in_array($op, ['terms', 'attached', 'single_attached'], true)) {
        $before = $wpdb->num_queries;
        $then = hrtime(true);
        $out['terms'] = ow_terms_signal();
        $out['terms_bytes'] = strlen(wp_json_encode($out['terms']));
        $out['terms_ns'] = hrtime(true) - $then;
        $out['terms_sql'] = $wpdb->num_queries - $before;
    }
    $out['body_cpu_us'] = ow_workload_cpu() - $cpu;
    $out['dispatches'] = $dispatches;
    $out['body_sql'] = $wpdb->num_queries - $initial;
    // Run after WP shutdown so that the cart session write is in the SQL count.
    register_shutdown_function(static function () use ($out) {
        global $wpdb;
        if (!did_action('shutdown')) throw new RuntimeException('Missing shutdown');
        $out['sql'] = $wpdb->num_queries;
        $out['cpu_us'] = ow_workload_cpu();
        echo json_encode($out, JSON_THROW_ON_ERROR)."\n";
    });
    exit(0);
}
