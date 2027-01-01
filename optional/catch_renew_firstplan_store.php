<?php
// Private, temporary guest carts. Only the local namespace launcher may invoke this file.
if (PHP_SAPI !== 'cli' || $role !== 'firstplan' || !defined('ABSPATH')
    || ABSPATH !== getenv('OW_LAB').'/wordpress/' || getcwd() !== getenv('OW_LAB')
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()
    || WP_HOME !== 'http://offerwatch.invalid' || DB_HOST !== 'localhost:'.getcwd().'/store.sock'
    || is_file(ABSPATH.'wp-config.php') || get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);

function fp_ok($value) {
    if (!$value) throw new RuntimeException('Unexpected local state at line '.debug_backtrace(DEBUG_BACKTRACE_IGNORE_ARGS,1)[0]['line']);
}
function fp_shipping($min,$cost) {
    [$flat,$free]=get_option('ow_fp_methods');
    update_option("woocommerce_flat_rate_{$flat}_settings",['cost'=>(string)$cost,'tax_status'=>'none','type'=>'order']);
    update_option("woocommerce_free_shipping_{$free}_settings",[
        'requires'=>'min_amount','min_amount'=>(string)$min,'ignore_discounts'=>'no']);
    WC_Cache_Helper::get_transient_version('shipping',true);
}
function fp_seed($prices) {
    fp_ok(!get_option('ow_fp_ids') && !WC_Shipping_Zones::get_zones() && !wp_count_posts('product')->publish);
    foreach (['default_country'=>'KR','currency'=>'KRW','price_num_decimals'=>'0','calc_taxes'=>'no',
        'enable_shipping_calc'=>'yes','allowed_countries'=>'all','ship_to_countries'=>'all',
        'default_customer_address'=>'base','coming_soon'=>'no','enable_coupons'=>'yes',
        'shipping_hide_rates_when_free'=>'yes'] as $key=>$value) update_option('woocommerce_'.$key,$value);
    $zone=new WC_Shipping_Zone();
    $zone->set_zone_name('Synthetic');
    $zone->add_location('KR','country');
    $zone->save();
    $methods=[$zone->add_shipping_method('flat_rate'),$zone->add_shipping_method('free_shipping')];
    fp_ok($methods[0] && $methods[1] && add_option('ow_fp_methods',$methods));
    fp_shipping(82000,4800);
    $coupon=new WC_Coupon();
    $coupon->set_code('lab2300');
    $coupon->set_discount_type('fixed_cart');
    $coupon->set_amount(2300);
    $coupon->set_date_expires(time()+86400);
    fp_ok($coupon->save());
    $ids=[];
    $end=time()+7200;
    foreach ($prices as $index=>$price) {
        $p=new WC_Product_Simple();
        $p->set_name("Guest $index");
        $p->set_status('publish');
        $p->set_sku("PLAN-$index");
        $p->set_tax_status('none');
        $p->set_regular_price('120000');
        $p->set_sale_price((string)$price);
        $p->set_price((string)$price);
        $p->set_date_on_sale_to($end);
        $ids[]=$p->save();
    }
    fp_ok(add_option('ow_fp_ids',$ids));
    return compact('ids','end');
}
function fp_public() {
    global $wpdb;
    $ids=get_option('ow_fp_ids');
    $req=new WP_REST_Request('GET','/wc/store/v1/products');
    $req->set_query_params(['orderby'=>'id','order'=>'asc','per_page'=>100]);
    $server=rest_get_server();
    $res=apply_filters('rest_post_dispatch',rest_do_request($req),$server,$req);
    fp_ok($res->get_status()===200 && !$GLOBALS['current_user']->ID);
    $data=apply_filters('rest_pre_echo_response',$server->response_to_data($res,false),$server,$req);
    $body=wp_json_encode($data,JSON_THROW_ON_ERROR);
    $rows=json_decode($body,true,64,JSON_THROW_ON_ERROR);
    fp_ok(array_column($rows,'id')===$ids);
    $prices=[];
    foreach ($rows as $index=>$item) {
        fp_ok($item['sku']==="PLAN-$index" && $item['on_sale'] && $item['is_in_stock'] &&
            $item['is_purchasable'] && !$item['is_on_backorder'] &&
            $item['prices']['currency_code']==='KRW' && !$item['prices']['currency_minor_unit']);
        $prices[]=(int)$item['prices']['price'];
    }
    $ends=array_unique(array_map(static fn($id)=>wc_get_product($id)->get_date_on_sale_to()->getTimestamp(),$ids));
    fp_ok(count($ends)===1);
    $before=$wpdb->num_queries;
    [$flat,$free]=get_option('ow_fp_methods');
    $cost=(int)get_option("woocommerce_flat_rate_{$flat}_settings")['cost'];
    $min=(int)get_option("woocommerce_free_shipping_{$free}_settings")['min_amount'];
    $coupon=new WC_Coupon('lab2300');
    $amount=(int)$coupon->get_amount();
    $expiry=$coupon->get_date_expires()->getTimestamp();
    $at=time();
    $active=$at<=$expiry;
    $sql=$wpdb->num_queries-$before;
    $digest=static fn($a)=>substr(hash('sha256',wp_json_encode($a)),0,32);
    $terms=[$min,$cost,$amount,$expiry];
    $markers=[$digest($terms),$digest([...$terms,$active]),$digest([$min,$cost]),$digest([$amount,$expiry,$active])];
    return ['sha256'=>hash('sha256',$body),'bytes'=>strlen($body),'modified'=>$res->get_headers()['Last-Modified'],
        'prices'=>$prices,'end'=>$ends[0],'at'=>$at,'terms'=>$terms,'markers'=>$markers,'sql'=>$sql];
}
function fp_cart($slot,$op,$arm,$remaining) {
    fp_ok(is_int($slot) && $slot>=0 && $slot<24);
    fp_ok(in_array($arm,['all','fresh','near','boundary','lag','fill','plan','search'],true));
    fp_ok($remaining>=1 && $remaining<=6);
    $file=getcwd()."/$arm-guest-$slot";
    $id=get_option('ow_fp_ids')[$slot%12];
    $nonce=$token=null;
    if ($op==='return') {
        fp_ok(is_file($file));
        $_SERVER['HTTP_CART_TOKEN']=$token=file_get_contents($file);
    }
    $codes=[];
    $bytes=0;
    $request=static function($route,$payload=null) use (&$nonce,&$codes,&$bytes,&$token) {
        $req=new WP_REST_Request($payload===null?'GET':'POST','/wc/store/v1/cart'.$route);
        if ($payload!==null) {
            fp_ok($nonce);
            $req->set_header('Nonce',$nonce);
            $req->set_header('Content-Type','application/json');
            $req->set_body(wp_json_encode($payload));
        } elseif ($token) $req->set_header('Cart-Token',$token);
        $res=rest_do_request($req);
        $codes[]=$status=$res->get_status();
        $nonce=$res->get_headers()['Nonce']??null;
        $token=$res->get_headers()['Cart-Token']??null;
        $body=wp_json_encode($res->get_data(),JSON_THROW_ON_ERROR);
        $bytes+=strlen($body);
        $cart=json_decode($body,true,64,JSON_THROW_ON_ERROR);
        if ($status===400 && $route==='/apply-coupon') {
            fp_ok($cart['code']==='woocommerce_rest_cart_coupon_error');
            return null;
        }
        fp_ok($status===($route==='/add-item'?201:200) && !get_current_user_id() && !WC()->customer->get_id());
        return $cart;
    };
    $at=time();
    $cart=$request('');
    if ($op!=='return') {
        fp_ok(!$cart['items'] && !$cart['coupons']);
        $address=['country'=>'KR','postcode'=>'04524','state'=>''];
        $request('/update-customer',['shipping_address'=>$address,'billing_address'=>$address]);
        $cart=$request('/add-item',['id'=>$id,'quantity'=>1]);
        if ($slot>=12) $cart=$request('/apply-coupon',['code'=>'lab2300'])??$request('');
        if ($op==='prime') {
            fp_ok($token && !file_exists($file) && file_put_contents($file,$token));
            chmod($file,0600);
        }
    }
    $out=[];
    do {
        fp_ok(count($cart['items'])===1 && $cart['items'][0]['id']===$id && $cart['items'][0]['quantity']===1
            && $cart['shipping_address']['country']==='KR' && $cart['shipping_address']['postcode']==='04524'
            && $cart['needs_shipping'] && $cart['has_calculated_shipping'] && count($cart['shipping_rates'])===1);
        $rates=$cart['shipping_rates'][0]['shipping_rates'];
        $t=$cart['totals'];
        fp_ok($t['currency_code']==='KRW' && !$t['currency_minor_unit'] && !$t['total_tax'] && !$t['total_fees']
            && count($rates)===1 && $rates[0]['selected'] && (int)$rates[0]['price']===(int)$t['total_shipping']);
        fp_ok(array_column($cart['coupons'],'code')===($t['total_discount']?['lab2300']:[]));
        $errors=array_column($cart['errors'],'code');
        $out[]=[(int)$t['total_items'],(int)$t['total_discount'],(int)$t['total_shipping'],(int)$t['total_price'],$errors];
        if (!$errors || count($out)>1 || $remaining===1) break;
        $cart=$request('');
    } while (true);
    return [$slot,$at,time(),$codes,$bytes,$out];
}
$op=$input['op'];
if ($op==='seed') ow_reply(fp_seed($input['prices']));
if ($op==='edit') {
    fp_shipping($input['min'],$input['cost']);
    if ($input['short']) {
        $coupon=new WC_Coupon('lab2300');
        $coupon->set_date_expires(time()+35);
        fp_ok($coupon->save());
    }
    ow_reply([true]);
}
if ($op==='publish') {
    $next=$input['announced'];
    fp_ok(count($next)===3 && $next[0]>=1);
    fp_ok(update_option('ow_fp_next',$next));
    ow_reply([true]);
}
if ($op==='read') ow_reply(fp_public()+['announced'=>get_option('ow_fp_next')]);
if ($op==='end') ow_reply([count(wc_get_orders(['limit'=>-1,'return'=>'ids','status'=>array_merge(array_keys(wc_get_order_statuses()),['wc-checkout-draft'])]))]);
fp_ok(in_array($op,['prime','fresh','return'],true));
ow_reply(fp_cart($input['slot'],$op,$input['arm'],$input['remaining']));
