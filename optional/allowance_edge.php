<?php
/** Isolated synthetic fixture only. No web handler or production configuration access. */
if (PHP_SAPI !== 'cli' || $role !== 'allowance_edge' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() || $_COOKIE ||
    wp_get_environment_type() !== 'local') exit(1);
require_once __DIR__.'/woo/terms_signal.php';
require_once __DIR__.'/woo/fixture.php';
function ae_check($ok) {
    if (!$ok) throw new RuntimeException('Unexpected private lab configuration');
}
ae_check(get_option('active_plugins')===['woocommerce/woocommerce.php']);
ae_check(get_woocommerce_currency()==='KRW' && wc_get_price_decimals()===0 &&
    get_option('woocommerce_shipping_hide_rates_when_free')==='yes');
$prices=[84999,85000,85001,99999,100000,100001,109999,110000,110001,114999,115000,115001];
$products=[];
foreach ($prices as $price) {
    $p=wc_get_product(wc_get_product_id_by_sku('AE-'.$price));
    ae_check($p && $p->is_type('simple') && !$p->is_taxable() && $p->needs_shipping() &&
        (string)$p->get_price()===(string)$price && $p->is_in_stock() && $p->is_purchasable());
    $products[]=$p;
}
if ($input['op']==='coupons') {
    foreach (['ae9999'=>9999,'ae10001'=>10001,'ae15000'=>15000,'ae15001'=>15001,
              'ae200000'=>200000,'aefreight'=>1] as $name=>$amount) {
        ae_check(!wc_get_coupon_id_by_code($name));
        $coupon=new WC_Coupon();
        $coupon->set_code($name);
        $coupon->set_discount_type('fixed_cart');
        $coupon->set_amount($amount);
        $coupon->set_free_shipping($name==='aefreight');
        ae_check($coupon->save()>0);
    }
    ow_reply(['created'=>6]);
}
if ($input['op']==='public') {
    $terms=ow_terms_signal();
    $out=[];
    foreach ($products as $p) {
        ae_check(!$p->get_shipping_class_id());
        $u=(int)$p->get_price();
        $delta=$u-$terms['minimum'];
        // Project the applicable flat fee, not the coupon or buyer's ceiling.
        $out[]=[
            'unit'=>$u,'delivery'=>$delta<0?$terms['fee']:0,'flat'=>$terms['fee'],
            'through'=>$delta<0?-1:($terms['before_coupon']?$u:$delta),
        ];
    }
    ow_reply($out);
}
$methods=get_option('ow_methods');
if ($input['op']==='either') {
    $key='woocommerce_free_shipping_'.$methods['free_shipping'].'_settings';
    $free=get_option($key);
    ae_check($free['requires']==='min_amount');
    $free['requires']='either';
    ae_check(update_option($key,$free));
    WC_Cache_Helper::get_transient_version('shipping',true);
    ow_reply(['rule'=>get_option($key)['requires']]);
}
if ($input['op']==='class') {
    ae_check(ow_terms_signal()['fee']===15000);
    $r=wp_insert_term('Lab bulky','product_shipping_class',['slug'=>'ae-bulky']);
    ae_check(!is_wp_error($r));
    $id=(int)$r['term_id'];
    $key='woocommerce_flat_rate_'.$methods['flat_rate'].'_settings';
    $flat=get_option($key);
    $flat['class_cost_'.$id]='7000';
    ae_check(update_option($key,$flat));
    foreach ($products as $p) {
        $p->set_shipping_class_id($id);
        ae_check($p->save()>0);
    }
    WC_Cache_Helper::get_transient_version('shipping',true);
    ow_reply(['extra'=>(int)get_option($key)['class_cost_'.$id]]);
}
exit(1);
