<?php
/** Single-item store inside an isolated process. The ledger is experimental. */
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();
function il_need($ok) {
    if (!$ok) throw new RuntimeException('Unexpected checkpoint at line '.debug_backtrace(DEBUG_BACKTRACE_IGNORE_ARGS,1)[0]['line']);
}
il_need(PHP_SAPI==='cli' && WP_HTTP_BLOCK_EXTERNAL && DISABLE_WP_CRON && !WP_DEBUG
    && !get_current_user_id() && wp_get_environment_type()==='local' && WC_VERSION==='11.4.1'
    && get_option('active_plugins')===['woocommerce/woocommerce.php']);
function il_now(){return (int)floor(microtime(true)*1000);}
function il_counts() {
    global $wpdb;
    $n=fn($st)=>count(wc_get_orders(['limit'=>-1,'return'=>'ids','status'=>$st]));
    return [$n(array_keys(wc_get_order_statuses())), $n(['wc-checkout-draft']),
        (int)$wpdb->get_var("SELECT COUNT(*) FROM {$wpdb->wc_reserved_stock}")];
}
function il_product(){
    $p=wc_get_product(wc_get_product_id_by_sku('IL-A'));
    il_need($p && $p->get_sku()==='IL-A' && $p->get_regular_price()==='120000' && $p->managing_stock()
        && $p->get_status()==='publish' && $p->get_stock_quantity()===1 && !$p->backorders_allowed());
    return $p;
}
function il_order(){
    $o=wc_get_order(get_option('il_draft'));
    il_need($o && $o->get_created_via()==='ow-interleave' && !$o->get_customer_id() && $o->has_status('checkout-draft'));
    return $o;
}
function il_rate($fee){
    il_need(is_int($fee) && $fee>0 && $fee<=12000);
    update_option(get_option('il_key'),['title'=>'Sample','cost'=>(string)$fee,'tax_status'=>'none','type'=>'order']);
    WC_Cache_Helper::get_transient_version('shipping',true);
}
function il_setup(){
    il_need(il_counts()===[0,0,0] && !get_option('il_key'));
    foreach (['manage_stock'=>'yes','notify_no_stock_amount'=>'0','notify_low_stock'=>'no','default_country'=>'KR',
        'notify_no_stock'=>'no','hold_stock_minutes'=>'30','currency'=>'KRW','price_num_decimals'=>'0',
        'allowed_countries'=>'all','ship_to_countries'=>'all','enable_shipping_calc'=>'yes',
        'calc_taxes'=>'no','default_customer_address'=>'base','coming_soon'=>'no'] as $key=>$value)update_option('woocommerce_'.$key,$value);
    $zone=new WC_Shipping_Zone();
    $zone->set_zone_name('Sample KR');
    $zone->add_location('KR','country');
    $zone->save();
    $method=$zone->add_shipping_method('flat_rate');
    il_need($method && add_option('il_key',"woocommerce_flat_rate_{$method}_settings"));
    il_rate(4000);
    $p=new WC_Product_Simple();
    $p->set_name('IL-A');
    $p->set_sku('IL-A');
    $p->set_regular_price('120000');
    $p->set_sale_price('95000');
    $p->set_price('95000');
    $p->set_tax_status('none');
    $p->set_manage_stock(true);
    $p->set_stock_quantity(1);
    $p->set_stock_status('instock');
    $p->set_status('publish');
    $p->save();
    $o=new WC_Order();
    $o->set_created_via('ow-interleave');
    $o->set_status('checkout-draft');
    $o->set_currency('KRW');
    $o->save();
    il_need($o->add_product($p,1)>0);
    $o->save();
    il_need(add_option('il_draft',$o->get_id()));
    return il_counts();
}
function il_state() {
    $p=il_product();
    $fee=get_option(get_option('il_key'))['cost'];
    return [(int)$p->get_price(),(int)$fee,(int)wc_get_held_stock_quantity($p)];
}
function il_change($in){
    $begin=il_now();
    [$seq,$field,$price,$fee,$batch,$closed,$reserve,$release]=$in['step'];
    il_need(is_int($seq) && $seq>=0 && $seq<=2 && in_array($field,['init','price','fee'],true)
        && is_int($price) && $price>=80000 && $price<=110000 && is_bool($closed));
    $p=il_product();
    $history=$seq===0?[]:get_option('il_history');
    il_need(count($history)===$seq);
    // Record that an update is in progress before either native write.
    update_option('il_open',[$seq,$batch]);
    if($seq===0 && wc_get_held_stock_quantity($p))wc_release_stock_for_order(il_order());
    if($reserve)wc_reserve_stock_for_order(il_order());
    $events=[];
    $key=get_option('il_key');
    add_action('woocommerce_update_product',static function($id)use(&$events,$p){
        il_need((int)$id===$p->get_id());
        $events[]=[il_now(),'price',(int)get_post_meta($id,'_price',true)];
    },20,1);
    add_action('updated_option',static function($name,$old,$new)use(&$events,$key){
        if($key===$name)$events[]=[il_now(),'fee',(int)$new['cost']];
    },20,3);
    $before=il_now();
    if($field!=='fee'){
        $p->set_sale_price((string)$price);
        $p->set_price((string)$price);
        $p->save();
    }
    if($field!=='price')il_rate($fee);
    $after=il_now();
    if($release)wc_release_stock_for_order(il_order());
    $history[]=[$seq,$batch,$closed,il_state()];
    update_option('il_history',$history);
    if($closed)delete_option('il_open');
    $end=il_now();
    return compact('begin','before','after','end','events');
}
function il_guest(){
    $begin=il_now();
    $history=get_option('il_history');
    $open=get_option('il_open',null);
    $state=il_state();
    $p=il_product();
    $res=rest_do_request(new WP_REST_Request('GET','/wc/store/v1/products/'.$p->get_id()));
    $product=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
    il_need($res->get_status()===200 && $product['sku']==='IL-A');
    $public=[(int)$product['prices']['price'],$product['is_in_stock'],$product['is_purchasable']];
    $nonce=null;
    $send=static function($name,$body=null)use(&$nonce){
        $req=new WP_REST_Request($body===null?'GET':'POST','/wc/store/v1/'.$name);
        if($body!==null) {
            il_need($nonce);
            $req->set_header('Nonce',$nonce);
            $req->set_header('Content-Type','application/json');
            $req->set_body(wp_json_encode($body));
        }
        $res=rest_do_request($req);
        $status=$res->get_status();
        $doc=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
        il_need(!get_current_user_id() && WC()->customer->get_id()===0);
        if($status===400){
            il_need($name==='cart/add-item' && $doc['code']==='woocommerce_rest_product_partially_out_of_stock');
        }else{
            $nonce=$res->get_headers()['Nonce']??null;
            il_need($nonce && !empty($res->get_headers()['Cart-Token']) && $doc['errors']===[]
                && $doc['totals']['currency_code']==='KRW' && $doc['coupons']===[]);
        }
        return [$status,$doc];
    };
    try {
        $dest=['country'=>'KR','postcode'=>'04524','state'=>''];
        foreach([['cart',null],['cart/update-customer',['billing_address'=>$dest,'shipping_address'=>$dest]]] as [$name,$body]){
            [$status,$doc]=$send($name,$body);
            il_need($status===200 && !$doc['items_count'] && !$doc['items']);
        }
        $start=il_now();
        [$status,$doc]=$send('cart/add-item',['id'=>$p->get_id(),'quantity'=>1]);
        $finish=il_now();
        $cart=[$status];
        if($status===201) {
            $ad=$doc['shipping_address'];
            il_need($doc['items_count']===1 && count($doc['items'])===1 && $ad['country']==='KR'
                && $ad['postcode']===$dest['postcode'] && $doc['needs_shipping'] && $doc['has_calculated_shipping']
                && count($doc['shipping_rates'])===1);
            $item=$doc['items'][0];
            $fees=$doc['shipping_rates'][0]['shipping_rates'];
            $totals=$doc['totals'];
            il_need($item['sku']==='IL-A' && $item['quantity']===1 && !$item['backorders_allowed']
                && count($fees)===1 && $fees[0]['selected'] && $fees[0]['method_id']==='flat_rate'
                && $fees[0]['price']===$totals['total_shipping'] && (int)$totals['total_tax']===0
                && $item['totals']['line_total']===$totals['total_items']);
            $cart=[201,(int)$totals['total_items'],(int)$totals['total_shipping'],(int)$totals['total_price']];
        } else il_need($status===400);
    } finally {
        if(WC()->session)WC()->session->destroy_session();
    }
    $counts=il_counts();
    return compact('begin','start','finish','cart','history','open','state','public','counts');
}
function il_close(){
    $o=il_order();
    wc_release_stock_for_order($o);
    $o->delete(true);
    return il_counts();
}
ow_reply(match($input['op']){
    'setup'=>il_setup(),
    'change'=>il_change($input),
    'guest'=>il_guest(),
    'close'=>il_close(),
});
