<?php
// No network transport, checkout or personally identifying data.
if (PHP_SAPI!=='cli' || !defined('ABSPATH') || $role!=='tag_rates'
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()
    || wp_get_environment_type()!=='local') exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
$mode=$input['mode'];
if ($mode==='settings') {
    $kind=$input['kind'];
    if (!in_array($kind,['deferred','both','remove'],true)) exit(1);
    update_option('woocommerce_shipping_cost_requires_address',$kind==='deferred'?'yes':'no');
    update_option('woocommerce_default_customer_address',$kind==='deferred'?'':'base');
    update_option('woocommerce_shipping_hide_rates_when_free',$kind==='both'?'no':'yes');
    if ($kind==='remove') {
        $zones=WC_Shipping_Zones::get_zones();
        if (count($zones)!==1) exit(1);
        $zone=new WC_Shipping_Zone(reset($zones)['zone_id']);
        $zone->delete_shipping_method((int)get_option('ow_methods')['flat_rate']);
    }
    WC_Cache_Helper::get_transient_version('shipping',true);
    ow_reply(['kind'=>$kind]);
}
$id=$input['id'];
if (!is_int($id) || $id<10 || $id>35 || !in_array($mode,['standard','deferred','paid','free'],true)) exit(1);
$nonce=null;
$sizes=[];
$request=static function(string $route,?array $body=null) use (&$nonce,&$sizes) {
    $r=new WP_REST_Request($body===null?'GET':'POST','/wc/store/v1/cart'.$route);
    if ($body!==null) {
        if (!$nonce) exit(1);
        $r->set_header('Nonce',$nonce);
        $r->set_header('Content-Type','application/json');
        $r->set_body(wp_json_encode($body));
    }
    $res=rest_do_request($r);
    $nonce=$res->get_headers()['Nonce']??null;
    $body=wp_json_encode($res->get_data());
    $sizes[]=[$route,strlen($body),strlen(gzencode($body,6))];
    $cart=json_decode($body,true,64,JSON_THROW_ON_ERROR);
    if (!in_array($res->get_status(),[200,201],true)) exit(1);
    return $cart;
};
function tag_rate_receipt($cart) {
    if (get_current_user_id() || count($cart['items'])!==1 || !empty($cart['coupons'])) exit(1);
    $line=$cart['items'][0];
    $packages=[];
    foreach ($cart['shipping_rates'] as $p) {
        $rates=[];
        foreach ($p['shipping_rates'] as $rate) {
            $rates[]=array_intersect_key($rate,array_flip(['rate_id','method_id','price','taxes','selected','currency_code','currency_minor_unit']));
        }
        $packages[]=['id'=>$p['package_id'],'rates'=>$rates];
    }
    $place=$cart['shipping_address'];
    return [
        'id'=>$line['id'],'sku'=>$line['sku'],'quantity'=>$line['quantity'],
        'unit'=>$line['totals']['line_total'],'needs_shipping'=>$cart['needs_shipping'],
        'has_calculated_shipping'=>$cart['has_calculated_shipping'],
        'address_matches'=>$place['country']==='KR' && $place['postcode']==='04524',
        'totals'=>array_intersect_key($cart['totals'],array_flip(['currency_code','currency_minor_unit',
            'total_price','total_shipping','total_fees','total_tax'])),
        'packages'=>$packages,'errors'=>array_column($cart['errors']??[],'code')];
}
$empty=$request('');
if ($empty['items'] || $empty['coupons']) exit(1);
if ($mode!=='deferred') {
    $address=['country'=>'KR','postcode'=>'04524','city'=>'','state'=>''];
    $request('/update-customer',['shipping_address'=>$address,'billing_address'=>$address]);
}
$cart=$request('/add-item',['id'=>$id,'quantity'=>1]);
$before=tag_rate_receipt($cart);
if ($mode==='paid' || $mode==='free') {
    $key=$mode==='paid'?'flat_rate':'free_shipping';
    $chosen=null;
    foreach ($cart['shipping_rates'][0]['shipping_rates']??[] as $rate) {
        if ($rate['method_id']===$key) $chosen=$rate['rate_id'];
    }
    if (!$chosen) exit(1);
    $cart=$request('/select-shipping-rate',['package_id'=>$cart['shipping_rates'][0]['package_id'],'rate_id'=>$chosen]);
    ow_reply(['sizes'=>$sizes,'before'=>$before,'after'=>tag_rate_receipt($cart)]);
}
ow_reply(['sizes'=>$sizes,'after'=>$before]);
