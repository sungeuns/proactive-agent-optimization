<?php
/** Offline clerk controls and private cart oracle. */
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();
function ck_need($ok) {
    if (!$ok) throw new RuntimeException('Unexpected checkpoint at line '.debug_backtrace(DEBUG_BACKTRACE_IGNORE_ARGS,1)[0]['line']);
}
ck_need(PHP_SAPI==='cli' && WP_HTTP_BLOCK_EXTERNAL && DISABLE_WP_CRON && !WP_DEBUG
    && !get_current_user_id() && wp_get_environment_type()==='local' && WC_VERSION==='11.4.1'
    && get_option('active_plugins')===['woocommerce/woocommerce.php']);
function ck_now(){return (int)floor(microtime(true)*1000);}
function ck_counts() {
    global $wpdb;
    $n=fn($st)=>count(wc_get_orders(['limit'=>-1,'return'=>'ids','status'=>$st]));
    return [$n(array_keys(wc_get_order_statuses())), $n(['wc-checkout-draft']),
        (int)$wpdb->get_var("SELECT COUNT(*) FROM {$wpdb->wc_reserved_stock}")];
}
function ck_guest($zip){
    $begin=ck_now();
    ck_need(in_array($zip,['63122','04524'],true));
    $p=ck_product();
    $res=rest_do_request(new WP_REST_Request('GET','/wc/store/v1/products/'.$p->get_id()));
    $product=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
    ck_need($res->get_status()===200 && $product['sku']==='CL-101');
    $public=[(int)$product['prices']['price'],$product['is_in_stock'],$product['is_purchasable']];
    $nonce=null;
    $send=static function($name,$body=null)use(&$nonce){
        $req=new WP_REST_Request($body===null?'GET':'POST','/wc/store/v1/'.$name);
        if($body!==null) {
            ck_need($nonce);
            $req->set_header('Nonce',$nonce);
            $req->set_header('Content-Type','application/json');
            $req->set_body(wp_json_encode($body));
        }
        $res=rest_do_request($req);
        $status=$res->get_status();
        $doc=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
        ck_need(!get_current_user_id() && WC()->customer->get_id()===0);
        if($status===400){
            ck_need($name==='cart/add-item' && $doc['code']==='woocommerce_rest_product_partially_out_of_stock');
        }else{
            $nonce=$res->get_headers()['Nonce']??null;
            ck_need($nonce && !empty($res->get_headers()['Cart-Token']) && $doc['errors']===[]
                && $doc['totals']['currency_code']==='KRW' && $doc['coupons']===[]);
        }
        return [$status,$doc];
    };
    try {
        $dest=['country'=>'KR','postcode'=>$zip,'state'=>''];
        foreach([['cart',null],['cart/update-customer',['billing_address'=>$dest,'shipping_address'=>$dest]]] as [$name,$body]){
            [$status,$doc]=$send($name,$body);
            ck_need($status===200 && !$doc['items_count'] && !$doc['items']);
        }
        $start=ck_now();
        [$status,$doc]=$send('cart/add-item',['id'=>$p->get_id(),'quantity'=>1]);
        $finish=ck_now();
        $cart=[$status];
        if($status===201) {
            $ad=$doc['shipping_address'];
            ck_need($doc['items_count']===1 && count($doc['items'])===1 && $ad['country']==='KR'
                && $ad['postcode']===$dest['postcode'] && $doc['needs_shipping'] && $doc['has_calculated_shipping']
                && count($doc['shipping_rates'])===1);
            $item=$doc['items'][0];
            $fees=$doc['shipping_rates'][0]['shipping_rates'];
            $totals=$doc['totals'];
            ck_need($item['sku']==='CL-101' && $item['quantity']===1 && !$item['backorders_allowed']
                && count($fees)===1 && $fees[0]['selected'] && $fees[0]['method_id']==='flat_rate'
                && $fees[0]['price']===$totals['total_shipping'] && (int)$totals['total_tax']===0
                && $item['totals']['line_total']===$totals['total_items']);
            $cart=[201,(int)$totals['total_items'],(int)$totals['total_shipping'],(int)$totals['total_price']];
        } else ck_need($status===400);
    } finally {
        if(WC()->session)WC()->session->destroy_session();
    }
    $counts=ck_counts();
    return compact('begin','start','finish','cart','public','counts');
}
function ck_product(){
    $p=wc_get_product(wc_get_product_id_by_sku('CL-101'));
    ck_need($p && $p->get_sku()==='CL-101' && $p->get_regular_price()==='120000' && $p->managing_stock());
    return $p;
}
function ck_order(){
    $o=wc_get_order(get_option('ck_draft'));
    ck_need($o && $o->get_created_via()==='ow-clerk' && !$o->get_customer_id() && $o->has_status('checkout-draft'));
    return $o;
}
function ck_setup(){
    ck_need(ck_counts()===[0,0,0] && !get_option('ck_rates'));
    foreach (['manage_stock'=>'yes','notify_no_stock_amount'=>'0','notify_low_stock'=>'no','default_country'=>'KR',
        'notify_no_stock'=>'no','hold_stock_minutes'=>'30','currency'=>'KRW','price_num_decimals'=>'0',
        'allowed_countries'=>'all','ship_to_countries'=>'all','enable_shipping_calc'=>'yes',
        'calc_taxes'=>'no','default_customer_address'=>'base','coming_soon'=>'no'] as $key=>$value)update_option('woocommerce_'.$key,$value);
    $rates=[];
    foreach (['63122','04524'] as $zip){
        $zone=new WC_Shipping_Zone();
        $zone->set_zone_name('Synthetic '.$zip);
        $zone->add_location('KR','country');
        $zone->add_location($zip,'postcode');
        $zone->save();
        $method=$zone->add_shipping_method('flat_rate');
        ck_need($method);
        $rates[]="woocommerce_flat_rate_{$method}_settings";
        if ($zip==='63122')ck_need(add_option('ck_first',$zone->get_id()));
    }
    ck_need(add_option('ck_rates',$rates));
    $p=new WC_Product_Simple();
    $p->set_name('CL-101');
    $p->set_sku('CL-101');
    $p->set_regular_price('120000');
    $p->set_price('120000');
    $p->set_tax_status('none');
    $p->set_manage_stock(true);
    $p->set_stock_quantity(1);
    $p->set_stock_status('instock');
    $p->set_status('publish');
    $p->save();
    $o=new WC_Order();
    $o->set_created_via('ow-clerk');
    $o->set_status('checkout-draft');
    $o->set_currency('KRW');
    $o->save();
    ck_need($o->add_product($p,1)>0);
    $o->save();
    ck_need(add_option('ck_draft',$o->get_id()));
    return ck_counts();
}
function ck_change($in){
    [$price,$z0,$z1,$hold]=$in['state'];
    $bad=$in['unsupported']??'';
    $p=ck_product();
    ck_need(is_int($price) && $price>=95000 && $price<=120000);
    $p->set_status($bad==='private'?'private':'publish');
    $p->set_virtual($bad==='virtual');
    $p->set_catalog_visibility($bad==='hidden'?'hidden':'visible');
    $p->set_backorders($bad==='orders'?'yes':'no');
    $p->set_sale_price($price===120000?'':(string)$price);
    $p->set_price((string)$price);
    $changes=array_keys($p->get_changes());
    if ($changes) $p->save();
    $changed=[];
    foreach(get_option('ck_rates') as $i=>$key){
        $fee=$i?$z1:$z0;
        ck_need(is_int($fee) && $fee>=0 && $fee<=10000);
        $data=['title'=>'Flat','cost'=>$bad==='formula'?'[qty] * 4000':(string)$fee,'tax_status'=>'none','type'=>'order'];
        if ($bad==='extra')$data['no_class_cost']='2000';
        $changed[]=update_option($key,$data);
    }
    if (in_array(true,$changed,true))WC_Cache_Helper::get_transient_version('shipping',true);
    if ($bad==='multiple'){
        $zone=new WC_Shipping_Zone(get_option('ck_first'));
        ck_need($zone->add_shipping_method('local_pickup'));
    }
    $held=wc_get_held_stock_quantity($p);
    if ($hold && !$held)wc_reserve_stock_for_order(ck_order());
    if (!$hold && $held)wc_release_stock_for_order(ck_order());
    return ['at'=>ck_now(),'counts'=>ck_counts(),'changed'=>$changes,'rates'=>$changed];
}
function ck_close(){
    $o=ck_order();
    wc_release_stock_for_order($o);
    $o->delete(true);
    return ck_counts();
}
ow_reply(match($input['op']){
    'setup'=>ck_setup(),
    'change'=>ck_change($input),
    'guest'=>ck_guest($input['zip']),
    'close'=>ck_close(),
});
