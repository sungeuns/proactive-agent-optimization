<?php
// Only in the isolated store fixture, after the Gauge helper functions.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || !isset($role,$input)
    || !in_array($role,['gauge_view','gauge_buy'],true) || !function_exists('gauge_rules')
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || wp_get_environment_type()!=='local'
    || get_current_user_id() || $_COOKIE) exit(1);
offerwatch_patch_guard();
offerwatch_meter_store();
gauge_check(array_keys($input)===['scene','swap','items'] && is_bool($input['swap'])
    && is_array($input['items']) && array_is_list($input['items']) && count($input['items'])<=48
    && in_array($input['scene'],['same','plus','minus','zone','class','single','patch','across','blend','pack','added','route','routeDrop'],true));
$ids=array_slice(sparse_ids(),0,48,true);
if ($role==='gauge_view') {
    gauge_check(!$input['items']);
    $blocks=[];
    foreach ($ids as $sku=>$id) {
        $p=wc_get_product($id);
        gauge_check($p && $p->get_sku()===$sku && $p->is_on_sale() && $p->is_in_stock() && $p->is_visible());
        $blocks[$sku]=$p->get_price_html();
    }
    ow_reply($blocks);
}
gauge_rules($input['scene'],$input['swap']);
wc_load_cart();
$wc=WC();
remove_action('shutdown',[$wc->customer,'save'],10);
$rows=$guests=[];
foreach ($input['items'] as $sku) {
    gauge_check(is_string($sku) && isset($ids[$sku]) && !isset($rows[$sku]));
    $wc->session->destroy_session();
    $wc->customer=new WC_Customer(0,true);
    $guest=$wc->session->get_customer_id();
    gauge_check($guest && !isset($guests[$guest]) && !$wc->customer->get_id() && !$wc->customer->get_shipping_postcode()
        && !$wc->session->get('cart') && !$wc->session->get('shipping_for_package_0')
        && !$wc->session->get('gauge_added') && !$wc->session->get('gauge_api')
        && !$wc->cart->get_cart() && !$wc->cart->get_fees() && !$wc->shipping()->get_packages());
    $guests[$guest]=true;
    $rows[$sku]=gauge_api('63122',$ids[$sku],$sku,9700+(int)substr($sku,1));
    gauge_check($wc->session->get_customer_id()===$guest);
}
$wc->session->destroy_session();
gauge_check(count($rows)===did_action('woocommerce_add_to_cart') && !$wc->cart->get_cart());
ow_reply($rows);
