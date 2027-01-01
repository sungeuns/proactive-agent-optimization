<?php
// Only the scratch WooCommerce fixture, with no external HTTP or checkout.
if (PHP_SAPI !== 'cli' || $role !== 'parcel_rank' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type() !== 'local' ||
    get_option('active_plugins') !== ['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__ . '/woo/patch.php';
offerwatch_patch_guard();
$cfg = get_option('rank_fixture');
if (!$cfg || $cfg['ids'] !== [10, 11, 12]) exit(1);
$rows = [];
foreach ($cfg['ids'] as $i => $id) {
    $p = wc_get_product($id);
    if (!$p || $p->get_sku() !== 'RANK-' . 'ABC'[$i] ||
        $p->get_regular_price() !== '125000') exit(1);
    if ($input['op'] === 'values') {
        $sale = $input['sales'][$i];
        if (!is_int($sale) || $sale < 0 || $sale >= 125000) exit(1);
        $p->set_sale_price($sale === 0 ? '' : (string)$sale);
        $p->set_date_on_sale_from($sale === 0 ? null : time() - 30);
        $p->set_date_on_sale_to($sale === 0 ? null : time() + 7200);
        $p->save();
    } elseif ($input['op'] === 'visible') {
        if (!$p->is_in_stock() || !$p->is_purchasable()) exit(1);
        $rows[] = '<article><span class="sku">' . esc_html($p->get_sku()) .
            '</span><p class="price">' . $p->get_price_html() . '</p></article>';
    } else exit(1);
}
ow_reply($rows);
