<?php
// Synthetic carts in the offline local Store API lab only.
require_once __DIR__ . '/catch_renew_lotbell_policy.php';
lotbell_guard();
function qp_require($pass): void {
    if (!$pass) throw new RuntimeException('Unexpected local basket');
}
qp_require(getenv('OW_LAB') && DB_HOST==='localhost:'.getenv('OW_LAB').'/store.sock'
    && get_woocommerce_currency()==='KRW' && wc_get_price_decimals()===0 && !wc_tax_enabled());
$ids=array_map('wc_get_product_id_by_sku',['OW-Q','OW-S']);
qp_require(min($ids)>0 && $ids[0]!==$ids[1]);
if ($role==='setup') {
    update_option('woocommerce_enable_coupons','yes');
    foreach ($ids as $i=>$id) {
        $v=wc_get_product($id);
        $v->set_virtual(true);
        $v->save();
        qp_require((int)$v->get_price()===($i?97000:96000));
    }
    WC_Product_Variable::sync(wc_get_product_id_by_sku('OW-BED'));
    foreach ([0,288999,289000,289001] as $minimum) {
        $coupon=new WC_Coupon();
        $coupon->set_code('qp-'.$minimum);
        $coupon->set_discount_type('fixed_cart');
        $coupon->set_amount('10000');
        $coupon->set_minimum_amount((string)$minimum);
        qp_require($coupon->save()>0);
    }
    echo json_encode([get_bloginfo('version'),WC_VERSION,PHP_VERSION],JSON_THROW_ON_ERROR);
    return;
}
qp_require($role==='guest' || $role==='coupon');
qp_require(wc_coupons_enabled());
if (!WC()->cart) wc_load_cart();
$nonce=null;
$call=static function($path='', $data=null) use (&$nonce) {
    $req=new WP_REST_Request($path?'POST':'GET','/wc/store/v1/cart'.$path);
    if ($path) {
        qp_require($nonce);
        $req->set_header('Nonce',$nonce);
        $req->set_header('Content-Type','application/json');
        $req->set_body(wp_json_encode($data));
    }
    $res=rest_do_request($req);
    $nonce=$res->get_headers()['Nonce']??null;
    qp_require(in_array($res->get_status(),[200,201],true));
    return json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
};
$code='qp-'.$minimum;
$snapshot=static function($cart) use ($ids,$code) {
    $t=$cart['totals'];
    qp_require(count($cart['items'])===2 && !$cart['needs_shipping'] && !$cart['fees']
        && $t['total_tax']==='0' && $t['currency_code']==='KRW'
        && $t['currency_minor_unit']===0 && !get_current_user_id());
    $lines=[null,null];
    foreach ($cart['items'] as $item) {
        $index=array_search($item['id'],$ids,true);
        qp_require($index!==false);
        $lines[$index]=[$item['quantity'],(int)$item['totals']['line_subtotal'],(int)$item['totals']['line_total']];
    }
    qp_require(!$cart['coupons'] || array_column($cart['coupons'],'code')===[$code]);
    return ['lines'=>$lines,'discount'=>(int)$t['total_discount'],'total'=>(int)$t['total_price'],
        'active'=>boolval($cart['coupons']),'errors'=>array_column($cart['errors'],'code')];
};
$rows=[];
try {
    $empty=$call();
    qp_require(!$empty['items'] && !$empty['coupons']);
    foreach (($reverse?[1,0]:[0,1]) as $i) {
        $cart=$call('/add-item',['id'=>$ids[$i],'quantity'=>$i?1:3]);
    }
    foreach ($cart['items'] as $item) if ($item['id']===$ids[0]) $key=$item['key'];
    if ($role==='coupon') $cart=$call('/apply-coupon',['code'=>$code]);
    foreach ([3,2,1,2] as $i=>$qty) {
        if ($i) $cart=$call('/update-item',['key'=>$key,'quantity'=>$qty]);
        $rows[]=['immediate'=>$snapshot($cart),'read'=>$snapshot($call())];
    }
    echo json_encode($rows,JSON_THROW_ON_ERROR);
} finally {
    WC()->session->destroy_session();
    WC()->cart->empty_cart(false);
    wc_clear_notices();
}
