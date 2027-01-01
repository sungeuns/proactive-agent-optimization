<?php
// Only for the disposable local WooCommerce lab. No HTTP, users or checkout.
const LOTBELL_OPTION = '_offerwatch_lotbell_trial';
const LOTBELL_LOTS = [
    'open'   => ['yes', 1, 4, 1],
    'cap3'   => ['yes', 1, 3, 1],
    'min3'   => ['yes', 3, 4, 1],
    'even'   => ['yes', 2, 4, 2],
    'triple' => ['yes', 3, 3, 3],
    'four'   => ['yes', 4, 4, 4],
    'each2'  => ['no',  2, 2, 2],
    'each1'  => ['no',  1, 1, 1],
];
const LOTBELL_KEYS = ['combine_variations', 'min_quantity', 'max_quantity', 'group_of_quantity'];

function lotbell_guard(): void {
    if (PHP_SAPI !== 'cli' || !defined('WP_HOME') || WP_HOME !== 'http://offerwatch.invalid'
        || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || wp_get_environment_type() !== 'local'
        || get_current_user_id() !== 0 || wp_using_ext_object_cache()) {
        throw new RuntimeException('Disposable local fixture required');
    }
}

function lotbell_ids(array $ids): array {
    $out = [];
    foreach (['OW-BED','OW-Q','OW-S'] as $sku) {
        $id = $ids[$sku] ?? null;
        if (!is_int($id) || $id < 1 || in_array($id, $out, true)) {
            throw new RuntimeException('Invalid fixture IDs');
        }
        $out[$sku] = $id;
    }
    return $out;
}

// Only the synthetic writer receives a scene name. All readers use the option.
function lotbell_write(array $ids, string $rule): void {
    lotbell_guard();
    if (!isset(LOTBELL_LOTS[$rule]) && $rule !== 'other') {
        throw new InvalidArgumentException('Unrecognized fixture rule');
    }
    $row = ['ids' => lotbell_ids($ids), 'rule' => $rule];
    update_option(LOTBELL_OPTION, $row, false);
    if (!wp_cache_flush() || lotbell_state() !== $row) {
        throw new RuntimeException('Local profile write failed');
    }
}

function lotbell_state(): array {
    lotbell_guard();
    $row = get_option(LOTBELL_OPTION);
    if (!is_array($row) || !isset($row['ids'],$row['rule'])
        || lotbell_ids($row['ids']) !== $row['ids']
        || (!isset(LOTBELL_LOTS[$row['rule']]) && $row['rule'] !== 'other')) {
        throw new RuntimeException('Missing local profile');
    }
    return $row;
}

function lotbell_allows(string $rule, int $q, int $s): bool {
    if ($q < 0 || $s < 0) {
        return false;
    }
    if ($rule === 'other') {
        return $q <= 1;
    }
    [$combined, $min, $max, $group] = LOTBELL_LOTS[$rule];
    foreach ($combined === 'yes' ? [$q + $s] : [$q, $s] as $n) {
        // Only participating items count. Empty carts remain editable.
        if ($n && ($n < $min || $n > $max || $n % $group !== 0)) {
            return false;
        }
    }
    return true;
}

function lotbell_final($errors, $cart): void {
    $profile = lotbell_state();
    $ids = $profile['ids'];
    $counts = [$ids['OW-Q'] => 0, $ids['OW-S'] => 0];
    foreach ($cart->get_cart() as $line) {
        if ($line['product_id'] !== $ids['OW-BED']) {
            continue;
        }
        $vid = $line['variation_id'];
        if (!isset($counts[$vid]) || !is_int($line['quantity']) || $line['quantity'] < 1) {
            $errors->add('lotbell_quantity', 'Unexpected fixture line.');
            return;
        }
        $counts[$vid] += $line['quantity'];
    }
    if (!lotbell_allows($profile['rule'], ...array_values($counts))) {
        $code = $profile['rule'] === 'other' ? 'lotbell_foreign' : 'lotbell_quantity';
        $errors->add($code, 'Local order quantity condition not met.');
    }
}

function lotbell_fields($response, $object, $request) {
    if ($request->get_route() !== '/wc/v3/products/' . $object->get_id()) {
        return $response;
    }
    $profile = lotbell_state();
    if ($profile['ids']['OW-BED'] !== $object->get_id() || $profile['rule'] === 'other') {
        return $response;
    }
    $data = $response->get_data();
    foreach (LOTBELL_KEYS as $key) {
        if (array_key_exists($key, $data)) {
            throw new RuntimeException('Overlapping fixture field');
        }
    }
    $response->set_data($data + array_combine(LOTBELL_KEYS, LOTBELL_LOTS[$profile['rule']]));
    return $response;
}

function lotbell_install(): void {
    lotbell_guard();
    add_action('woocommerce_store_api_cart_errors', 'lotbell_final', 12, 2);
    add_filter('woocommerce_rest_prepare_product_object', 'lotbell_fields', 12, 3);
}

function lotbell_product(array $ids): ?array {
    lotbell_guard();
    if (!wp_cache_flush()) {
        throw new RuntimeException('Cannot refresh isolated shop');
    }
    $ids = lotbell_ids($ids);
    $profile = lotbell_state();
    if ($ids !== $profile['ids']) {
        throw new RuntimeException('Wrong local product');
    }
    $id = $ids['OW-BED'];
    $product = wc_get_product($id);
    $request = new WP_REST_Request('GET', '/wc/v3/products/' . $id);
    $request->set_param('id', $id);
    $request->set_param('context', 'view');
    $request->set_param('_fields', 'id,type,variations');
    // Exercise the real v3 response formatter. Do not start a server or dispatch an HTTP route.
    $response = (new WC_REST_Products_Controller())->prepare_object_for_response($product, $request);
    if (!($response instanceof WP_REST_Response) || $response->get_status() !== 200) {
        throw new RuntimeException('No local WooCommerce response');
    }
    $data = $response->get_data();
    $variations = $data['variations'] ?? null;
    $expected = [$ids['OW-Q'], $ids['OW-S']];
    if (($data['id'] ?? null) !== $id || ($data['type'] ?? null) !== 'variable'
        || !in_array($variations, [$expected, array_reverse($expected)], true)) {
        throw new RuntimeException('Unexpected WooCommerce response');
    }
    if ($profile['rule'] === 'other') {
        return null;
    }
    $out = [];
    foreach (array_merge(['id','type','variations'], LOTBELL_KEYS) as $key) {
        if (!array_key_exists($key, $data)) {
            return null;
        }
        $out[$key] = $data[$key];
    }
    $fields = array_intersect_key($out, array_flip(LOTBELL_KEYS));
    if (array_values($fields) !== LOTBELL_LOTS[$profile['rule']]) {
        return null;
    }
    return $out;
}
