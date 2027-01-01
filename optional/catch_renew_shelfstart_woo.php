<?php
// Unmodified Woo product exporter and anonymous Store API in a disposable shop.
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();

function shelf_need($condition) {
    if (!$condition) throw new RuntimeException('Unexpected trial state at '.debug_backtrace(DEBUG_BACKTRACE_IGNORE_ARGS,1)[0]['line']);
}
shelf_need(PHP_SAPI==='cli' && WP_HTTP_BLOCK_EXTERNAL && DISABLE_WP_CRON &&
    !get_current_user_id() && wp_get_environment_type()==='local' &&
    WC_VERSION==='11.4.1' && $wp_version==='7.2' && get_option('active_plugins')===['woocommerce/woocommerce.php']);
function shelf_now(): int {return (int)floor(microtime(true)*1000);}
function shelf_counts(): array {
    global $wpdb;
    $ids=fn($status)=>count(wc_get_orders(['limit'=>-1,'return'=>'ids','status'=>$status]));
    return [$ids(array_keys(wc_get_order_statuses())),$ids(['wc-checkout-draft']),
        (int)$wpdb->get_var("SELECT COUNT(*) FROM {$wpdb->wc_reserved_stock}")];
}
function shelf_setup(): array {
    shelf_need(shelf_counts()===[0,0,0] && !get_option('shelf_ids'));
    foreach (['manage_stock'=>'yes','notify_no_stock_amount'=>'0','notify_low_stock'=>'no','default_country'=>'KR',
        'notify_no_stock'=>'no','hold_stock_minutes'=>'30','currency'=>'KRW','price_num_decimals'=>'0',
        'allowed_countries'=>'all','ship_to_countries'=>'all','enable_shipping_calc'=>'yes',
        'calc_taxes'=>'no','default_customer_address'=>'base','coming_soon'=>'no'] as $k=>$v)update_option('woocommerce_'.$k,$v);
    $rates=[];
    foreach (['04524','63122'] as $zip) {
        $zone=new WC_Shipping_Zone();
        $zone->set_zone_name('Test '.$zip);
        $zone->add_location('KR','country');
        $zone->add_location($zip,'postcode');
        $zone->save();
        $instance=$zone->add_shipping_method('flat_rate');
        shelf_need($instance);
        $rates[$zip]="woocommerce_flat_rate_{$instance}_settings";
    }
    shelf_need(add_option('shelf_rates',$rates));
    $ids=[];
    foreach(range('A','H') as $letter) {
        $sku='OW-'.$letter;
        $p=new WC_Product_Simple();
        $p->set_name('Demo '.$letter);
        $p->set_sku($sku);
        $p->set_regular_price('120000');
        $p->set_price('120000');
        $p->set_tax_status('none');
        $p->set_manage_stock(true);
        $p->set_stock_quantity(1);
        $p->set_stock_status('instock');
        $p->set_status('publish');
        $ids[$sku]=$p->save();
        shelf_need($ids[$sku]);
    }
    shelf_need(add_option('shelf_ids',$ids));
    $manager=wp_insert_user(['user_login'=>'trial-manager','role'=>'shop_manager','user_pass'=>bin2hex(random_bytes(24))]);
    shelf_need(!is_wp_error($manager) && add_option('shelf_manager',$manager));
    $drafts=[];
    foreach(['OW-C','OW-D'] as $sku) {
        $o=new WC_Order();
        $o->set_status('checkout-draft');
        $o->set_created_via('ow-shelf');
        $o->set_currency('KRW');
        $o->save();
        shelf_need($o->add_product(wc_get_product($ids[$sku]),1)>0);
        $drafts[$sku]=$o->save();
    }
    shelf_need(add_option('shelf_drafts',$drafts));
    return $ids;
}

function shelf_release(bool $delete=false) {
    foreach(get_option('shelf_drafts') as $sku=>$id){
        $o=wc_get_order($id);
        shelf_need($o && !$o->get_customer_id() && $o->has_status('checkout-draft') && $o->get_created_via()==='ow-shelf');
        wc_release_stock_for_order($o);
        if ($delete) $o->delete(true);
    }
}
function shelf_change(array $in): array {
    shelf_release();
    $ids=get_option('shelf_ids');
    foreach($ids as $sku=>$id){
        $p=wc_get_product($id);
        $amount=$in['prices'][$sku];
        $available=$in['out']!==$sku;
        shelf_need($p && $p->get_sku()===$sku && $p->get_regular_price()==='120000'
            && is_int($amount) && $amount>=95000 && $amount<=97000);
        $p->set_sale_price((string)$amount);
        $p->set_price((string)$amount);
        $p->set_stock_quantity((int)$available);
        $p->set_stock_status($available?'instock':'outofstock');
        $p->save();
    }
    foreach(get_option('shelf_rates') as $zip=>$key){
        $price=$in['rates'][$zip];
        shelf_need(in_array($price,[4000,4001],true));
        update_option($key,['title'=>'Flat','cost'=>(string)$price,'tax_status'=>'none','type'=>'order']);
    }
    WC_Cache_Helper::get_transient_version('shipping',true);
    $sku=$in['reserve'];
    if ($sku) {
        shelf_need(in_array($sku,['OW-C','OW-D'],true));
        wc_reserve_stock_for_order(wc_get_order(get_option('shelf_drafts')[$sku]));
    }
    update_option('shelf_extra',$in['extra']??'');
    return ['at'=>shelf_now(),'counts'=>shelf_counts()];
}

function shelf_export(): array {
    wp_set_current_user(get_option('shelf_manager'));
    shelf_need(current_user_can('edit_products') && current_user_can('export') && current_user_can('manage_woocommerce'));
    require_once WC_ABSPATH.'includes/export/class-wc-product-csv-exporter.php';
    $x=new WC_Product_CSV_Exporter();
    $x->set_filename('shelf-'.bin2hex(random_bytes(6)).'.csv');
    $x->set_product_ids_to_export(array_values(get_option('shelf_ids')));
    $x->set_columns_to_export(['id','type','sku','published','catalog_visibility','date_on_sale_from','date_on_sale_to',
        'tax_status','stock_status','stock','backorders','sale_price','regular_price','shipping_class_id','parent_id']);
    shelf_need($x->generate_file() && $x->get_percent_complete()>=100);
    $raw=$x->get_headers_row_file().$x->get_file();
    return ['csv'=>$raw,'bytes'=>strlen($raw),'sha256'=>hash('sha256',$raw),'at'=>shelf_now()];
}
function shelf_public(): array {
    $req=new WP_REST_Request('GET','/wc/store/v1/products');
    $req->set_param('per_page',100);
    $res=rest_do_request($req);
    shelf_need($res->get_status()===200);
    $items=[];
    foreach(json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR) as $row){
        $items[$row['sku']]=[$row['id'],(int)$row['prices']['price'],$row['is_in_stock'],$row['is_purchasable']];
    }
    $rates=$held=[];
    foreach(get_option('shelf_rates') as $zip=>$key)$rates[$zip]=(int)get_option($key)['cost'];
    foreach(get_option('shelf_ids') as $sku=>$id)$held[$sku]=(int)wc_get_held_stock_quantity(wc_get_product($id));
    return ['at'=>shelf_now(),'items'=>$items,'rates'=>$rates,'held'=>$held];
}
function shelf_cart(array $in): array {
    $started=shelf_now();
    $sku=$in['sku']; $zip=$in['zone'];
    $id=get_option('shelf_ids')[$sku];
    shelf_need($id && in_array($zip,['04524','63122'],true));
    $nonce=null;
    $send=static function($route,$params=null) use (&$nonce) {
        $req=new WP_REST_Request($params===null?'GET':'POST','/wc/store/v1/cart'.$route);
        if ($params!==null) {
            shelf_need($nonce);
            $req->set_header('Nonce',$nonce);
            $req->set_header('Content-Type','application/json');
            $req->set_body(wp_json_encode($params));
        }
        $res=rest_do_request($req);
        $doc=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
        $status=$res->get_status();
        shelf_need(!get_current_user_id() && WC()->customer->get_id()===0);
        if ($route!=='/add-item')shelf_need($status===200 && !$doc['items'] && !$doc['items_count']);
        else shelf_need(in_array($status,[201,400],true));
        if ($status!==400){
            $nonce=$res->get_headers()['Nonce']??null;
            shelf_need($nonce && $doc['errors']===[] && !$doc['coupons'] && $doc['totals']['currency_code']==='KRW');
        }
        return [$status,$doc];
    };
    try {
        $send('');
        $dest=['country'=>'KR','state'=>'','postcode'=>$zip];
        $send('/update-customer',['shipping_address'=>$dest,'billing_address'=>$dest]);
        [$status,$doc]=$send('/add-item',['id'=>$id,'quantity'=>1]);
        $finished=shelf_now();
        if ($status===400) {
            $error=$doc['code']??($doc['errors'][0]['code']??null);
            shelf_need(is_string($error));
            return compact('status','started','finished','error');
        }
        $item=$doc['items'][0];
        $s=$doc['shipping_rates'][0]['shipping_rates'];
        $t=$doc['totals'];
        shelf_need(count($doc['items'])===1 && $item['quantity']===1 && $item['sku']===$sku && $item['id']===$id &&
            $doc['shipping_address']['postcode']===$zip && $doc['has_calculated_shipping'] && count($s)===1 &&
            $s[0]['selected'] && $s[0]['method_id']==='flat_rate' && $s[0]['price']===$t['total_shipping'] &&
            (int)$t['total_tax']===0 && (int)$t['currency_minor_unit']===0);
        $unit=(int)$t['total_items']; $shipping=(int)$t['total_shipping']; $fee=(int)$t['total_fees']; $total=(int)$t['total_price'];
        shelf_need($unit+$shipping+$fee===$total);
        return compact('status','started','finished','unit','shipping','fee','total');
    } finally {
        if(WC()->session)WC()->session->destroy_session();
    }
}
if ($input['op']==='close') {
    shelf_release(true);
    ow_reply(shelf_counts());
}
ow_reply(match($input['op']){
    'setup'=>shelf_setup(),
    'change'=>shelf_change($input),
    'export'=>shelf_export(),
    'public'=>shelf_public(),
    'cart'=>shelf_cart($input)
});
