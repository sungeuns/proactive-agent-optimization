<?php
/** Offline native shipping-class and checkout-draft fixture. No order submission. */
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();
function bs_need($ok) {
    if (!$ok) throw new RuntimeException('Unexpected synthetic guest state at line '.debug_backtrace(DEBUG_BACKTRACE_IGNORE_ARGS,1)[0]['line']);
}
bs_need(PHP_SAPI==='cli' && WP_HTTP_BLOCK_EXTERNAL && DISABLE_WP_CRON && !WP_DEBUG
    && !get_current_user_id() && wp_get_environment_type()==='local' && WC_VERSION==='11.4.1'
    && get_option('active_plugins')===['woocommerce/woocommerce.php']);
function bs_now(){return (int)floor(microtime(true)*1000);}
function bs_counts() {
    global $wpdb;
    $n=fn($st)=>count(wc_get_orders(['limit'=>-1,'return'=>'ids','status'=>$st]));
    return [$n(array_keys(wc_get_order_statuses())), $n(['wc-checkout-draft']),
        (int)$wpdb->get_var("SELECT COUNT(*) FROM {$wpdb->wc_reserved_stock}")];
}
function bs_item($i) {
    static $items=[];
    if(!isset($items[$i])) {
        $sku='BL-'.chr(65+$i);
        $p=wc_get_product(wc_get_product_id_by_sku($sku));
        bs_need($p && $p->get_sku()===$sku && $p->get_price()==='95000' && $p->managing_stock()
            && $p->get_status()==='publish' && $p->get_stock_quantity()===1 && !$p->backorders_allowed());
        $items[$i]=$p;
    }
    return $items[$i];
}
function bs_order($i) {
    $o=wc_get_order(get_option('bs_local')['drafts'][$i]);
    bs_need($o && $o->get_created_via()==='ow-blindspot' && !$o->get_customer_id() && $o->has_status('checkout-draft'));
    return $o;
}
function bs_setup() {
    bs_need(bs_counts()===[0,0,0] && get_option('bs_local')===false);
    foreach (['manage_stock'=>'yes','notify_no_stock_amount'=>'0','notify_low_stock'=>'no','default_country'=>'KR',
        'notify_no_stock'=>'no','hold_stock_minutes'=>'30','currency'=>'KRW','price_num_decimals'=>'0',
        'allowed_countries'=>'all','ship_to_countries'=>'all','enable_shipping_calc'=>'yes',
        'calc_taxes'=>'no','default_customer_address'=>'base','coming_soon'=>'no'] as $key=>$value) update_option('woocommerce_'.$key,$value);
    $drafts=$rates=$classes=[];
    foreach(range(0,7) as $i) {
        $sku='BL-'.chr(65+$i);
        $term=wp_insert_term('Parcel '.$sku,'product_shipping_class');
        bs_need(!is_wp_error($term));
        $classes[]=(int)$term['term_id'];
        $p=new WC_Product_Simple();
        $p->set_name($sku);
        $p->set_sku($sku);
        $p->set_regular_price('95000');
        $p->set_tax_status('none');
        $p->set_shipping_class_id($classes[$i]);
        $p->set_manage_stock(true);
        $p->set_stock_quantity(1);
        $p->set_stock_status('instock');
        $p->set_status('publish');
        $p->save();
        if($i<4) {
            $o=new WC_Order();
            $o->set_created_via('ow-blindspot');
            $o->set_status('checkout-draft');
            $o->set_currency('KRW');
            $o->save();
            bs_need($o->add_product($p,1)>0);
            $o->save();
            $drafts[]=$o->get_id();
        }
    }
    foreach(['KR','JP'] as $country) {
        $zone=new WC_Shipping_Zone();
        $zone->set_zone_name('Sample '.$country);
        $zone->add_location($country,'country');
        $zone->save();
        $method=$zone->add_shipping_method('flat_rate');
        bs_need($method);
        $rates[]="woocommerce_flat_rate_{$method}_settings";
    }
    bs_need(add_option('bs_local',compact('drafts','rates','classes')));
    return bs_counts();
}
function bs_state($mask) {
    $site=get_option('bs_local');
    bs_need(count($mask)===3 && min($mask)>=0 && max($mask)<16);
    foreach(range(0,3) as $j) {
        $held=wc_get_held_stock_quantity(bs_item($j));
        if($mask[0]&(1<<$j)) {
            if($held)wc_release_stock_for_order(bs_order($j));
        } elseif(!$held)wc_reserve_stock_for_order(bs_order($j));
    }
    $prices=[];
    foreach($site['rates'] as $z=>$name){
        $rules=['title'=>'Sample','cost'=>'0','tax_status'=>'none','type'=>'order'];
        foreach($site['classes'] as $j=>$class){
            $rules['class_cost_'.$class]=($j<4 || ($mask[1+$z]&(1<<($j-4))))?'4000':'8000';
        }
        update_option($name,$rules);
        $actual=get_option($name);
        $prices[]=array_map(fn($class)=>(int)$actual['class_cost_'.$class],$site['classes']);
    }
    WC_Cache_Helper::get_transient_version('shipping',true);
    $items=[];
    foreach(range(0,7) as $i) {
        $p=bs_item($i);
        $res=rest_do_request(new WP_REST_Request('GET','/wc/store/v1/products/'.$p->get_id()));
        $doc=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
        bs_need($res->get_status()===200 && $doc['sku']===$p->get_sku() && $p->get_shipping_class_id()===$site['classes'][$i]);
        $items[]=[(int)$doc['prices']['price'],$doc['is_in_stock'],$doc['is_purchasable'],(int)wc_get_held_stock_quantity($p)];
    }
    return ['item'=>$items,'rates'=>$prices,'counts'=>bs_counts(),'at'=>bs_now()];
}
function bs_guest($z) {
    bs_need(in_array($z,[0,1],true));
    [$country,$postcode,$state]=[['KR','04524',''],['JP','1000001','JP13']][$z];
    $dest=compact('country','postcode','state');
    $nonce=null;
    $send=static function($name,$body=null) use (&$nonce) {
        $req=new WP_REST_Request($body===null?'GET':'POST','/wc/store/v1/'.$name);
        if($body!==null) {
            bs_need($nonce);
            $req->set_header('Nonce',$nonce);
            $req->set_header('Content-Type','application/json');
            $req->set_body(wp_json_encode($body));
        }
        $res=rest_do_request($req);
        $status=$res->get_status();
        $doc=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
        bs_need(!get_current_user_id() && WC()->customer->get_id()===0);
        if($status===400){
            bs_need($name==='cart/add-item' && $doc['code']==='woocommerce_rest_product_partially_out_of_stock');
        }else{
            $nonce=$res->get_headers()['Nonce']??null;
            bs_need($nonce && !empty($res->get_headers()['Cart-Token']) && $doc['errors']===[]
                && $doc['totals']['currency_code']==='KRW' && $doc['coupons']===[]);
        }
        return [$status,$doc];
    };
    $rows=[];
    $start=bs_now();
    try {
        foreach([['cart',null],['cart/update-customer',['billing_address'=>$dest,'shipping_address'=>$dest]]] as [$name,$body]){
            [$status,$doc]=$send($name,$body);
            bs_need($status===200 && !$doc['items_count'] && !$doc['items']);
        }
        foreach(range(0,7) as $i) {
            WC()->cart->empty_cart();
            bs_need(WC()->cart->is_empty());
            $p=bs_item($i);
            [$status,$doc]=$send('cart/add-item',['id'=>$p->get_id(),'quantity'=>1]);
            if($status===400){
                $rows[]=[400];
                continue;
            }
            $ad=$doc['shipping_address'];
            bs_need($status===201 && $doc['items_count']===1 && count($doc['items'])===1
                && $ad['country']===$country && str_replace('-','',$ad['postcode'])===$postcode && $ad['state']===$state
                && $doc['needs_shipping'] && $doc['has_calculated_shipping'] && count($doc['shipping_rates'])===1);
            $item=$doc['items'][0];
            $fees=$doc['shipping_rates'][0]['shipping_rates'];
            $totals=$doc['totals'];
            bs_need($item['sku']===$p->get_sku() && $item['quantity']===1 && !$item['backorders_allowed']
                && count($fees)===1 && $fees[0]['selected'] && $fees[0]['method_id']==='flat_rate'
                && $fees[0]['price']===$totals['total_shipping'] && (int)$totals['total_tax']===0
                && $item['totals']['line_total']===$totals['total_items']);
            $rows[]=[201,(int)$totals['total_items'],(int)$totals['total_shipping'],(int)$totals['total_price']];
        }
    } finally {
        if(WC()->session)WC()->session->destroy_session();
    }
    return [$start,$rows,bs_now()];
}
function bs_close() {
    foreach(range(0,3) as $i) {
        $o=bs_order($i);
        wc_release_stock_for_order($o);
        $o->delete(true);
    }
    return bs_counts();
}
ow_reply(match($input['op']){
    'setup'=>bs_setup(),
    'state'=>bs_state($input['mask']),
    'guest'=>bs_guest($input['zone']),
    'close'=>bs_close(),
});
