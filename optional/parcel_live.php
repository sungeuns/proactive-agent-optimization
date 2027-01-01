<?php
// Synthetic administrative transitions are private to the in-process lab.
if (PHP_SAPI!=='cli' || $role!=='parcel_live' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()) exit(1);
require_once __DIR__.'/woo/patch.php';
require_once __DIR__.'/woo/fixture.php';
offerwatch_patch_guard();
function parcel_product(int $i): WC_Product {
    $sku=sprintf('PARCEL-%02d',$i);
    $p=wc_get_product(wc_get_product_id_by_sku($sku));
    if ($i<1 || $i>12 || !$p || $p->get_sku()!==$sku || !$p->is_type('simple')) exit(1);
    return $p;
}
if ($input['op']==='install') {
    require_once ABSPATH.'wp-admin/includes/plugin.php';
    $items=[];
    foreach(range(1,12) as $i) {
        $p=parcel_product($i);
        $items[$p->get_id()]=$p->get_sku();
    }
    update_option('woocommerce_coming_soon','no');
    $status=activate_plugin('offerwatch-delivery/offerwatch-delivery.php');
    if (is_wp_error($status)) exit(1);
    $approval=['items'=>$items,'profile'=>'KR-single-no-extras-v1','until'=>time()+3600];
    file_put_contents(getenv('OW_LAB').'/delivery.json',wp_json_encode($approval));
    ow_reply($approval);
}
if (!function_exists('OfferWatch\\Delivery\\estimate')) exit(1);
if ($input['op']==='drop') {
    $from=time()-2;
    $prices=[97000,97001,97000,94500,93000,94000,92000,91000,91500,100000,99999,101000];
    foreach ($prices as $n=>$price) {
        $p=parcel_product($n+1);
        if ($n===2) continue; // Already 97,000. Shipping alone will change.
        $p->set_sale_price((string)$price);
        $p->set_date_on_sale_from($from);
        $p->set_date_on_sale_to($from+($n===4?95:540));
        if ($n===8) $p->set_stock_status('outofstock');
        $p->save();
    }
    ow_reply(ow_terms(['threshold'=>100000,'cost'=>3000])+['from'=>$from]);
}
if ($input['op']==='revise') {
    $p=parcel_product(4);
    $p->set_sale_price('98000');
    $p->save();
    $p=parcel_product(7);
    $p->set_date_on_sale_to($p->get_date_on_sale_to('edit')->getTimestamp()-90);
    $p->save();
    $p=parcel_product(8);
    $p->set_stock_status('outofstock');
    $p->save();
    ow_reply(['changed'=>[4,7,8]]);
}
if ($input['op']==='second') {
    ow_reply(ow_terms(['threshold'=>100000,'cost'=>2999]));
}
exit(1);
