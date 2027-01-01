<?php
// Runs only in the temporary store created by optional.woo.runtime.
if (PHP_SAPI!=='cli' || !defined('ABSPATH') || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL ||
    !defined('DISABLE_WP_CRON') || !DISABLE_WP_CRON || WP_HOME!=='http://offerwatch.invalid' ||
    !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_-]+$~D', getcwd()) || getenv('OW_LAB')!==getcwd() ||
    DB_HOST!=='localhost:'.getcwd().'/store.sock' || ABSPATH!==getcwd().'/wordpress/' ||
    is_file(ABSPATH.'wp-config.php') || get_current_user_id() || WC_VERSION!=='11.4.1' ||
    $wp_version!=='7.2' || get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);

function rz_need($ok) {
    if (!$ok) throw new RuntimeException('Unexpected zone trial state, line '.debug_backtrace(DEBUG_BACKTRACE_IGNORE_ARGS,1)[0]['line']);
}

function rz_setup($in) {
    rz_need(!get_option('ow_rz_products') && !WC_Shipping_Zones::get_zones());
    foreach (['default_country'=>'KR','currency'=>'KRW','price_num_decimals'=>'0','calc_taxes'=>'no',
        'enable_shipping_calc'=>'yes','allowed_countries'=>'all','ship_to_countries'=>'all',
        'default_customer_address'=>'base','coming_soon'=>'no','enable_coupons'=>'no',
        'shipping_hide_rates_when_free'=>$in['hide']?'yes':'no'] as $k=>$v) update_option('woocommerce_'.$k,$v);
    $term=wp_insert_term('Bulky','product_shipping_class',['slug'=>'bulky']);
    rz_need(is_array($term));
    $class=(int)$term['term_id'];
    foreach ($in['zones'] as $index=>[$name,$pattern,$cost]) {
        $zone=new WC_Shipping_Zone();
        $zone->set_zone_name($name);
        $zone->set_zone_order($index+1);
        $zone->add_location('KR','country');
        if ($pattern!==null) $zone->add_location($pattern,'postcode');
        $zone->save();
        $flat=$zone->add_shipping_method('flat_rate');
        $free=$zone->add_shipping_method('free_shipping');
        rz_need($flat && $free);
        update_option("woocommerce_flat_rate_{$flat}_settings",[
            'cost'=>(string)$cost,'tax_status'=>'none','type'=>'order','class_cost_'.$class=>'1500']);
        update_option("woocommerce_free_shipping_{$free}_settings",[
            'requires'=>'min_amount','min_amount'=>'100000','ignore_discounts'=>'no']);
    }
    WC_Cache_Helper::get_transient_version('shipping',true);
    $products=[];
    foreach ($in['prices'] as $sku=>$price) {
        $item=new WC_Product_Simple();
        $item->set_name('Zone trial '.$sku);
        $item->set_sku('LAB-'.$sku);
        $item->set_status('publish');
        $item->set_tax_status('none');
        $item->set_regular_price('120000');
        $item->set_sale_price((string)$price);
        $item->set_price((string)$price);
        if ($sku==='D') $item->set_shipping_class_id($class);
        $products[$sku]=$item->save();
        rz_need($products[$sku]);
    }
    rz_need(add_option('ow_rz_products',$products));
    return [count($products)];
}

function rz_snapshot() {
    $zones=[];
    $class=get_term_by('slug','bulky','product_shipping_class')->term_id;
    foreach (WC_Shipping_Zones::get_zones() as $record) {
        $zone=new WC_Shipping_Zone($record['zone_id']);
        $loc=[];
        foreach ($zone->get_zone_locations() as $location) $loc[$location->type]=$location->code;
        rz_need($loc['country']==='KR');
        $list=array_values($zone->get_shipping_methods(true));
        rz_need(count($list)===2 && $list[0]->id==='flat_rate' && $list[1]->id==='free_shipping');
        rz_need($list[0]->get_option('type')==='order' && $list[1]->get_option('requires')==='min_amount');
        $zones[]=[$zone->get_zone_name(),$loc['postcode']??null,(int)$list[0]->get_option('cost'),
            (int)$list[0]->get_option('class_cost_'.$class),(int)$list[1]->get_option('min_amount')];
    }
    return ['zones'=>$zones,'hide'=>get_option('woocommerce_shipping_hide_rates_when_free')==='yes',
        'orders'=>count(wc_get_orders(['limit'=>-1,'return'=>'ids','status'=>array_merge(array_keys(wc_get_order_statuses()),['wc-checkout-draft'])]))];
}

function rz_probe($in) {
    $special=static fn($zip)=>in_array($zip,['04531','04537','63122'],true);
    if ($in['hook']==='rate') {
        add_filter('woocommerce_package_rates',static function($rates,$package) use ($special) {
            if ($special($package['destination']['postcode'])) {
                foreach ($rates as $rate) if ($rate->get_method_id()==='flat_rate') $rate->set_cost($rate->get_cost()+1200);
            }
            return $rates;
        },90,2);
    } elseif ($in['hook']==='fee') {
        add_action('woocommerce_cart_calculate_fees',static function($cart) use ($special) {
            if (!$cart->is_empty() && $special(WC()->customer->get_shipping_postcode())) $cart->add_fee('Local fee',2000,false);
        });
    } elseif ($in['hook']==='building') {
        add_action('woocommerce_cart_calculate_fees',static function($cart) {
            if (!$cart->is_empty() && WC()->customer->get_shipping_address_1()==='Lab 2') $cart->add_fee('Building fee',2500,false);
        });
    } else rz_need($in['hook']===null);
    $nonce=null;
    $request=static function($route,$params=null) use (&$nonce) {
        $req=new WP_REST_Request($params===null?'GET':'POST','/wc/store/v1/cart'.$route);
        if ($params!==null) {
            rz_need($nonce);
            $req->set_header('Nonce',$nonce);
            $req->set_header('Content-Type','application/json');
            $req->set_body(wp_json_encode($params));
        }
        $response=rest_do_request($req);
        rz_need($response->get_status()===($route==='/add-item'?201:200));
        $nonce=$response->get_headers()['Nonce']??null;
        $cart=json_decode(wp_json_encode($response->get_data()),true,64,JSON_THROW_ON_ERROR);
        rz_need(!get_current_user_id() && WC()->customer->get_id()===0 && !$cart['coupons'] && !$cart['errors'] &&
            $cart['totals']['currency_code']==='KRW' && (int)$cart['totals']['currency_minor_unit']===0 && !$cart['totals']['total_tax']);
        return $cart;
    };
    try {
        $empty=$request('');
        rz_need(!$empty['items']);
        $address=['country'=>'KR','state'=>'','postcode'=>$in['zip'],'address_1'=>'Lab '.$in['unit']];
        $request('/update-customer',['shipping_address'=>$address,'billing_address'=>$address]);
        $id=get_option('ow_rz_products')[$in['sku']];
        $cart=$request('/add-item',['id'=>$id,'quantity'=>1]);
        rz_need(count($cart['items'])===1 && $cart['items'][0]['id']===$id && $cart['items'][0]['quantity']===1);
        rz_need($cart['shipping_address']['postcode']===$in['zip'] && $cart['shipping_address']['country']==='KR');
        rz_need($cart['shipping_address']['address_1']===$address['address_1']);
        rz_need($cart['needs_shipping'] && count($cart['shipping_rates'])===1);
        $packages=WC()->cart->get_shipping_packages();
        rz_need(count($packages)===1 && $packages[0]['destination']['postcode']===$in['zip']);
        $zone=WC_Shipping_Zones::get_zone_matching_package($packages[0]);
        $instances=array_keys($zone->get_shipping_methods(true));
        $rates=[];
        foreach ($cart['shipping_rates'][0]['shipping_rates'] as $r) {
            rz_need(in_array((int)$r['instance_id'],$instances,true));
            $rates[]=[$r['method_id'],(int)$r['price'],$r['selected']];
        }
        $totals=$cart['totals'];
        return [$in['sku'],$in['zip'],$in['unit'],$zone->get_zone_name(),(int)$totals['total_items'],wc_get_product($id)->get_shipping_class(),
            $rates,(int)$totals['total_shipping'],(int)$totals['total_fees'],(int)$totals['total_price']];
    } finally {
        if (WC()->session) WC()->session->destroy_session();
    }
}
ow_reply(match($input['op']){
    'setup'=>rz_setup($input),
    'snapshot'=>rz_snapshot(),
    'probe'=>rz_probe($input),
});
