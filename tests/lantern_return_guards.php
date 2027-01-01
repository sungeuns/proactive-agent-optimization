<?php
/** PHP 8.2+ isolated boundary tests. No WordPress installation, database or network. */
declare(strict_types=1);

namespace OfferWatch\ReturnPage {
    // Inject the clock only into the renderer. Move it during the last lookup.
    function time(): int { return $GLOBALS['now']; }
}

namespace {
use const OfferWatch\ReturnPage\{FIELDS, MARKER};
use function OfferWatch\ReturnPage\{digest, guest, prepare};

if (PHP_SAPI !== 'cli' || defined('ABSPATH') || realpath($_SERVER['SCRIPT_FILENAME']) !== __FILE__) exit(1);
const ABSPATH = __DIR__ . '/';
const WC_VERSION = '11.4.1';
const DAY_IN_SECONDS = 86400;
const REST_REQUEST = true;
const START = 1800000000;
const END = START + 3600;

function check(bool $pass, string $message): void {
    if (!$pass) throw new RuntimeException($message);
}

function add_filter(string $tag, callable $callback, int $priority, int $args): void {
    check($tag === 'rest_prepare_page' && $args === 3, 'Unexpected hook');
    $GLOBALS['hook'] = $callback;
}

require dirname(__DIR__) . '/woocommerce/offerwatch-return/offerwatch-return.php';
check(($hook ?? null) === 'OfferWatch\ReturnPage\prepare', 'Filter missing');
$now = START;
$wp_version = '7.2';
$env = ['local', false, true, 'KRW', 0, false, 0];
function wp_get_environment_type() { return $GLOBALS['env'][0]; }
function is_multisite() { return $GLOBALS['env'][1]; }
function wc_coupons_enabled() { return $GLOBALS['env'][2]; }
function get_woocommerce_currency() { return $GLOBALS['env'][3]; }
function wc_get_price_decimals() { return $GLOBALS['env'][4]; }
function wp_using_ext_object_cache() { return $GLOBALS['env'][5]; }
function get_current_user_id() { return $GLOBALS['env'][6]; }
function home_url(): string { return 'http://offerwatch.invalid'; }

class WP_Post {
    public $ID = 800, $post_type = 'page', $post_name = 'ow-public', $post_status = 'publish',
        $post_password = '', $post_content = MARKER, $post_title = '';
}
class WP_REST_Request {
    public $method = 'GET', $route = '/wp/v2/pages/800', $body = '', $params = ['_fields' => FIELDS], $headers = [];
    function get_method() { return $this->method; }
    function get_route() { return $this->route; }
    function get_body() { return $this->body; }
    function get_query_params() { return $this->params; }
    function get_header($name) { return $this->headers[$name] ?? null; }
}
class WP_REST_Response {
    public $headers = [], $status = 200, $data = ['id' => 800, 'slug' => 'ow-public', 'status' => 'publish',
        'link' => 'http://offerwatch.invalid/?page_id=800', 'content' => ['rendered' => MARKER, 'protected' => false]];
    function get_status() { return $this->status; }
    function get_data() { return $this->data; }
    function set_data($data) { $this->data = $data; }
    function header($key, $value) { $this->headers[$key] = $value; }
}
$_COOKIE = [];
$_GET = ['_fields' => FIELDS];
$_SERVER['REQUEST_METHOD'] = 'GET';
$_SERVER['REQUEST_URI'] = '/wp-json/wp/v2/pages/800?_fields=' . FIELDS;

function policy(int $products = 2, int $coupons = 2, int $links = 3): array {
    global $catalog, $records, $lookup, $meta;
    $catalog = $records = $lookup = $meta = [];
    for ($i = 1; $i <= $products; ++$i) $catalog[$i] = 'TEA-' . $i;
    // Give each coupon one member, then fill the earliest coupons. Reverse order on disk.
    $extra = $links - $coupons;
    $offers = [];
    for ($i = 1; $i <= $coupons; ++$i) {
        $id = 1000 + $i;
        $code = sprintf('SALE%04d', $i);
        $offers[$id] = [$code, 10000, END];
        $lookup[$code] = $id;
        $length = min($products, $extra + 1);
        $extra -= $length - 1;
        $members = range($length, 1);
        $meta[$id]['product_ids'] = [implode(',', $members)];
        $records[$id] = ['id' => $id, 'code' => strtolower($code), 'discount_type' => 'fixed_cart',
            'product_ids' => $members, 'amount' => '10000', 'date_expires' => new DateTimeImmutable('@' . END),
            'individual_use' => true];
    }
    check($extra === 0, 'Impossible fixture');
    return ['home' => home_url(), 'page' => 800, 'slug' => 'ow-public', 'publish_all_pairs' => true,
        'issued' => START, 'until' => START + 600, 'products' => $catalog, 'coupons' => $offers];
}
function get_post($id) {
    $p = new WP_Post();
    $p->ID = $id;
    $p->post_type = $id > 1000 ? 'shop_coupon' : 'product';
    $p->post_title = $GLOBALS['records'][$id]['code'] ?? '';
    foreach ($GLOBALS['overrides'][$id] ?? [] as $k => $v) $p->$k = $v;
    return $p;
}
function get_post_meta($id, $key, $single) { return $GLOBALS['meta'][$id][$key] ?? ($single ? '' : []); }
function wc_get_coupon_id_by_code($code) { return $GLOBALS['resolved'] ?? $GLOBALS['lookup'][$code]; }
$wpdb = new class {
    public $posts = 'ow_posts', $matches = null;
    function prepare($sql, $code) {
        check(str_contains($sql, '%s') && str_contains($sql, 'LIMIT 2'), 'Unbounded lookup');
        return $code;
    }
    function get_col($code) { return $this->matches ?? [(string) $GLOBALS['lookup'][$code]]; }
};
class WC_Coupon {
    function __construct(private int $id) {}
    function __call($name, $args) { return $GLOBALS['records'][$this->id][substr($name, 4)] ?? false; }
}
function wc_get_product($id) {
    if (isset($GLOBALS['advance'])) $GLOBALS['now'] = $GLOBALS['advance'];
    if (!empty($GLOBALS['failure'])) throw new RuntimeException('Private diagnostic');
    return new class($id) {
        function __construct(private int $id) {}
        function get_id() { return $this->id; }
        function get_sku() { return $GLOBALS['catalog'][$this->id]; }
        function get_catalog_visibility() { return $GLOBALS['visibility'] ?? 'visible'; }
        function is_visible() { return $GLOBALS['visible'] ?? true; }
        function is_type($type) { return $type === ($GLOBALS['type'] ?? 'simple'); }
    };
}

$cfg = policy();
$page = new WP_Post();
$request = new WP_REST_Request();
$mode = $argv[1] ?? '';
if ($mode === 'guest') {
    check(guest($request, $page, $cfg), 'Anonymous direct request rejected');
    foreach (['production', true, false, 'USD', 2, true, 2] as $i => $bad) {
        $old = $env[$i];
        $env[$i] = $bad;
        check(!guest($request, $page, $cfg), "Environment $i");
        $env[$i] = $old;
    }
    $wp_version = '7.1';
    check(!guest($request, $page, $cfg), 'WordPress version');
    $wp_version = '7.2';
    foreach (['Authorization', 'Cookie', 'Nonce', 'X-WP-Nonce', 'Cart-Token'] as $header) {
        $request->headers = [$header => 'synthetic'];
        check(!guest($request, $page, $cfg), $header);
    }
    $request->headers = [];
    foreach (['PHP_AUTH_USER', 'HTTP_AUTHORIZATION', 'REDIRECT_HTTP_AUTHORIZATION'] as $header) {
        $_SERVER[$header] = 'synthetic';
        check(!guest($request, $page, $cfg), $header);
        unset($_SERVER[$header]);
    }
    $_COOKIE = ['session' => 'synthetic'];
    check(!guest($request, $page, $cfg), 'Cookie');
    $_COOKIE = [];
    foreach (['REQUEST_METHOD' => 'POST', 'REQUEST_URI' => '/wp-json/batch/v1'] as $key => $bad) {
        $was = $_SERVER[$key];
        $_SERVER[$key] = $bad;
        check(!guest($request, $page, $cfg), 'Internal REST request');
        $_SERVER[$key] = $was;
    }
    $_GET['context'] = 'edit';
    check(!guest($request, $page, $cfg), 'Unexpected HTTP query');
    unset($_GET['context']);
    foreach (['method' => 'POST', 'route' => '/wp/v2/pages', 'body' => '1', 'params' => $_GET + ['extra' => 1]] as $k => $v) {
        $q = clone $request;
        $q->$k = $v;
        check(!guest($q, $page, $cfg), $k);
    }
    foreach (['ID' => 801, 'post_name' => 'other', 'post_password' => 'x', 'post_content' => MARKER . ' ',
              'post_status' => 'private', 'post_type' => 'post'] as $k => $v) {
        $p = clone $page;
        $p->$k = $v;
        check(!guest($request, $p, $cfg), $k);
    }
    foreach (['home' => 'https://other.invalid', 'page' => '800', 'slug' => 'wrong'] as $k => $v) {
        check(!guest($request, $page, array_replace($cfg, [$k => $v])), $k);
    }
    check(guest($request, $page, $cfg), 'Guest control');
    define('WP_CACHE', true);
    check(!guest($request, $page, $cfg), 'Page cache');
} elseif ($mode === 'policy') {
    foreach (['publish_all_pairs' => 1, 'issued' => START + 1, 'until' => START, 'extra' => true,
              'products' => [], 'coupons' => []] as $k => $v) {
        check(digest(array_replace($cfg, [$k => $v])) === null, $k);
    }
    check(digest(array_replace($cfg, ['until' => START + DAY_IN_SECONDS])) !== null, 'Exact lifetime');
    check(digest(array_replace($cfg, ['until' => START + DAY_IN_SECONDS + 1])) === null, 'Long lifetime');
    foreach ([0, '01', 1000000000, -1] as $bad) {
        $copy = $cfg;
        $copy['products'][$bad] = 'TEA-3';
        check(digest($copy) === null, 'Bad ID');
    }
    foreach (['TEA-1', 'TEA-2 ', 'TEA-2<script>', "TEA-2\n", 2] as $bad) {
        $copy = $cfg;
        $copy['products'][3] = $bad;
        check(digest($copy) === null, 'Bad unused SKU');
    }
    foreach ([[0, 'SALE0001'], [0, "SALE0002\n"], [1, '10000'], [1, 9999], [2, END + 1], [2, (string) END]] as [$i, $bad]) {
        $copy = $cfg;
        $copy['coupons'][1002][$i] = $bad;
        check(digest($copy) === null, 'Bad coupon tuple');
    }
    $advance = $cfg['until'];
    check(digest($cfg) === null, 'Expired permission during render');
    $now = START;
    $cfg['until'] = END + 1;
    $advance = END;
    check(digest($cfg) === null, 'Expired coupon during render');
    unset($advance);
    check(digest($cfg) === null, 'Expired at start');
} elseif ($mode === 'members') {
    foreach ([[], [''], ['1', '1'], ['1,1'], ['1,0'], ['1,'], ['1,x'], ['01'], ['1,2'], [['1']]] as $raw) {
        $meta[1002]['product_ids'] = $raw;
        check(digest($cfg) === null, 'Malformed or mismatching raw membership');
    }
    $cfg = policy();
    unset($cfg['products'][2]);
    check(digest($cfg) === null, 'Unapproved member');
    $cfg = policy();
    $catalog[2] = 'TEA-3';
    check(digest($cfg) === null, 'Changed SKU');
    $cfg = policy();
    foreach ([2, 1002] as $id) {
        foreach (['post_type' => 'page', 'post_status' => 'draft', 'post_password' => 'x'] as $k => $v) {
            $overrides = [$id => [$k => $v]];
            check(digest($cfg) === null, $k);
        }
    }
    unset($overrides);
    $visibility = 'hidden';
    check(digest($cfg) === null, 'Hidden');
    unset($visibility);
    $visible = false;
    check(digest($cfg) === null, 'Invisible');
    unset($visible);
    $type = 'variable';
    check(digest($cfg) === null, 'Unsupported product');
    unset($type);
    foreach ([[], ['1001', '1999'], ['1999']] as $matches) {
        $wpdb->matches = $matches;
        check(digest($cfg) === null, 'Ambiguous title lookup');
    }
    $wpdb->matches = null;
    $resolved = 1999;
    check(digest($cfg) === null, 'Cart resolves another coupon');
    unset($resolved);
    check(digest($cfg) !== null, 'Restored membership');
} elseif ($mode === 'rules') {
    $restrictions = ['free_shipping', 'virtual', 'minimum_amount', 'maximum_amount', 'exclude_sale_items',
        'limit_usage_to_x_items', 'usage_limit', 'usage_limit_per_user', 'email_restrictions', 'excluded_product_ids',
        'product_categories', 'excluded_product_categories'];
    foreach (array_fill_keys($restrictions, true) + ['individual_use' => false, 'discount_type' => 'percent',
              'amount' => '10001', 'date_expires' => false] as $key => $bad) {
        $cfg = policy();
        $records[1002][$key] = $bad;
        check(digest($cfg) === null, $key);
    }
    foreach (['product_brands', 'exclude_product_brands'] as $key) {
        $cfg = policy();
        $meta[1002][$key] = [1];
        check(digest($cfg) === null, $key);
    }
} elseif ($mode === 'limits') {
    check(digest(policy(443, 1, 1)) === null, '443 products');
    check(digest(policy(2, 152, 152)) === null, '152 coupons');
    check(digest(policy(442, 2, 451)) === null, '451 pairs');
    check(digest(policy(442, 2, 450)) !== null, '442 members on one coupon');
    $cfg = policy(442, 151, 450);
    // Add nine characters per line and one more for 269 single-use products.
    foreach ($catalog as $i => $sku) $catalog[$i] = str_repeat('X', $i >= 2 && $i <= 270 ? 10 : 9) . $sku;
    $cfg['products'] = $catalog;
    $html = digest($cfg);
    check($html !== null && substr_count($html, '<li>') === 450, 'Largest list');
    $catalog[2] = $cfg['products'][2] = 'X' . $catalog[2];
    check(digest($cfg) === null, 'One character over');
    echo $html;
} elseif ($mode === 'response') {
    function render($post, $request, $res) {
        return prepare($res, $post, $request)->get_data()['content']['rendered'];
    }
    check(render($page, $request, new WP_REST_Response()) === MARKER, 'No policy');
    define('OFFERWATCH_RETURN', $cfg);
    $res = new WP_REST_Response();
    $res->status = 403;
    check(render($page, $request, $res) === MARKER, 'Forbidden');
    $res = new WP_REST_Response();
    $res->data['content']['protected'] = true;
    check(render($page, $request, $res) === MARKER, 'Protected');
    $failure = true;
    check(render($page, $request, new WP_REST_Response()) === MARKER, 'Getter exception');
    $failure = false;
    $records[1002]['usage_limit'] = 2;
    check(render($page, $request, new WP_REST_Response()) === MARKER, 'No partial coupon list');
    unset($records[1002]['usage_limit']);
    $res = new WP_REST_Response();
    $html = render($page, $request, $res);
    check(str_contains($res->headers['Cache-Control'], 'no-store'), 'Cache policy');
    echo $html;
} else {
    throw new RuntimeException('Select a guard test');
}
}
