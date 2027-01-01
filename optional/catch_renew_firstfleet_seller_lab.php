<?php
// Tests only. Appended to the guarded, disposable CLI store after loading WooCommerce.
if (PHP_SAPI!=='cli' || !defined('OW_FIRSTFLEET_LAB') || !OW_FIRSTFLEET_LAB
    || !defined('ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
    || WP_HOME!=='http://offerwatch.invalid' || $role!=='firstinbox') exit(1);

if ($op==='fault') {
    $id=get_option('ow_ib_ids')[$input['slot']];
    $p=wc_get_product($id);
    $kind=$input['kind'];
    if ($kind==='price') {
        $price=(int)$p->get_price()-500;
        $p->set_sale_price((string)$price);
        $p->set_price((string)$price);
        ib_ok($p->save()===$id);
        ow_reply([(int)wc_get_product($id)->get_price()]);
    }
    if ($kind==='fee') {
        ib_shipping(110000,5500);
        ow_reply([]);
    }
    if ($kind==='profile') ib_shipping(109000,5000);
    elseif ($kind==='private') {
        wp_set_current_user(1);
        ib_ok(get_current_user_id()===1);
    } elseif ($kind==='stock' || $kind==='restore') {
        $p->set_stock_status($kind==='stock'?'outofstock':'instock');
        ib_ok($p->save()===$id);
        if ($kind==='restore') ow_reply([wc_get_product($id)->is_in_stock()]);
    } else ib_ok(false);
    $blocked=ow_firstfleet_publish(time()+900);
    ow_reply([$blocked,ow_firstfleet_export()]);
}

if ($op==='probe') {
    $slot=$input['slot'];
    $kind=$input['kind'];
    $token=file_get_contents(getcwd()."/guest-$slot");
    ib_ok($token);
    $_SERVER['HTTP_CART_TOKEN']=$token;
    $codes=[];
    $request=static function ($route='', $payload=null) use ($token,&$codes) {
        $req=new WP_REST_Request($payload===null?'GET':'POST','/wc/store/v1/cart'.$route);
        $req->set_header('Cart-Token',$token);
        if ($payload!==null) {
            $req->set_header('Content-Type','application/json');
            $req->set_body(wp_json_encode($payload,JSON_THROW_ON_ERROR));
        }
        $res=apply_filters('rest_post_dispatch',rest_do_request($req),rest_get_server(),$req);
        $codes[]=$res->get_status();
        ib_ok(end($codes)===($route==='/add-item'?201:200));
        ib_ok(!get_current_user_id() && !WC()->customer->get_id()
            && $res->get_headers()['Cache-Control']==='private, no-store');
        return json_decode(wp_json_encode($res->get_data(),JSON_THROW_ON_ERROR),true,64,JSON_THROW_ON_ERROR);
    };
    if ($kind==='zone') {
        $request('/update-customer',['shipping_address'=>['country'=>'KR','state'=>'','postcode'=>'04525']]);
    } elseif ($kind==='mixed') {
        $request('/add-item',['id'=>get_option('ow_ib_ids')[0],'quantity'=>1]);
    } else ib_ok($kind==='stock');
    $d=$request();
    ow_reply([$codes,array_column($d['items'],'sku'),$d['shipping_address']['postcode']==='04524',
        array_column($d['errors'],'code'),$d['extensions']['offerwatch-firstwindow']??null]);
}
