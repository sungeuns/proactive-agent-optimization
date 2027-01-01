<?php
// No public route. One fresh guest cart per private CLI invocation.
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();
function hw_need($ok): void {
    if (!$ok) throw new RuntimeException('Unexpected lab state at '.debug_backtrace(DEBUG_BACKTRACE_IGNORE_ARGS,1)[0]['line']);
}
hw_need(PHP_SAPI==='cli' && WP_HTTP_BLOCK_EXTERNAL && DISABLE_WP_CRON && !get_current_user_id() &&
    wp_get_environment_type()==='local' && WC_VERSION==='11.4.1' && $wp_version==='7.2' &&
    get_option('active_plugins')===['woocommerce/woocommerce.php']);
function hw_now(): int {return (int)floor(microtime(true)*1000);}
function hw_counts(): array {
    global $wpdb;
    $ids=fn($status)=>count(wc_get_orders(['limit'=>-1,'return'=>'ids','status'=>$status]));
    return [$ids(array_keys(wc_get_order_statuses())),$ids(['wc-checkout-draft']),
        (int)$wpdb->get_var("SELECT COUNT(*) FROM {$wpdb->wc_reserved_stock}")];
}
function hw_setup(): array {
    hw_need(hw_counts()===[0,0,0] && !get_option('hw_ids'));
    foreach(['manage_stock'=>'yes','notify_no_stock_amount'=>'0','notify_low_stock'=>'no','default_country'=>'KR',
        'notify_no_stock'=>'no','currency'=>'KRW','price_num_decimals'=>'0','enable_coupons'=>'yes',
        'allowed_countries'=>'all','ship_to_countries'=>'all','enable_shipping_calc'=>'yes',
        'calc_taxes'=>'no','default_customer_address'=>'base','coming_soon'=>'no'] as $k=>$v)update_option('woocommerce_'.$k,$v);
    $zone=new WC_Shipping_Zone();
    $zone->set_zone_name('Trial KR');
    $zone->add_location('KR','country');
    $zone->save();
    $id=$zone->add_shipping_method('flat_rate');
    hw_need($id && add_option('hw_rate',"woocommerce_flat_rate_{$id}_settings"));
    $ids=[];
    foreach(['OA','OB'] as $sku){
        $p=new WC_Product_Simple();
        $p->set_name('Trial '.$sku);
        $p->set_sku($sku);
        $p->set_regular_price('120000');
        $p->set_price('120000');
        $p->set_tax_status('none');
        $p->set_manage_stock(true);
        $p->set_stock_quantity(2);
        $p->set_stock_status('instock');
        $p->set_status('publish');
        $ids[$sku]=$p->save();
        hw_need($ids[$sku]);
    }
    hw_need(add_option('hw_ids',$ids));
    return $ids;
}
function hw_set(array $in): array {
    $price=$in['price'];$shipping=$in['shipping'];$fee=$in['fee'];$stock=$in['stock'];
    hw_need(is_int($price)&&$price>=95000&&$price<=98000&&in_array($shipping,[4000,4001],true)
        &&in_array($fee,[0,1],true)&&in_array($stock,[0,1,2],true));
    foreach(get_option('hw_ids') as $id) {
        $p=wc_get_product($id);
        $p->set_sale_price((string)$price);
        $p->set_price((string)$price);
        $p->set_stock_quantity($stock);
        $p->set_stock_status($stock?'instock':'outofstock');
        $p->save();
    }
    update_option(get_option('hw_rate'),['title'=>'Flat','cost'=>(string)$shipping,'tax_status'=>'none','type'=>'order']);
    WC_Cache_Helper::get_transient_version('shipping',true);
    update_option('hw_fee',$fee);
    $coupon=get_option('hw_coupon');
    if ($coupon) {
        $c=new WC_Coupon((int)$coupon);
        $c->set_amount(max(0,min(1000,$price-96000)));
        $c->save();
    }
    return compact('price','shipping','fee','stock')+['at'=>hw_now()];
}
function hw_issue(int $seconds):array {
    hw_need($seconds>=2&&$seconds<=120);
    $start=hw_now();
    $end=(intdiv($start,1000)+$seconds)*1000;
    $id=get_option('hw_ids')['OA'];
    hw_need((int)wc_get_product($id)->get_price()===96000&&(int)get_option(get_option('hw_rate'))['cost']===4000&&(int)get_option('hw_fee')===0);
    foreach(['fixed','adjust'] as $code){
        $c=get_option('hw_terms')?new WC_Coupon('trial'.$code):new WC_Coupon();
        $c->set_code('trial'.$code);
        $c->set_status('publish');
        $c->set_date_expires(intdiv($end,1000));
        $c->set_discount_type('fixed_product');
        $c->set_product_ids([$id]);
        $c->set_amount($code==='fixed'?1000:0);
        $c->set_individual_use(true);
        $c->set_limit_usage_to_x_items(1);
        $cid=$c->save();
        hw_need($cid);
        if ($code==='adjust')update_option('hw_coupon',$cid);
    }
    $terms=compact('start','end');
    update_option('hw_terms',$terms);
    return $terms;
}
function hw_cart(array $in):array {
    $started=hw_now();
    $sku=$in['sku'];$qty=$in['qty'];$zone=$in['zone'];$arm=$in['arm'];
    hw_need(in_array($sku,['OA','OB'],true)&&in_array($zone,['04524','63122'],true)
        &&in_array($qty,[1,2],true)&&in_array($arm,['base','fixed','adjust','cap'],true));
    $ids=get_option('hw_ids');
    $fee=(int)get_option('hw_fee');
    $shipping=(int)get_option(get_option('hw_rate'))['cost'];
    $p=wc_get_product($ids[$sku]);$price=(int)$p->get_price();$stock=$p->get_stock_quantity();
    $terms=get_option('hw_terms');
    $events=[];$checks=[];
    if ($fee) add_action('woocommerce_cart_calculate_fees',static fn($c)=>$c->add_fee('Trial pack',1,false));
    if ($arm==='cap' && $terms) add_action('woocommerce_before_calculate_totals',static function($cart) use($ids,$terms,$shipping,$fee,$price,&$checks){
        $items=$cart->get_cart();
        if (count($items)!==1) return;
        $line=reset($items);
        $time=hw_now();
        $ok=$line['product_id']===$ids['OA']&&$line['quantity']===1&&$cart->get_customer()->get_shipping_country()==='KR'
            &&$cart->get_customer()->get_shipping_postcode()==='04524'&&!$cart->get_applied_coupons()
            &&$time>=$terms['start']&&$time<$terms['end']&&$fee===0&&$shipping===4000&&$price>96000&&$price<=97000;
        $checks[]=[$time,$ok];
        $line['data']->set_price((string)($ok?96000:$price));
    });
    $nonce=null;
    $call=static function($path,$data=null) use(&$nonce,&$events){
        $req=new WP_REST_Request($data===null?'GET':'POST','/wc/store/v1/cart'.$path);
        if ($data!==null){
            hw_need($nonce);
            $req->set_header('Nonce',$nonce);
            $req->set_header('Content-Type','application/json');
            $req->set_body(wp_json_encode($data));
        }
        $before=hw_now();
        $res=rest_do_request($req);
        $status=$res->get_status();
        $events[]=[$path,$before,hw_now(),$status];
        $doc=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
        hw_need(!get_current_user_id() && WC()->customer->get_id()===0);
        if (in_array($status,[200,201],true)){
            $nonce=$res->get_headers()['Nonce']??null;
            hw_need($nonce && !$doc['errors'] && $doc['totals']['currency_code']==='KRW');
        }
        return [$status,$doc];
    };
    try {
        [$status,$empty]=$call('');
        hw_need($status===200&&!$empty['items']&&!$empty['coupons']);
        $dest=['country'=>'KR','state'=>'','postcode'=>$zone];
        [$status,$empty]=$call('/update-customer',['shipping_address'=>$dest,'billing_address'=>$dest]);
        hw_need($status===200&&!$empty['items']&&$empty['shipping_address']['postcode']===$zone);
        [$status,$doc]=$call('/add-item',['id'=>$ids[$sku],'quantity'=>$qty]);
        $bill=$error=$coupon=null;
        if ($status===400){
            $error=$doc['code']??$doc['errors'][0]['code'];
            hw_need(is_string($error));
        }else {
            hw_need($status===201&&!$doc['coupons']);
            if (in_array($arm,['fixed','adjust'],true)){
                $code='trial'.$arm;
                $c=new WC_Coupon($code);
                $amount=(int)$c->get_amount();
                $expiry=$c->get_date_expires()->getTimestamp()*1000;
                hw_need($c->get_product_ids()===[$ids['OA']]&&$c->get_limit_usage_to_x_items()===1);
                $coupon=compact('amount','expiry');
                if ($amount){
                    [$rc,$d]=$call('/apply-coupon',['code'=>$code]);
                    $coupon['status']=$rc;
                    if ($rc===200) {
                        hw_need(array_column($d['coupons'],'code')===[$code]);
                        $doc=$d;
                    }else{
                        hw_need($rc===400);
                        $coupon['error']=$d['code']??$d['errors'][0]['code'];
                        hw_need(is_string($coupon['error']));
                    }
                }
            }
            $item=$doc['items'][0];$t=$doc['totals'];
            $r=$doc['shipping_rates'][0]['shipping_rates'];
            hw_need(count($doc['items'])===1&&$item['quantity']===$qty&&$item['sku']===$sku&&$item['id']===$ids[$sku]
                &&$doc['shipping_address']['postcode']===$zone&&$doc['has_calculated_shipping']&&count($r)===1&&$r[0]['selected']
                &&$r[0]['method_id']==='flat_rate'&&$r[0]['price']===$t['total_shipping']&&$t['currency_minor_unit']===0);
            $bill=[];
            foreach(['items','discount','shipping','fees','tax','price'] as $part)$bill[$part]=(int)$t['total_'.$part];
            $bill['total']=$bill['price'];unset($bill['price']);
            hw_need((int)$item['totals']['line_total']===$bill['items']-$bill['discount']);
        }
    } finally {
        if(WC()->session)WC()->session->destroy_session();
    }
    $finished=hw_now();
    return compact('arm','sku','qty','zone','price','stock','shipping','fee','started','events','checks','status','coupon','bill','error','finished');
}

ow_reply(match($input['op']){
    'setup'=>hw_setup(),
    'set'=>hw_set($input),
    'issue'=>hw_issue($input['seconds']),
    'cart'=>hw_cart($input),
    'close'=>hw_counts()
});
