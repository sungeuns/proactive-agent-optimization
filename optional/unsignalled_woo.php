<?php
// Isolated Store API bodies only. Cart-Token is passed only to the local disposable test caller.
if (PHP_SAPI!=='cli' || $role!=='unsignalled_woo' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type()!=='local' || get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
$op=$input['op'];
if ($op==='rest') {
    $route=$input['route'];
    $token=$input['token'];
    $params=$input['body'];
    if (!in_array($route,['cart','cart/update-customer','cart/add-item'],true)) exit(1);
    $req=new WP_REST_Request($route==='cart'?'GET':'POST','/wc/store/v1/'.$route);
    if ($route!=='cart') {
        if (!is_string($token) || !$token) exit(1);
        $_SERVER['HTTP_CART_TOKEN']=$token;
        $req->set_header('Cart-Token',$token);
        $req->set_header('Content-Type','application/json');
        $req->set_body(wp_json_encode($params));
    }
    $res=rest_do_request($req);
    if (get_current_user_id()) exit(1);
    ow_reply([$res->get_status(),$res->get_headers()['Cart-Token']??null,
              rest_get_server()->response_to_data($res,false)]);
}
$nonce=null;
$request=static function(string $route,?array $body=null,array $query=[]) use (&$nonce) {
    $req=new WP_REST_Request($body===null?'GET':'POST','/wc/store/v1/'.$route);
    if ($query) $req->set_query_params($query);
    if ($body!==null) {
        if (!$nonce) exit(1);
        $req->set_header('Nonce',$nonce);
        $req->set_header('Content-Type','application/json');
        $req->set_body(wp_json_encode($body));
    }
    $res=rest_do_request($req);
    if (!in_array($res->get_status(),[200,201],true) || get_current_user_id()) {
        throw new RuntimeException('Temporary shop rejected '.$route);
    }
    $nonce=$res->get_headers()['Nonce']??null;
    $data=rest_get_server()->response_to_data($res,false);
    if (!empty($data['errors'])) throw new RuntimeException('Cart error');
    return $data;
};
if ($op==='products') {
    $rows=$request('products',null,['include'=>range(10,14),'orderby'=>'include','per_page'=>5]);
    if (array_column($rows,'id')!==range(10,14)) throw new RuntimeException('Unexpected products');
    ow_reply($rows);
}
$id=$input['id']??null;
if (!is_int($id) || $id<10 || $id>14) exit(1);
if ($op==='detail') ow_reply($request('products/'.$id));
if ($op!=='quote') exit(1);
$blank=$request('cart');
if ($blank['items']!==[] || $blank['coupons']!==[]) exit(1);
$addr=['country'=>'KR','postcode'=>'04524','state'=>'','city'=>''];
$request('cart/update-customer',['shipping_address'=>$addr,'billing_address'=>$addr]);
$cart=$request('cart/add-item',['id'=>$id,'quantity'=>1]);
$package=$cart['shipping_rates'][0];
$chosen=array_values(array_filter($package['shipping_rates'],static fn($r)=>$r['selected']));
if (count($chosen)!==1) throw new RuntimeException('Missing default rate');
$selected=$request('cart/select-shipping-rate',[
    'rate_id'=>$chosen[0]['rate_id'],'package_id'=>$package['package_id']
]);
$raw=$selected;
$selected=json_decode(wp_json_encode($raw),true,64,JSON_THROW_ON_ERROR);
if ($selected['items_count']!==1 || $selected['items'][0]['id']!==$id ||
    $selected['coupons']!==[] || $selected['shipping_address']['country']!=='KR' ||
    $selected['shipping_address']['postcode']!==$addr['postcode'] ||
    $selected['totals']['total_shipping']!==$chosen[0]['price']) exit(1);
ow_reply($raw);
