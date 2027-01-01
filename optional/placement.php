<?php
// Loaded only from a private copy of the CLI-only lab bootstrap.
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();
if (!WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() !== 0) exit(1);
$id = wc_get_product_id_by_sku('LAMP-1');
$p = wc_get_product($id);
if (!$id || !$p || !$p->is_type('simple') || $p->get_price() !== '95000') exit(1);
update_option('woocommerce_coming_soon', 'no');
$p->set_name('Mori desk lamp, matte ivory');
$p->set_reviews_allowed(false);
$owPages = [];
foreach ($input['cases'] as $row) {
    $p->set_short_description($row['short']);
    $p->set_description($row['long']);
    $p->save();
    $GLOBALS['wp_query'] = new WP_Query(['post_type'=>'product', 'p'=>$id]);
    if (!have_posts()) exit(1);
    the_post();
    ob_start();
    wc_get_template_part('content', 'single-product');
    $body = ob_get_clean();
    if (!str_contains($body,'woocommerce-product-details__short-description')
        || !str_contains($body,'id="tab-description"')
        || !str_contains($body,'class="cart"')) {
        throw new RuntimeException('Missing native product template '.substr(strip_tags($body),0,400));
    }
    $owPages[]=$body;
    wp_reset_postdata();
}
ow_reply(['pages'=>$owPages]);
