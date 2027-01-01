<?php
// Disposable LocalShop only. One writer, synthetic catalog, no network or checkout.
require_once __DIR__ . '/catch_renew_lotbell_policy.php';
require_once dirname(__DIR__) . '/tools/offerwatch_renew_twinbell_woo.php';
lotbell_guard();
if (!getenv('OW_LAB') || DB_HOST !== 'localhost:' . getenv('OW_LAB') . '/store.sock'
    || !in_array($mode ?? '', ['a','b','restart'], true)) {
    throw new RuntimeException('Local test harness required');
}
const LOTSYNC_CLOCK = '_offerwatch_lotsync_clock';
function lotsync_rule(): ?string {
    return get_option(LOTBELL_OPTION) === false ? null : lotbell_state()['rule'];
}
function lotsync_position(): int {
    return (int) get_option(LOTSYNC_CLOCK, 0);
}
function lotsync_observe(array $ids): array {
    wp_cache_flush();
    $rule = lotsync_rule();
    $product = $rule === null ? null : lotbell_product($ids);
    return [
        'rule' => $rule,
        'rev' => lotsync_position(),
        'fields' => $product === null ? null : array_values(
            array_intersect_key($product, array_flip(LOTBELL_KEYS))
        ),
        'stock' => twinbell_lookup('OW-Q','OW-S'),
    ];
}
$ids = [];
foreach (['OW-BED','OW-Q','OW-S'] as $sku) {
    $ids[$sku] = wc_get_product_id_by_sku($sku);
}
$ids = lotbell_ids($ids);
if ($mode === 'restart') {
    lotbell_install();
    echo json_encode(lotsync_observe($ids), JSON_THROW_ON_ERROR);
    return;
}
if (lotsync_position() || lotsync_rule() !== null) {
    throw new RuntimeException('Fresh fixture required');
}
if (!WC()->cart) wc_load_cart();
if (!WC()->cart->is_empty()) throw new RuntimeException('Empty fixture required');
$cart = new Automattic\WooCommerce\StoreApi\Utilities\CartController();
foreach (['OW-Q'=>2,'OW-S'=>1] as $sku=>$n) {
    $cart->add_to_cart(['id'=>$ids[$sku], 'quantity'=>$n]);
}
WC()->cart->calculate_totals();
lotbell_install();

$events = [];
$hooks = [];
$origin = time() * 1000000;
foreach (['add_option','update_option','delete_option','added_option','updated_option','deleted_option'] as $tag) {
    add_action($tag, static function ($name) use (&$events, $tag, $origin) {
        if ($name !== LOTBELL_OPTION) return;
        $us = (int) floor(microtime(true) * 1000000) - $origin;
        $events[] = [$tag, lotsync_rule(), $us];
        if (in_array($tag, ['added_option','updated_option','deleted_option'], true)) {
            // Sequential writer only. This read/update pair is not a concurrent counter.
            if (!update_option(LOTSYNC_CLOCK, lotsync_position()+1, false)) {
                throw new RuntimeException('Lost fixture revision');
            }
        }
    });
}
foreach (['woocommerce_update_product','woocommerce_update_product_variation',
          'woocommerce_after_product_object_save'] as $tag) {
    add_action($tag, static function ($source) use (&$hooks, $ids, $tag) {
        $id = is_object($source) ? $source->get_id() : $source;
        if (in_array($id, $ids, true)) $hooks[] = $tag;
    });
}
$modified = static fn() => array_map(
    static fn($id) => get_post_field('post_modified_gmt', $id, 'raw'), $ids
);
$series = ['cap3','min3','even','four','each2','each1','triple','other'];
if ($mode === 'b') $series = array_reverse($series);
$steps = ['open','parent','variant','noise','open','even','open','other','open',
    'delete','delete','open', ...$series, 'open','open','even', 'open',
    $mode === 'a' ? 'delete' : 'each2'];
$rows = [];
foreach ($steps as $step) {
    $events = [];
    $hooks = [];
    $before = $modified();
    switch ($step) {
        case 'parent': wc_get_product($ids['OW-BED'])->save(); break;
        case 'variant': wc_get_product($ids['OW-Q'])->save(); break;
        case 'noise': update_option('_offerwatch_lotsync_noise', 'unused', false); break;
        case 'delete': delete_option(LOTBELL_OPTION); break;
        default: lotbell_write($ids, $step);
    }
    $obs = lotsync_observe($ids);
    $errors = $obs['rule'] === null ? null : $cart->get_cart_errors()->get_error_codes();
    if (WC()->cart->get_cart_contents_count() !== 3
        || (float) WC()->cart->get_cart_contents_total() !== 289000.0) {
        throw new RuntimeException('Cart changed');
    }
    $rows[] = $obs + [
        'step' => $step, 'errors' => $errors, 'events' => $events,
        'product' => $hooks, 'modified' => $modified() !== $before,
    ];
}
WC()->cart->empty_cart(false);
echo json_encode(['versions'=>[get_bloginfo('version'), WC_VERSION, PHP_VERSION], 'rows'=>$rows], JSON_THROW_ON_ERROR);
