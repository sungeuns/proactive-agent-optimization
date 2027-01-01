<?php
// Private synthetic catalog and independent guest carts. No network transport or order.
if (PHP_SAPI!=='cli' || !defined('ABSPATH') || ABSPATH!==getenv('OW_LAB').'/wordpress/') exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
if (get_current_user_id() || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || wp_get_environment_type()!=='local') exit(1);

function parcel_assert($ok, string $why) {
    if (!$ok) throw new RuntimeException($why);
}

function parcel_install(): array {
    parcel_assert(!wc_get_product_id_by_sku('OW-PARCEL'),'use fresh fixture');
    foreach ([
        'coming_soon'=>'no','currency'=>'KRW','price_num_decimals'=>'0',
        'default_country'=>'KR','default_customer_address'=>'base',
        'allowed_countries'=>'all','ship_to_countries'=>'all','enable_shipping_calc'=>'yes',
        'enable_coupons'=>'no','calc_taxes'=>'no','tax_based_on'=>'shipping',
        'prices_include_tax'=>'no','tax_display_shop'=>'excl','tax_display_cart'=>'excl',
        'shipping_hide_rates_when_free'=>'yes','hide_out_of_stock_items'=>'no',
    ] as $key=>$value) update_option('woocommerce_'.$key,$value);
    WC_Tax::_insert_tax_rate([
        'tax_rate_country'=>'KR','tax_rate_state'=>'','tax_rate'=>'10.0000',
        'tax_rate_name'=>'Synthetic tax','tax_rate_priority'=>1,'tax_rate_compound'=>0,
        'tax_rate_shipping'=>1,'tax_rate_order'=>1,'tax_rate_class'=>'',
    ]);
    $p=new WC_Product_Simple();
    $p->set_name('Parcel lamp');
    $p->set_sku('OW-PARCEL');
    $p->set_status('publish');
    $p->set_regular_price('105000');
    $p->set_tax_status('none');
    $id=$p->save();
    return ['id'=>$id,'start'=>time()];
}

function parcel_zone(int $order, string $restriction, array $spec) {
    $z=new WC_Shipping_Zone();
    $z->set_zone_name('Test '.$order);
    $z->set_zone_order($order);
    $z->add_location('KR','country');
    if ($restriction!=='') $z->add_location($restriction,'postcode');
    $z->save();
    $methods=[];
    foreach ($spec['methods'] as $value) {
        $type=$value==='free'?'free_shipping':'flat_rate';
        $instance=$z->add_shipping_method($type);
        parcel_assert($instance,'no instance');
        $key='woocommerce_'.$type.'_'.$instance.'_settings';
        if ($type==='free_shipping') {
            $settings=['title'=>'Free','requires'=>'min_amount','min_amount'=>(string)$spec['minimum'],
                'ignore_discounts'=>'no'];
        } else {
            $cost=$value==='formula'?'1000 + ( 3000 * [qty] )':(string)$value;
            $settings=['title'=>'Parcel','cost'=>$cost,'tax_status'=>!empty($spec['tax'])?'taxable':'none','type'=>'order'];
            if ($spec['class_extra']==='unassigned') $settings['no_class_cost']='4000';
            if ($spec['class_extra']==='assigned') $settings['class_cost_'.get_option('parcel_oversize')]='4000';
        }
        update_option($key,$settings);
        $methods[]=$key;
    }
    return $methods;
}

function parcel_set(WC_Product $p,array $spec): array {
    $old=get_option('parcel_input');
    $sale=$spec['sale'];
    if ($spec['class_extra']==='assigned' && !get_option('parcel_oversize')) {
        $term=wp_insert_term('Oversize','product_shipping_class');
        parcel_assert(!is_wp_error($term),'cannot create test class');
        update_option('parcel_oversize',(int)$term['term_id']);
    }
    $p->set_shipping_class_id($spec['class_extra']==='assigned'?(int)get_option('parcel_oversize'):0);
    $p->set_tax_status($spec['tax']?'taxable':'none');
    $p->set_stock_status($spec['stock']?'instock':'outofstock');
    $p->set_regular_price((string)($sale?$spec['regular']:$spec['price']));
    $p->set_sale_price($sale?(string)$spec['price']:'');
    // WC_DateTime object replacement can mark a product dirty even at the same epoch.
    if (($sale[0]??null)!==$p->get_date_on_sale_from('edit')?->getTimestamp())
        $p->set_date_on_sale_from($sale[0]??null);
    if (($sale[1]??null)!==$p->get_date_on_sale_to('edit')?->getTimestamp())
        $p->set_date_on_sale_to($sale[1]??null);
    $saved=(bool)$p->get_changes();
    if ($saved) $p->save();
    update_option('woocommerce_calc_taxes',$spec['tax']?'yes':'no');
    update_option('woocommerce_shipping_hide_rates_when_free',$spec['hide']?'yes':'no');
    $settings=array_flip(['methods','minimum','postal','tax','class_extra']);
    $change=static fn($a)=>array_intersect_key((array)$a,$settings);
    if ($change($spec)!==$change($old)) {
        $only_min=$old && array_diff_key($change($old),['minimum'=>1])===array_diff_key($change($spec),['minimum'=>1]);
        if ($only_min) {
            foreach (get_option('parcel_methods') as $k) if (str_contains($k,'free_shipping')) {
                $s=get_option($k);
                $s['min_amount']=(string)$spec['minimum'];
                update_option($k,$s);
            }
        } else {
            foreach (WC_Shipping_Zones::get_zones() as $row) {
                $z=new WC_Shipping_Zone($row['zone_id']);
                $z->delete();
            }
            if ($spec['postal']!==null) parcel_zone(1,'99999',['methods'=>$spec['postal']]);
            update_option('parcel_methods',parcel_zone(10,'',$spec));
        }
    }
    WC_Cache_Helper::get_transient_version('shipping',true);
    update_option('parcel_input',$spec);
    return ['product_saved'=>$saved,'at'=>time()];
}

function parcel_hooks(array $spec,bool $cart_request) {
    // Synthetic packing module loaded only for carts violates the seller's scope statement.
    if ($spec['hook']==='fee' || ($cart_request && $spec['hook']==='cart_fee'))
        add_action('woocommerce_cart_calculate_fees',static function($cart){
        $cart->add_fee('Packing',5000,false);
    });
    if ($spec['hook']==='remote') add_filter('woocommerce_package_rates',static function($rates,$package){
        if (($package['destination']['postcode']??'')==='99999') {
            foreach ($rates as $rate) $rate->set_cost((int)$rate->get_cost()+5000);
        }
        return $rates;
    },100,2);
}

function parcel_read(WC_Product $p,array $input): array {
    $req=new WP_REST_Request('GET','/wc/store/v1/products');
    $params=['include'=>(string)$p->get_id(),'offerwatch_check'=>$input['check'],
        '_fields'=>'id,sku,type,permalink,prices,on_sale,is_purchasable,is_in_stock,is_on_backorder,extensions.offerwatch-delivery'];
    $_SERVER['QUERY_STRING']=http_build_query($params);
    parse_str($_SERVER['QUERY_STRING'],$_GET);
    $_REQUEST=$_GET;
    $req->set_query_params($_GET);
    $begin=time();
    $response=rest_do_request($req);
    $filtered=rest_filter_response_fields($response,rest_get_server(),$req);
    $values=json_decode(wp_json_encode($filtered->get_data()),true,64,JSON_THROW_ON_ERROR);
    parcel_assert($response->get_status()===200 && count($values)===1,'public lookup failed');
    $view=$values[0];
    parcel_assert($view['id']===$p->get_id() && $view['sku']==='OW-PARCEL','identity drift');
    $delivery=$view['extensions']['offerwatch-delivery']??null;
    unset($view['extensions']);
    return ['begin'=>$begin,'finish'=>time(),'view'=>$view,'delivery'=>$delivery,
        'module'=>defined('OFFERWATCH_DELIVERY')?hash_file('sha256',ABSPATH.'wp-content/mu-plugins/offerwatch-delivery.php'):null,
        'from'=>$p->get_date_on_sale_from()?->getTimestamp(),'to'=>$p->get_date_on_sale_to()?->getTimestamp(),
        'stored'=>(int)$p->get_price('edit')];
}

function parcel_summary(array $cart,int $id,string $postal): array {
    parcel_assert($cart['coupons']===[] && $cart['items_count']===1 && count($cart['items'])===1
        && $cart['items'][0]['id']===$id && $cart['items'][0]['sku']==='OW-PARCEL'
        && $cart['items'][0]['quantity']===1,'wrong basket');
    $address=$cart['needs_shipping']?$cart['shipping_address']:$cart['billing_address'];
    parcel_assert($address['country']==='KR' && $address['postcode']===$postal,'wrong destination');
    $t=$cart['totals'];
    parcel_assert($t['currency_code']==='KRW' && $t['currency_minor_unit']===0,'wrong unit');
    $out=['needs_shipping'=>$cart['needs_shipping'],'calculated'=>$cart['has_calculated_shipping'],'rates'=>[],'selected'=>null];
    foreach (['items','items_tax','shipping','shipping_tax','fees','fees_tax','discount','tax','price'] as $key){
        $value=$t['total_'.$key];
        parcel_assert($value===null || (is_string($value) && ctype_digit($value)),'invalid money');
        $out[$key]=$value===null?null:(int)$value;
    }
    parcel_assert(count($cart['shipping_rates'])<=1,'unexpected split');
    foreach ($cart['shipping_rates'][0]['shipping_rates']??[] as $r){
        $out['rates'][]=[$r['rate_id'],(int)$r['price']];
        if ($r['selected']) {
            parcel_assert($out['selected']===null,'multiple selected rates');
            $out['selected']=$r['rate_id'];
        }
    }
    return $out;
}

function parcel_cart(int $id,string $postal): array {
    parcel_assert(in_array($postal,['04524','99999'],true),'synthetic addresses only');
    $nonce=null;
    $request=static function($route,$body=null) use (&$nonce) {
        $req=new WP_REST_Request($body===null?'GET':'POST','/wc/store/v1/cart'.$route);
        if ($body!==null) {
            parcel_assert((bool)$nonce,'missing nonce');
            $req->set_header('Nonce',$nonce);
            $req->set_header('Content-Type','application/json');
            $req->set_body(wp_json_encode($body));
        }
        $res=rest_do_request($req);
        $nonce=$res->get_headers()['Nonce']??null;
        $row=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
        if (!in_array($res->get_status(),[200,201],true)) {
            if ($route==='/add-item') return ['rejected'=>$row['code'],'status'=>$res->get_status()];
            throw new RuntimeException('Guest route rejected '.$route);
        }
        parcel_assert(empty($row['errors']),'cart error');
        return $row;
    };
    $blank=$request('');
    parcel_assert($blank['items']===[] && $blank['coupons']===[],'cart not empty');
    $addr=['country'=>'KR','postcode'=>$postal,'state'=>''];
    $request('/update-customer',['shipping_address'=>$addr,'billing_address'=>$addr]);
    $cart=$request('/add-item',['quantity'=>1,'id'=>$id]);
    if (isset($cart['rejected'])) return $cart;
    $auto=parcel_summary($cart,$id,$postal);
    $trials=[];
    foreach ($auto['rates'] as [$rate,$cost]) {
        $selected=$request('/select-shipping-rate',['rate_id'=>$rate,'package_id'=>$cart['shipping_rates'][0]['package_id']]);
        $s=parcel_summary($selected,$id,$postal);
        parcel_assert($s['selected']===$rate && $s['shipping']===$cost,'selection rejected');
        unset($s['rates'],$s['calculated']);
        $trials[]=$s;
    }
    return compact('auto','trials');
}

function parcel_run(array $input): array {
    if ($input['op']==='setup') return parcel_install();
    $p=wc_get_product(wc_get_product_id_by_sku('OW-PARCEL'));
    parcel_assert($p && $p->is_type('simple') && !$p->is_virtual(),'missing item');
    if ($input['op']==='set') return parcel_set($p,$input['spec']);
    parcel_hooks(get_option('parcel_input'),$input['op']==='cart');
    if ($input['op']==='read') return parcel_read($p,$input);
    if ($input['op']==='cart') return parcel_cart($p->get_id(),$input['postal']);
    exit(1);
}
