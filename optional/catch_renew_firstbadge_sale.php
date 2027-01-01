<?php
// CLI test only. Never dispatched by a WordPress installation or a public route.
first_ok(PHP_SAPI==='cli' && $role==='badge' && $op==='sale');
$action=$input['action'];
if ($action==='reset') {
    first_user();
    $previous=(int)$p->get_price();
    $p->set_date_on_sale_to(null);
    $p->set_date_on_sale_from(null);
    $p->set_sale_price('');
    $p->set_regular_price('105000');
    $p->set_price('105000');
    first_ok($p->save()===$id);
    $new=wc_get_product($id);
    first_ok(!$new->is_on_sale() && $new->get_sale_price()==='' && !$new->get_date_on_sale_to());
    ow_reply(['previous'=>$previous,'price'=>(int)$new->get_price()]);
}
if ($action==='set') {
    first_user();
    $value=$input['amount'];
    first_ok(in_array($value,[104000,105000,118000],true));
    $p->set_stock_status($input['stock']?'instock':'outofstock');
    $p->set_regular_price('125000');
    $p->set_sale_price((string)$value);
    $p->set_date_on_sale_from($input['start']);
    $p->set_date_on_sale_to($input['stop']);
    $p->set_price((string)$value);
    first_ok($p->save()===$id);
    $new=wc_get_product($id);
    first_ok($new->is_on_sale() && $new->get_date_on_sale_from()->getTimestamp()===$input['start']
        && $new->get_date_on_sale_to()->getTimestamp()===$input['stop']);
    ow_reply(['at'=>(int)(microtime(true)*1000),'amount'=>(int)$new->get_price(),'stock'=>$new->is_in_stock()]);
}
if ($action==='quote'){
    $fee=$input['fee'];
    first_ok(in_array($fee,[0,5000,5001],true));
    if ($fee) add_action('woocommerce_cart_calculate_fees',static function($cart) use($fee){
        if(!$cart->is_empty())$cart->add_fee('처리 비용',$fee,false);
    });
    $now=(int)(microtime(true)*1000);
    $path='/wc/store/v1/cart';
    $empty=rest_do_request(new WP_REST_Request('GET',$path));
    first_ok($empty->get_status()===200 && $empty->get_data()['items']===[]);
    $req=new WP_REST_Request('POST',$path.'/add-item');
    $req->set_header('Nonce',$empty->get_headers()['Nonce']);
    $req->set_header('Content-Type','application/json');
    $req->set_body(wp_json_encode(['id'=>$id,'quantity'=>1]));
    $res=rest_do_request($req);
    $doc=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
    $status=$res->get_status();
    first_ok(!get_current_user_id() && WC()->customer->get_id()===0);
    if ($status===400) {
        $result=['error'=>$doc['code']];
    } else {
        $t=$doc['totals'];
        first_ok($status===201 && count($doc['items'])===1 && $doc['items'][0]['quantity']===1
            && $doc['items'][0]['sku']==='OW-D' && $doc['items'][0]['id']===$id
            && !$doc['needs_shipping'] && !$doc['coupons'] && !$doc['errors']
            && $t['currency_code']==='KRW' && $t['currency_minor_unit']===0 && (int)$t['total_tax']===0);
        $result=['items'=>(int)$t['total_items'],'fee'=>(int)$t['total_fees'],'total'=>(int)$t['total_price']];
    }
    WC()->session->destroy_session();
    ow_reply(['begin'=>$now,'status'=>$status,'result'=>$result,'end'=>(int)(microtime(true)*1000)]);
}
if ($action==='close'){
    global $wpdb;
    wc_scheduled_sales();
    $new=wc_get_product($id);
    ow_reply(['price'=>(int)$new->get_price(),'onSale'=>$new->is_on_sale(),
        'orders'=>count(wc_get_orders(['limit'=>-1,'return'=>'ids'])),
        'holds'=>(int)$wpdb->get_var("SELECT COUNT(*) FROM {$wpdb->wc_reserved_stock}"),
        'customers'=>count(get_users(['role'=>'customer','fields'=>'ids']))]);
}
exit(1);
