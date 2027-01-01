<?php
/** Local callback harness. No WordPress bootstrap, database, HTTP or account. */
declare(strict_types=1);

namespace Automattic\WooCommerce\StoreApi\Schemas\V1 {
    if ($argv[1] !== 'no-schema') {
        final class ProductSchema { const IDENTIFIER = 'product'; }
    }
}

namespace {
    const ABSPATH = 'mock', ARRAY_A = 'array';
    $case = $argv[1];
    $checks = 0;
    $filters = [];
    $schema = null;
    $user = 0;
    $currency = 'KRW';
    $decimals = 0;
    $_SERVER = $_POST = $_COOKIE = [];

    function verify(bool $condition, string $name): void {
        global $checks;
        if (!$condition) throw new RuntimeException($name);
        ++$checks;
    }

    if ($case !== 'no-api') {
        function woocommerce_store_api_register_endpoint_data($options) {
            global $schema, $case;
            $schema = $options;
            return $case !== 'api-failed';
        }
    }
    function add_filter($hook, $callback, $priority, $args) {
        global $filters;
        $filters[$hook] = $callback;
    }
    function get_current_user_id() { return $GLOBALS['user']; }
    function get_woocommerce_currency() { return $GLOBALS['currency']; }
    function wc_get_price_decimals() { return $GLOBALS['decimals']; }
    function get_post($id) { return $GLOBALS['post']; }

    final class WP_Post {
        public $post_type = 'product', $post_status = 'publish', $post_password = '';
    }
    final class WP_REST_Request {
        public $method = 'GET', $route = '/wc/store/v1/products';
        public $headers = ['x-offerwatch-check' => '0123456789abcdef0123456789abcdef'];
        public $params = [];
        function get_method() { return $this->method; }
        function get_route() { return $this->route; }
        function get_header($name) { return $this->headers[$name] ?? null; }
        function get_param($name) { return $this->params[$name] ?? null; }
    }
    final class WC_Product_Simple {
        public $id = 4, $sku = 'WX-4', $view = 'WX-4', $type = 'simple';
        public $status = 'publish', $visibility = 'visible', $stock = 'instock';
        public $available = true, $purchasable = true, $enough = true;
        public $backorder = false, $discount = true;
        function get_id() { return $this->id; }
        function get_sku($mode='view') { return $mode === 'edit' ? $this->sku : $this->view; }
        function get_type() { return $this->type; }
        function get_status($mode) { return $this->status; }
        function get_catalog_visibility($mode) { return $this->visibility; }
        function get_stock_status($mode) { return $this->stock; }
        function is_in_stock() { return $this->available; }
        function is_purchasable() { return $this->purchasable; }
        function has_enough_stock($quantity) { return $quantity === 1 && $this->enough; }
        function is_on_backorder($quantity) { return $this->backorder; }
        function is_on_sale() { return $this->discount; }
    }

    require dirname(__DIR__) . '/tools/offerwatch_catch_renew.php';
    $approved = [4 => 'WX-4', 5 => 'WX-5'];
    $row = ['id' => 4, 'unit' => 120000, 'from_ms' => 3100, 'to_ms' => 3180];
    $regular = ['WX-4' => $row];
    $post = new WP_Post();
    $product = new WC_Product_Simple();
    $request = new WP_REST_Request();

    function exercise(): void {
        global $case, $approved, $regular, $row, $filters, $schema, $product, $post, $request;
        if (in_array($case, ['no-api','no-schema','api-failed'], true)) {
            verify(!OfferWatch_Renew::register($approved, $regular), 'registration failure');
            verify(!$filters, 'no filters after registration failure');
            return;
        }
        if ($case === 'validate') {
            foreach ([[], [0 => 'WX-4'], [-4 => 'WX-4'], ['04' => 'WX-4'],
                      [9007199254740992 => 'WX-4'], [4 => 'WX-4', 5 => 'wx-4'],
                      [4 => '0'], [4 => 'a b'], [4 => str_repeat('a', 65)],
                      array_combine(range(1, 101), array_map('strval', range(1, 101)))] as $map) {
                verify(!OfferWatch_Renew::register($map, []), 'invalid approved group');
            }
            foreach ($row as $field => $value) {
                foreach ([null, (string)$value, (float)$value, true, 0, -1, []] as $bad) {
                    $changed = [$field => $bad] + $row;
                    verify(!OfferWatch_Renew::register($approved, ['WX-4' => $changed]), "invalid $field");
                }
            }
            foreach ([['id' => 5], ['unit' => 100000000000], ['to_ms' => 3099],
                      ['to_ms' => 4101], ['from_ms' => 4102444800000, 'to_ms' => 4102444800001],
                      ['customer' => 'private']] as $change) {
                verify(!OfferWatch_Renew::register($approved, ['WX-4' => $change + $row]), 'wrong proof');
            }
            verify(!OfferWatch_Renew::register($approved, ['WX-5' => $row]), 'moved sku');
            verify(!$filters && $schema === null, 'invalid records created no public callbacks');
            verify(OfferWatch_Renew::register($approved, []), 'empty history permitted');
            $full = array_combine(range(1, 100), array_map('strval', range(1, 100)));
            verify(OfferWatch_Renew::register($full, [4 => $row]), '100 products and numeric SKU');
            verify(OfferWatch_Renew::register($approved, ['WX-4' => ['unit' => 99999999999,
                'to_ms' => 4100] + $row]), 'inclusive limits');
            return;
        }

        $future = ['id' => 5, 'from_ms' => 4102444799900, 'to_ms' => 4102444800000] + $row;
        if ($case === 'products') $regular['WX-5'] = $future;
        verify(OfferWatch_Renew::register($approved, $regular), 'valid registration');
        verify($schema['endpoint'] === 'product' && $schema['namespace'] === 'offerwatch_renew',
            'correct product scope');
        $field = ['type' => 'integer', 'readonly' => true, 'context' => ['view']];
        verify($schema['schema_callback']() === array_fill_keys(array_keys($row), $field), 'public schema');
        $before = $filters['rest_request_before_callbacks'];
        $after = $filters['rest_request_after_callbacks'];
        $read = $schema['data_callback'];
        verify($read($product) === [], 'no request');
        $before(null, null, $request);
        verify($read($product) === $row, 'approved product');

        if ($case === 'requests') {
            $blocked = [null, new stdClass()];
            foreach (['authorization', 'cart-token', 'cookie', 'nonce', 'x-wp-nonce'] as $name) {
                $bad = clone $request;
                $bad->headers[$name] = 'private';
                $blocked[] = $bad;
            }
            foreach ([null, '', str_repeat('A', 32), str_repeat('a', 31), str_repeat('a', 33),
                      str_repeat('b', 32)."\n", 123] as $token) {
                $bad = clone $request;
                $bad->headers['x-offerwatch-check'] = $token;
                $blocked[] = $bad;
            }
            foreach (['/wc/store/v1/cart', '/wc/store/v1/products/4', '/wc/v3/products'] as $route) {
                $bad = clone $request;
                $bad->route = $route;
                $blocked[] = $bad;
            }
            $bad = clone $request;
            $bad->method = 'POST';
            $blocked[] = $bad;
            foreach ($blocked as $bad) {
                $before(null, null, $request);
                $before(null, null, $bad);
                verify($read($product) === [], 'rejected request inherited prior state');
            }
            foreach (['HTTP_AUTHORIZATION', 'HTTP_CART_TOKEN'] as $field) {
                $_SERVER[$field] = 'private';
                $before(null, null, $request);
                verify($read($product) === [], 'server credential');
                unset($_SERVER[$field]);
            }
            foreach (['_COOKIE' => ['a' => 1], '_POST' => ['a' => 1], 'user' => 1] as $field => $private) {
                $before(null, null, $request);
                $old = $GLOBALS[$field];
                $GLOBALS[$field] = $private;
                verify($read($product) === [], 'became private while active');
                $before(null, null, $request);
                $GLOBALS[$field] = $old;
                verify($read($product) === [], 'private request activated');
            }
            verify($before('error', null, $request) === 'error' && !$read($product), 'prior error');
            $before(null, null, $request);
            verify($after('done', null, $request) === 'done' && !$read($product), 'request ended');
        } elseif ($case === 'public') {
            // The check is public. No replay protection, identity or query binding is implied.
            foreach (['WX-4', 'WX-4,WX-5'] as $scope) {
                $after(null, null, $request);
                $again = clone $request;
                $again->params['sku'] = $scope;
                $before(null, null, $again);
                verify($read($product) === $row, 'public token can be reused');
                $other = clone $product;
                $other->id = 5;
                $other->sku = $other->view = 'WX-5';
                verify($read($other) === [], 'no record for other SKU');
                $other->id = 6;
                $other->sku = $other->view = 'WX-6';
                verify($read($other) === [], 'unapproved product');
            }
            $after(null, null, $request);
            $arbitrary = new WP_REST_Request();
            $arbitrary->headers['x-offerwatch-check'] = str_repeat('0', 32);
            $before(null, null, $arbitrary);
            verify($read($product) === $row, 'any well-formed check may read public data');
        } elseif ($case === 'products') {
            verify($read(new stdClass()) === [], 'unsupported product');
            foreach (['id' => 99, 'sku' => 'new', 'view' => 'new', 'type' => 'variable',
                      'status' => 'private', 'visibility' => 'hidden', 'stock' => 'outofstock',
                      'available' => false, 'purchasable' => false, 'enough' => false,
                      'backorder' => true, 'discount' => false] as $key => $value) {
                $bad = clone $product;
                $bad->$key = $value;
                verify($read($bad) === [], "product $key");
            }
            $bad = clone $product;
            $bad->id = 5;
            $bad->sku = $bad->view = 'WX-5';
            verify(!$read($bad), 'future observation');
            foreach (['post_status' => 'private', 'post_type' => 'post', 'post_password' => 'test'] as $key => $value) {
                $post = new WP_Post();
                $post->$key = $value;
                verify($read($product) === [], "post $key");
            }
            $post = null;
            verify(!$read($product), 'missing post');
            $post = new WP_Post();
            $GLOBALS['currency'] = 'USD';
            verify(!$read($product), 'wrong currency');
            $GLOBALS['currency'] = 'KRW';
            $GLOBALS['decimals'] = 2;
            verify(!$read($product), 'fractional money');
        } else {
            throw new RuntimeException('unknown test');
        }
    }
    exercise();
    echo json_encode(['case' => $case, 'checks' => $checks], JSON_THROW_ON_ERROR);
}
