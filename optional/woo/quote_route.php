<?php
/** Synthetic one-item guest quote. Included only in the private CLI-server router. */
if (PHP_SAPI!=='cli-server'|| !defined('ABSPATH') || ABSPATH!==getenv('OW_LAB').'/wordpress/'
    || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL
    || ($_SERVER['REMOTE_ADDR']??null)!=='127.0.0.1' || empty(getenv('OW_LAB_KEY'))
    || !hash_equals(getenv('OW_LAB_KEY'),$_SERVER['HTTP_X_OW_LAB']??'')
    || get_current_user_id()!==0) { http_response_code(404); exit; }

function pq_assert($condition) {
    if (!$condition) throw new RuntimeException('Unexpected fixture');
}

function pq_eval($id,$addr,$coupon,$full){
    $nonce=null;
    $call=static function($path,$body=null) use (&$nonce) {
        $req=new WP_REST_Request($body===null?'GET':'POST','/wc/store/v1/'.$path);
        if ($body!==null) {
            pq_assert(is_string($nonce) && $nonce!=='');
            $req->set_header('Nonce',$nonce);
            $req->set_header('Content-Type','application/json');
            $req->set_body(wp_json_encode($body));
        }
        $res=rest_do_request($req);
        $nonce=$res->get_headers()['Nonce']??null;
        $doc=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
        if ($path==='cart/apply-coupon' && $res->get_status()===400 &&
            ($doc['code']??null)==='woocommerce_rest_cart_coupon_error') return null;
        pq_assert(in_array($res->get_status(),[200,201],true) && empty($doc['errors']));
        return $doc;
    };
    $p=$call('products/'.$id);
    pq_assert($p['id']===$id && $p['sku']==='UTC' && $p['type']==='simple');
    if (!$p['is_in_stock'] || !$p['is_purchasable'] || $p['is_on_backorder'])
        return ['status'=>'unavailable'];
    $cart=$call('cart');
    pq_assert($cart['items']===[] && $cart['coupons']===[]);
    $empty=$call('cart/update-customer',['billing_address'=>$addr,'shipping_address'=>$addr]);
    pq_assert($empty['items_count']===0 && $empty['coupons']===[]);
    $plain=$call('cart/add-item',['id'=>$id,'quantity'=>1]);
    pq_assert($plain['items_count']===1 && $plain['coupons']===[]);
    $cart=$call('cart/apply-coupon',['code'=>$coupon]);
    if (!$cart) return ['status'=>'coupon_rejected'];
    pq_assert($cart['items_count']===1 && count($cart['items'])===1 &&
        $cart['items'][0]['id']===$id && $cart['items'][0]['sku']==='UTC' &&
        $cart['items'][0]['quantity']===1 && array_column($cart['coupons'],'code')===[$coupon]);
    foreach ($addr as $key=>$val)
        pq_assert(str_replace('-','',$cart['shipping_address'][$key])===$val);
    pq_assert($cart['needs_shipping'] && $cart['has_calculated_shipping'] && count($cart['shipping_rates'])===1);
    $selected=array_values(array_filter($cart['shipping_rates'][0]['shipping_rates'],static fn($r)=>$r['selected']===true));
    $t=$cart['totals'];
    pq_assert(count($selected)===1 && $selected[0]['price']===$t['total_shipping']);
    pq_assert($t['currency_code']==='KRW' && $t['currency_minor_unit']===0);
    $amounts=[];
    foreach (['price'=>$p['prices']['price'],'shipping'=>$t['total_shipping'],
        'discount'=>$t['total_discount'],'tax'=>$t['total_tax'],'total'=>$t['total_price']] as $key=>$val) {
        pq_assert(is_string($val) && ctype_digit($val) && (int)$val<=1000000000);
        $amounts[$key]=(int)$val;
    }
    pq_assert($amounts['total']===$amounts['price']-$amounts['discount']+$amounts['shipping']+$amounts['tax']);
    if ($full) return ['status'=>'ready','price'=>$amounts['price'],'cart'=>$cart];
    return ['status'=>'ready','sku'=>'UTC','count'=>1,'currency'=>'KRW','decimals'=>0,
        'coupon_applied'=>true]+$amounts;
}

// WooCommerce can add cookies at shutdown while the gzip buffer is still open.
header_register_callback(static function() {
    foreach (['Set-Cookie','Cart-Token','Nonce'] as $name) header_remove($name);
    header('Cache-Control: private, no-store');
});
try {
    if (isset($_SERVER['HTTP_COOKIE']) || isset($_SERVER['HTTP_AUTHORIZATION']) ||
        isset($_SERVER['HTTP_CART_TOKEN']) || isset($_SERVER['HTTP_NONCE']) ||
        ($_SERVER['CONTENT_TYPE']??'')!=='application/json' || ($_SERVER['CONTENT_LENGTH']??0)>256) {
        http_response_code(400);
        exit;
    }
    $raw=file_get_contents('php://input');
    $q=json_decode($raw,true,4,JSON_THROW_ON_ERROR);
    if (!is_array($q) || array_keys($q)!==['sku','zone','coupon','ref'] ||
        $raw!==wp_json_encode($q) || $q['sku']!=='UTC' || !in_array($q['zone'],['KR','JP'],true) ||
        !in_array($q['coupon'],['save10','one','ended','private','notissued'],true) ||
        !is_string($q['ref']) || !preg_match('/^[0-9a-f]{24}$/D',$q['ref'])) {
        http_response_code(400);
        exit;
    }
    $addr=$q['zone']==='KR'?['country'=>'KR','state'=>'','postcode'=>'04524']:
        ['country'=>'JP','state'=>'JP13','postcode'=>'1000001'];
    $result=pq_eval((int)getenv('OW_LAB_ITEM'),$addr,$q['coupon'],$path==='lab-full');
    if ($path!=='lab-keep' && WC()->session) WC()->session->destroy_session();
    foreach (['Set-Cookie','Cart-Token','Nonce'] as $header) header_remove($header);
    header('Content-Type: application/json');
    header('Cache-Control: private, no-store');
    echo wp_json_encode(['ref'=>$q['ref'],'observed'=>time()]+$result);
} catch (Throwable $error) {
    http_response_code(500);
    echo '{"status":"unconfirmed"}';
}
exit;
