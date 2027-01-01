<?php
/** CLI-only checks running beside the extracted archive. No web server or database. */
declare(strict_types=1);

namespace OfferWatch\Islands {
    function time(): int { return $GLOBALS['clock']; }
}
namespace OfferWatch\Islands\Base {
    function time(): int { return $GLOBALS['clock']; }
}
namespace {
use const OfferWatch\Islands\{INDEX, WARNING};
use const OfferWatch\Islands\Base\{FIELDS, MARKER};
use function OfferWatch\Islands\{build, fingerprint, isolate, members, prepare, render};

if (PHP_SAPI !== 'cli' || defined('ABSPATH') || realpath($_SERVER['SCRIPT_FILENAME']) !== __FILE__) exit(1);
const ABSPATH = __DIR__ . '/';
const WC_VERSION = '11.4.1';
const DAY_IN_SECONDS = 86400;
const REST_REQUEST = true;
const ARRAY_N = 'ARRAY_N';
const START = 1800000000;
const SITE = 'http://offerwatch.invalid';
function verify(bool $condition, string $test): void {
    if (!$condition) throw new LogicException($test);
}
function rejects(callable $fn, string $test): void {
    try { $fn(); } catch (RuntimeException $e) { return; }
    throw new LogicException("Expected rejection of $test");
}
function add_filter($hook, $callback, $priority, $args): void {
    $GLOBALS['hooks'][] = [$hook, $callback, $args];
}

require __DIR__ . '/offerwatch-islands/offerwatch-islands.php';
verify($hooks === [['rest_prepare_page', 'OfferWatch\Islands\prepare', 3]], 'Unexpected hooks');
$mode = $argv[1] ?? '';
if ($mode === 'graphs') {
    // 512 incidence matrices. A coupon with no active edges is retired.
    $output = '';
    for ($graph = 0; $graph < 512; ++$graph) {
        $active = [];
        for ($edge = 0; $edge < 9; ++$edge) {
            if ($graph & (1 << $edge)) $active[11 + intdiv($edge, 3)][] = 21 + $edge % 3;
        }
        for ($mask = 0; $mask < 64; ++$mask) {
            $failed = [];
            foreach ([11,12,13,21,22,23] as $bit => $id) {
                if ($mask & (1 << $bit)) $failed[$id] = true;
            }
            $good = isolate($active, $failed);
            verify($good === array_intersect_key($active, $good), 'Changed order or members');
            $visible = 0;
            foreach ($good as $id => $items) $visible |= 1 << ($id - 11);
            $output .= (string) $visible;
        }
    }
    echo $output;
    exit;
}
if ($mode === 'members') {
    $approved = array_fill_keys(range(1, 443), true);
    verify(members('300,20,1', $approved) === [1,20,300], 'Numeric sort');
    $ids = range(999999558, 999999999);
    $raw = implode(',', array_reverse($ids));
    verify(strlen($raw) === 4419 && members($raw, array_fill_keys($ids, true)) === $ids, '442 IDs');
    foreach (['', '0', '1,0', '1,1', '1,23,1', '1,444', '01', '1,,2', ',1', '1,', '2.0', '-1', '+1', '1e2',
              "1\n", "1\0", "1, 2", "1,２", '1000000000', implode(',', range(1,443)), $raw . '0'] as $i => $bad) {
        rejects(fn() => members($bad, $approved), "bad IDs $i");
    }
    rejects(fn() => members('1', [1 => null]), 'absent approval');
    exit;
}

// All records and the clock are fixed local test doubles. Only the plugin is extracted from the kit.
$wp_version = '7.2';
$clock = START;
$zone = 'Asia/Seoul';
$store = ['woocommerce_hide_out_of_stock_items' => 'no', 'woocommerce_manage_stock' => 'yes'];
$cfg = ['home' => SITE, 'page' => 800, 'slug' => 'ow-public', 'publish_all_pairs' => true,
    'issued' => START, 'until' => START + 600,
    'products' => [21 => 'TEA-1', 22 => 'TEA-2', 23 => 'TEA-3'],
    'coupons' => [11 => ['SALE0001', 10000, START + 60], 12 => ['SALE0002', 10000, START + 120],
                  13 => ['SALE0003', 10000, START + 180]]];
function wp_get_environment_type() { return $GLOBALS['environment'] ?? 'local'; }
function is_multisite() { return false; }
function wc_coupons_enabled() { return true; }
function get_woocommerce_currency() { return 'KRW'; }
function wc_get_price_decimals() { return 0; }
function wp_using_ext_object_cache() { return false; }
function get_current_user_id() { return 0; }
function home_url() { return SITE; }
function wp_timezone_string() { return $GLOBALS['zone']; }
function get_option($name, $default = false) { return $GLOBALS['store'][$name] ?? $default; }
function delete_option($name) { unset($GLOBALS['store'][$name]); }
function add_option($name, $value, $unused, $autoload) {
    verify($name === INDEX && $autoload === false, 'Unexpected option');
    $GLOBALS['store'][$name] = $value;
    return true;
}
class WP_Post {
    public $ID = 800, $post_type = 'page', $post_name = 'ow-public', $post_status = 'publish',
        $post_password = '', $post_content = MARKER, $post_title = '';
}
class WP_REST_Request {
    public $headers = [], $route = '/wp/v2/pages/800';
    function get_method() { return 'GET'; }
    function get_route() { return $this->route; }
    function get_body() { return ''; }
    function get_query_params() { return $_GET; }
    function get_header($name) { return $this->headers[$name] ?? null; }
}
class WP_REST_Response {
    public $status = 200, $headers = [], $data = ['id' => 800, 'slug' => 'ow-public', 'status' => 'publish',
        'link' => SITE . '/?page_id=800', 'content' => ['protected' => false, 'rendered' => MARKER]];
    function header($key, $value) { $this->headers[$key] = $value; }
    function get_status() { return $this->status; }
    function get_data() { return $this->data; }
    function set_data($data) { $this->data = $data; }
}
class WC_Data_Store {
    function __construct(private string $kind) {}
    static function load($kind) { return new self($kind); }
    function get_current_class_name() { return 'WC_' . ucfirst($this->kind) . '_Data_Store_CPT'; }
}
function get_post($id) {
    $post = new WP_Post();
    $post->ID = $id;
    if ($id !== 800) $post->post_type = $id < 20 ? 'shop_coupon' : 'product';
    if ($id < 20) $post->post_title = strtolower(OFFERWATCH_ISLANDS['coupons'][$id][0]);
    return $post;
}
function get_post_meta($id, $key, $single) {
    return $key === 'product_ids' ? [$GLOBALS['wpdb']->links[$id]] : '';
}
function wc_get_coupon_id_by_code($code) { return 10 + (int) substr($code, -1); }
function wc_get_product($id) {
    return new class($id) {
        function __construct(private int $id) {}
        function get_id() { return $this->id; }
        function get_sku() { return OFFERWATCH_ISLANDS['products'][$this->id]; }
        function get_catalog_visibility() { return 'visible'; }
        function is_visible() { return ($GLOBALS['hidden'] ?? null) !== $this->id; }
        function is_type($kind) { return $kind === 'simple'; }
    };
}
class WC_Coupon {
    function __construct(private int $id) {}
    function get_id() { return $this->id; }
    function get_code() { return get_post($this->id)->post_title; }
    function get_discount_type() { return 'fixed_cart'; }
    function get_amount() { return '10000'; }
    function get_individual_use() { return true; }
    function get_product_ids() { return array_map('intval', explode(',', $GLOBALS['wpdb']->links[$this->id])); }
    function get_date_expires() { return new DateTimeImmutable('@' . OFFERWATCH_ISLANDS['coupons'][$this->id][2]); }
    function __call($name, $args) { return false; }
}
function field($id, $name, $value) {
    return [$id, $name, strlen($name), $value, strlen($value)];
}
$wpdb = new class {
    public $posts = 'ow_posts', $postmeta = 'ow_postmeta', $term_relationships = 'ow_rel',
        $term_taxonomy = 'ow_tax', $terms = 'ow_terms', $last_error = '';
    public $links = [11 => '21', 12 => '22', 13 => '23'], $aliases = [11 => 1, 12 => 1, 13 => 1];
    public $extra = [], $termsData = [], $queries = 0, $omit = 0, $limits = null, $valueReads = 0;
    function prepare($sql, $params) {
        if (is_string($params)) return $params;
        verify(str_contains($sql, 'LIMIT %d') && substr_count($sql, '%d') === count($params), 'Query bounds');
        return $sql;
    }
    function get_col($code) { return [(string) wc_get_coupon_id_by_code($code)]; }
    function get_results($sql, $format) {
        ++$this->queries;
        verify($format === ARRAY_N, 'Unexpected result format');
        $rows = [];
        if (str_contains($sql, 'FROM ow_postmeta')) {
            foreach ($this->links as $id => $list) $rows[] = field($id, 'product_ids', $list);
            $rows[] = field(11, 'private_note', 'TEST-DO-NOT-EMIT');
            $rows = array_merge($rows, $this->extra);
            if (str_contains($sql, 'COUNT(*)')) {
                $keys = array_column($rows, 2);
                $values = array_column($rows, 4);
                return [$this->limits ?? [count($rows), max($keys), max($values), array_sum($keys) + array_sum($values)]];
            }
            ++$this->valueReads;
            return $rows;
        }
        if (str_contains($sql, 'FROM ow_rel')) return $this->termsData;
        if (str_contains($sql, 'COUNT(b.ID)')) {
            foreach ($this->aliases as $id => $n) $rows[] = [$id, $n];
            return $rows;
        }
        verify(str_contains($sql, 'FROM ow_posts'), 'Unknown query');
        foreach ([11,12,13,21,22,23] as $id) {
            if ($id !== $this->omit) $rows[] = [$id, get_post($id)->post_type, 'publish', 0, 'none', "title-$id"];
        }
        return $rows;
    }
};
$_COOKIE = [];
$_GET = ['_fields' => FIELDS];
$_SERVER['REQUEST_METHOD'] = 'GET';
$_SERVER['REQUEST_URI'] = '/wp-json/wp/v2/pages/800?_fields=' . FIELDS;
function read_page($post = null, $request = null, $response = null) {
    $result = prepare($response ?? new WP_REST_Response(), $post ?? new WP_Post(), $request ?? new WP_REST_Request());
    return $result->get_data()['content']['rendered'];
}
verify(read_page() === MARKER, 'Missing opt-in');
define('OFFERWATCH_ISLANDS', $cfg);
verify(read_page() === MARKER && !$wpdb->queries, 'Unprepared index');
build($cfg);
$initial = $store[INDEX];
verify(!str_contains(serialize($initial), 'TEST-DO-NOT-EMIT'), 'Private note in option');
$complete = read_page();
verify(str_starts_with($complete, '<h2>') && !str_contains($complete, 'TEST-DO-NOT-EMIT'), 'No complete page');
verify(render($cfg, true) === $complete, 'Different result on full recheck');

if ($mode === 'requests') {
    $count = $wpdb->queries;
    $page = new WP_Post();
    $page->ID = 801;
    verify(read_page($page) === MARKER, 'Wrong page');
    $request = new WP_REST_Request();
    $request->headers['Authorization'] = 'synthetic';
    verify(read_page(null, $request) === MARKER, 'Credentialed request');
    $response = new WP_REST_Response();
    $response->data['content']['protected'] = true;
    verify(read_page(null, null, $response) === MARKER, 'Protected response');
    verify(str_contains($response->headers['Cache-Control'], 'no-store'), 'Cache control');
    $environment = 'production';
    verify(read_page() === MARKER && $count === $wpdb->queries, 'Production or guard reached SQL');
    unset($environment);
    echo $complete;
} elseif ($mode === 'binding') {
    foreach (['home' => 'https://other.invalid', 'until' => START, 'publish_all_pairs' => 1,
              'products' => [11 => 'TEA-1']] as $k => $v) {
        rejects(fn() => fingerprint(array_replace($cfg, [$k => $v])), $k);
    }
    $copy = $cfg;
    $copy['coupons'][11][1] = 9000;
    rejects(fn() => render($copy), 'changed amount');
    $store['woocommerce_manage_stock'] = 'no';
    verify(read_page() === MARKER, 'Store setting');
    $store['woocommerce_manage_stock'] = 'yes';
    $zone = 'UTC';
    verify(read_page() === MARKER, 'Timezone');
    $zone = 'Asia/Seoul';
    unset($store[INDEX]['hashes'][23]);
    verify(read_page() === MARKER, 'Partial index');
    $store[INDEX] = $initial;
    $store[INDEX]['pin'] = 'other';
    verify(read_page() === MARKER, 'Stale index');
    $store[INDEX] = $initial;
    verify(read_page() === $complete, 'Restored policy');
    $clock = START + 600;
    verify(read_page() === MARKER, 'Expired permission');
} elseif ($mode === 'rebuild') {
    // A private, currently unused product also prevents a new authorization.
    $wpdb->links[13] = '21';
    $hidden = 23;
    rejects(fn() => build($cfg), 'hidden unused product');
    verify(!isset($store[INDEX]) && read_page() === MARKER, 'Previous approval survived a rejected rebuild');
    unset($hidden);
    build($cfg);
    verify(str_contains(read_page(), 'SALE0003'), 'No recovery after restoring visibility');
    $wpdb->aliases[11] = 2;
    rejects(fn() => build($cfg), 'ambiguous coupon at enrollment');
    verify(!isset($store[INDEX]) && read_page() === MARKER, 'Ambiguous approval');
} elseif ($mode === 'scope') {
    foreach (['', '21,0', '21,21', '21,24', '21,022'] as $bad) {
        $wpdb->links[11] = $bad;
        verify(read_page() === MARKER, 'Bad membership left part of the page');
    }
    unset($wpdb->links[11]);
    verify(read_page() === MARKER, 'Missing membership row');
    $wpdb->links = [11 => '21', 12 => '22', 13 => '23'];
    foreach ([field(11, 'product_ids', '21'), [11, 'k', 1, 'truncated', 5000]] as $extra) {
        $wpdb->extra = [$extra];
        verify(read_page() === MARKER, 'Unreadable metadata scope');
    }
    $wpdb->extra = [[11, 'product_ids', 11, null, null]];
    unset($wpdb->links[11]);
    verify(read_page() === MARKER, 'NULL membership');
    $wpdb->links = [11 => '21', 12 => '22', 13 => '23'];
    $wpdb->extra = [field(11, '_edit_lock', 'test')];
    verify(read_page() === $complete, 'Unrelated editor bookkeeping affected output');
    $wpdb->extra = [];
    $wpdb->last_error = 'Synthetic failure';
    verify(read_page() === MARKER, 'SQL error');
    $wpdb->last_error = '';
    $wpdb->omit = 22;
    verify(read_page() === MARKER, 'Missing product');
    $wpdb->omit = 0;
    verify(read_page() === $complete && $store[INDEX] === $initial, 'Reads altered private state');
} elseif ($mode === 'aggregate') {
    $count = $wpdb->valueReads;
    foreach ([[24001, 1, 1, 48002], [4, 129, 10, 250], [4, 20, 4421, 4510], [1000, 20, 3000, 2097153]] as $limits) {
        $wpdb->limits = $limits;
        verify(read_page() === MARKER && $wpdb->valueReads === $count, 'Oversized data read before refusal');
    }
    $wpdb->limits = [5, 20, 20, 150];
    verify(read_page() === MARKER, 'Inconsistent number of metadata rows');
    $wpdb->limits = null;
    verify(read_page() === $complete, 'Aggregate recovery');
} elseif ($mode === 'partial') {
    $wpdb->links[12] = '22,21';
    $updated = read_page();
    verify(str_contains($updated, '상품 연결 4개') && !str_contains($updated, WARNING), 'Live change');
    $wpdb->aliases[11] = 2;
    $partial = read_page();
    verify(str_starts_with($partial, WARNING) && str_contains($partial, 'SALE0003')
        && !str_contains($partial, 'SALE0001') && !str_contains($partial, 'SALE0002'), 'Conflicting title');
    $wpdb->aliases[11] = 1;
    $wpdb->extra = [field(11, 'email_restrictions', 'private')];
    verify(read_page() === $partial, 'Rule drift');
    $wpdb->extra = [];
    $wpdb->termsData = [[21, 5, 'product_visibility', 1, 'hidden']];
    verify(read_page() === $partial, 'Product drift');
    $wpdb->links[13] = '23,22';
    verify(read_page() === MARKER, 'All connected');
    $wpdb->termsData = [];
    $wpdb->links[13] = '23';
    verify(read_page() === $updated, 'Recovered after repair');
    echo $partial;
} elseif ($mode === 'retire') {
    $wpdb->links[12] = '22,21';
    $clock = START + 60;
    $retired = read_page();
    verify(str_starts_with($retired, '<h2>') && !str_contains($retired, 'SALE0001')
        && str_contains($retired, 'SALE0002'), 'Known expiry affected neighbor');
    $wpdb->extra = [field(11, 'date_expires', (string) (START + 700))];
    $changed = read_page();
    verify(str_starts_with($changed, WARNING) && !str_contains($changed, 'SALE0002'), 'Changed expiry');
    $wpdb->extra = [];
    $clock = START + 180;
    verify(read_page() === MARKER, 'No remaining active offers');
} else {
    throw new LogicException('Unknown test mode');
}
}
