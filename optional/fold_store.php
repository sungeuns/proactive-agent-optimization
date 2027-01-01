<?php
// Loaded only by the generated CLI bootstrap in a disposable WordPress store.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || !isset($role, $input)) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
if (!WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || wp_get_environment_type() !== 'local'
    || get_current_user_id() || !get_option('ow_methods') || $_COOKIE
    || get_option('active_plugins') !== ['woocommerce/woocommerce.php']
    || !in_array($role, ['fold_begin','fold_finish'], true)
    || array_keys($input) !== ['until'] || !is_int($input['until']) || $input['until'] % 1000) exit(1);

$begin = $role === 'fold_begin';
$until = intdiv($input['until'], 1000);
$now = time();
if ($begin ? ($until <= $now + 1 || $until > $now + 21) : ($now < $until || $now > $until + 60)) exit(1);
// WooCommerce compares integer seconds and includes the last second of a sale.
$through = $until - 1;
$products = [];
foreach (['A'=>5, 'B'=>5, 'C'=>15] as $prefix=>$n) {
    for ($i=0; $i<$n; ++$i) {
        $sku = $prefix.$i;
        $p = wc_get_product(wc_get_product_id_by_sku($sku));
        $price = (string)[97000,96000,95000,97000,98000][$i%5];
        if (!$p || !$p->is_type('simple') || $p->get_sku() !== $sku
            || $p->get_regular_price() !== '110000' || $p->get_status() !== 'publish') exit(1);
        if ($begin) {
            if ($p->get_price() !== '110000' || $p->is_on_sale()) exit(1);
        } elseif ($p->get_date_on_sale_to()?->getTimestamp() !== $through
            || $p->get_sale_price('edit') !== $price || $p->is_on_sale()) exit(1);
        $products[$sku] = [$p, $price];
    }
}
if ($begin) {
    foreach ($products as [$p, $price]) {
        $p->set_stock_status('instock');
        $p->set_sale_price($price);
        $p->set_price($price);
        $p->set_date_on_sale_from($now);
        $p->set_date_on_sale_to($through);
        $p->save();
    }
} else {
    // WP-Cron is disabled in this lab. Never write the regular price by hand.
    wc_scheduled_sales();
}
wp_cache_flush();
foreach ($products as $sku=>[$original, $price]) {
    $p = new WC_Product_Simple($original->get_id());
    if ($p->get_sku() !== $sku || !$p->is_in_stock() || $p->is_on_sale() !== $begin
        || $p->get_price('edit') !== ($begin ? $price : '110000')
        || $p->get_date_on_sale_to()?->getTimestamp() !== $through) exit(1);
}
ow_reply(['until'=>$input['until'], 'count'=>count($products)]);
