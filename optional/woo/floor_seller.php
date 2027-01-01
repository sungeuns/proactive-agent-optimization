<?php
/** Synthetic SKU, fixed zones and synthetic buyers. No external route. */
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();

function fs_assert($condition) {
    if (!$condition) throw new RuntimeException('Unexpected local fixture');
}

function fs_flat($id,$cost) {
    update_option('woocommerce_flat_rate_'.$id.'_settings',[
        'title'=>'Delivery','cost'=>(string)$cost,'tax_status'=>'none','type'=>'order',
    ]);
}

function fs_prepare($case) {
    $initial=$case==='single';
    $pid=wc_get_product_id_by_sku('LAMP');
    if ($initial) {
        update_option('woocommerce_shipping_hide_rates_when_free','no');
        foreach (['one','ended'] as $old) {
            $c=new WC_Coupon($old);
            $c->set_status('draft');
            $c->save();
        }
        $c=new WC_Coupon('save10');
        $c->set_amount(15000);
        $c->set_product_ids([$pid]);
        update_option('fs_main',$c->save());
        $private=new WC_Coupon('private');
        $private->set_amount(33000);
        update_option('fs_extra',$private->save());
    }
    $c=new WC_Coupon((int)get_option('fs_main'));
    $c->set_free_shipping(in_array($case,['either','both','split'],true));
    $c->save();
    $extra=new WC_Coupon((int)get_option('fs_extra'));
    $extra->set_status($case==='additional'?'publish':'draft');
    $extra->save();
    foreach (['KR','JP'] as $country) {
        $zone=WC_Shipping_Zones::get_zone_matching_package([
            'destination'=>['country'=>$country,'state'=>'','postcode'=>''],
        ]);
        fs_assert($zone->get_id());
        if ($initial) {
            $zone->set_zone_order($country==='KR'?10:20);
            $zone->save();
        }
        $flatCount=0;
        foreach ($zone->get_shipping_methods(true) as $method) {
            $key=$method->get_instance_option_key();
            if ($method->id==='flat_rate') {
                if (!$flatCount++) fs_flat($method->instance_id,$country==='JP'?9000:($case==='threshold'?25000:15000));
                continue;
            }
            fs_assert($method->id==='free_shipping');
            $s=get_option($key);
            $s['min_amount']=$case==='threshold'?'100000':'130000';
            $s['requires']=match($case) {
                'either','both'=>$case,
                'split'=>$country==='KR'?'either':'both',
                default=>'min_amount',
            };
            update_option($key,$s);
        }
        if ($case==='multiple') fs_flat($zone->add_shipping_method('flat_rate'),$country==='KR'?3000:5000);
    }
    if ($case==='local') {
        $zone=new WC_Shipping_Zone();
        $zone->set_zone_name('Synthetic subzone');
        $zone->set_zone_order(1);
        $zone->add_location('KR','country');
        $zone->add_location('99999','postcode');
        $zone->save();
        fs_flat($zone->add_shipping_method('flat_rate'),500);
    }
    update_option('fs_assured',$case!=='unsigned');
    update_option('fs_case',$case);
    WC_Cache_Helper::get_transient_version('shipping',true);
    return ['ok'=>true];
}

function fs_buyer() {
    return WC()->customer && WC()->customer->get_billing_email()==='guest@example.invalid';
}

// Fixed synthetic shop extensions to test the failure modes of the exporter.
function fs_extensions($case) {
    if ($case==='automatic') add_action('woocommerce_before_calculate_totals',static function($cart) {
        if (fs_buyer()) foreach ($cart->get_cart() as $item) $item['data']->set_price('85000');
    });
    if ($case==='personal_shipping') add_filter('woocommerce_package_rates',static function($rates) {
        if (fs_buyer()) foreach ($rates as $rate) $rate->set_cost(0);
        return $rates;
    });
}

function fs_check_country($country) {
    $found=[];
    foreach (WC_Shipping_Zones::get_zones() as $entry) {
        $z=new WC_Shipping_Zone($entry['zone_id']);
        $loc=array_values($z->get_zone_locations());
        $countries=[];
        foreach ($loc as $part) if ($part->type==='country') $countries[]=$part->code;
        if (!$countries) return null;
        if (!in_array($country,$countries,true)) continue;
        if (count($loc)!==1) return null;
        $found[]=$z;
    }
    if (count($found)!==1) return null;
    $fees=[];
    $free=null;
    foreach ($found[0]->get_shipping_methods(true) as $m) {
        $s=get_option($m->get_instance_option_key());
        if ($m->id==='flat_rate' && get_class($m)==='WC_Shipping_Flat_Rate') {
            if (($s['tax_status']??'')!=='none' || ($s['type']??'')!=='order' ||
                !ctype_digit((string)$s['cost']) || array_diff(array_keys($s),['title','type','tax_status','cost'])) return null;
            $fees[]=(int)$s['cost'];
        } elseif ($m->id==='free_shipping' && get_class($m)==='WC_Shipping_Free_Shipping' && !$free) {
            if (!in_array($s['requires'],['either','both','min_amount'],true) ||
                !ctype_digit((string)$s['min_amount']) || $s['ignore_discounts']!=='no') return null;
            $free=['mode'=>$s['requires'],'minimum'=>(int)$s['min_amount']];
        } else return null;
    }
    if (!$free || !$fees) return null;
    sort($fees);
    return ['flat'=>$fees]+$free;
}

// WooCommerce itself registers some pricing filters. In this pinned lab, check
// callback provenance on relevant hooks, along with the seller's explicit scope.
function fs_extra_rules() {
    global $wp_filter;
    foreach (['woocommerce_before_calculate_totals','woocommerce_package_rates',
        'woocommerce_cart_calculate_fees','woocommerce_coupon_get_amount',
        'woocommerce_shipping_free_shipping_is_available','woocommerce_product_get_price',
        'woocommerce_coupon_get_discount_amount','woocommerce_evaluate_shipping_cost_args'] as $hook) {
        if (!isset($wp_filter[$hook])) continue;
        foreach ($wp_filter[$hook]->callbacks as $entries) foreach ($entries as $entry) {
            $fn=$entry['function'];
            if (!is_callable($fn)) return true;
            $path=(new ReflectionFunction(Closure::fromCallable($fn)))->getFileName();
            if (!$path || (!str_starts_with($path,rtrim(WC_ABSPATH,'/').'/') &&
                !str_starts_with($path,ABSPATH.WPINC.'/'))) return true;
        }
    }
    return false;
}

// Seller side. Read configuration without opening a cart or knowing the buyer.
function fs_policy() {
    global $wpdb;
    $start=$wpdb->num_queries;
    $why=null;
    $item=wc_get_product(wc_get_product_id_by_sku('LAMP'));
    $main=(int)get_option('fs_main');
    $ids=get_posts(['post_type'=>'shop_coupon','post_status'=>'publish','fields'=>'ids',
        'numberposts'=>-1,'suppress_filters'=>true]);
    $coupon=new WC_Coupon($main);
    if (!get_option('fs_assured')) $why='unconfirmed';
    elseif (get_option('active_plugins')!==['woocommerce/woocommerce.php'] || wp_get_mu_plugins() ||
        fs_extra_rules()) $why='extension';
    elseif ($ids!==[$main]) $why='campaigns';
    elseif (!$item || !$item->is_type('simple') || !$item->is_in_stock() || !$item->is_purchasable() ||
        $item->get_shipping_class_id() || $item->get_tax_status()!=='none' || !$item->needs_shipping() ||
        (string)$item->get_price()!=='110000' || get_woocommerce_currency()!=='KRW' || wc_get_price_decimals()!==0 ||
        $coupon->get_code()!=='save10' || $coupon->get_discount_type()!=='fixed_cart' ||
        $coupon->get_product_ids()!==[$item->get_id()] || $coupon->get_amount()!=15000 ||
        $coupon->get_excluded_product_ids() || $coupon->get_exclude_sale_items() ||
        $coupon->get_excluded_product_categories() || $coupon->get_product_categories() ||
        $coupon->get_email_restrictions() || $coupon->get_usage_limit() || $coupon->get_usage_limit_per_user() ||
        $coupon->get_date_expires() || $coupon->get_minimum_amount() || $coupon->get_maximum_amount()) $why='unsupported';
    $facts=[];
    foreach (['KR','JP'] as $country) {
        $rules=$why?null:fs_check_country($country);
        $facts[$country]=$rules?[
            'price'=>(int)$item->get_price(),'discount'=>(int)$coupon->get_amount(),
            'grants'=>$coupon->get_free_shipping()]+$rules:['incomplete'=>$why??'zone'];
    }
    return ['facts'=>$facts,'queries'=>$wpdb->num_queries-$start];
}

function fs_cart($country,$local,$buyer,$action) {
    fs_assert(in_array($country,['KR','JP'],true) && (!$local || $country==='KR'));
    $addr=$country==='KR'?['country'=>'KR','state'=>'','postcode'=>$local?'99999':'04524']:
        ['country'=>'JP','state'=>'JP13','postcode'=>'1000001'];
    $nonce=null;
    $call=static function($path,$body=null) use (&$nonce) {
        $req=new WP_REST_Request($body===null?'GET':'POST','/wc/store/v1/cart'.$path);
        if ($body!==null) {
            fs_assert((bool)$nonce);
            $req->set_header('Nonce',$nonce);
            $req->set_header('Content-Type','application/json');
            $req->set_body(wp_json_encode($body));
        }
        $res=rest_do_request($req);
        $nonce=$res->get_headers()['Nonce']??null;
        $doc=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
        fs_assert(in_array($res->get_status(),[200,201],true) && empty($doc['errors']));
        return $doc;
    };
    $empty=$call('');
    fs_assert(!$empty['items'] && !$empty['coupons']);
    $bill=$addr;
    if ($buyer) $bill['email']='guest@example.invalid';
    $call('/update-customer',['billing_address'=>$bill,'shipping_address'=>$addr]);
    $cart=$call('/add-item',['id'=>wc_get_product_id_by_sku('LAMP'),'quantity'=>1]);
    $codes=match ($action) {
        'none'=>[],'public'=>['save10'],'extra'=>['private'],'pair'=>['save10','private'],
    };
    foreach ($codes as $code) $cart=$call('/apply-coupon',['code'=>$code]);
    $read=static function($c) use ($codes,$addr) {
        fs_assert($c['items_count']===1 && count($c['items'])===1 && $c['items'][0]['sku']==='LAMP'
            && $c['items'][0]['quantity']===1 && array_column($c['coupons'],'code')===$codes
            && $c['needs_shipping'] && $c['has_calculated_shipping'] && count($c['shipping_rates'])===1);
        foreach ($addr as $k=>$v) fs_assert(str_replace('-','',$c['shipping_address'][$k])===$v);
        $rates=$c['shipping_rates'][0]['shipping_rates'];
        $picked=array_values(array_filter($rates,static fn($r)=>$r['selected']===true));
        $t=$c['totals'];
        fs_assert($t['currency_code']==='KRW' && $t['currency_minor_unit']===0 && $t['total_tax']==='0'
            && count($picked)===1 && $picked[0]['price']===$t['total_shipping']);
        return [(int)$t['total_price'],(int)$t['total_shipping'],$picked[0]['rate_id']];
    };
    [$initial,$cost]=$read($cart);
    $rates=$cart['shipping_rates'][0];
    $selected=[];
    foreach ($rates['shipping_rates'] as $option) {
        $actual=$call('/select-shipping-rate',['package_id'=>$rates['package_id'],'rate_id'=>$option['rate_id']]);
        [$total,$shipping,$chosen]=$read($actual);
        fs_assert($chosen===$option['rate_id'] && $shipping===(int)$option['price']);
        $selected[]=[$shipping,$total];
    }
    sort($selected);
    return ['auto'=>[$cost,$initial],'selected'=>$selected];
}

function fs_run($in) {
    fs_assert(WP_HTTP_BLOCK_EXTERNAL && get_current_user_id()===0);
    if ($in['op']==='prepare') return fs_prepare($in['case']);
    fs_extensions(get_option('fs_case'));
    if ($in['op']==='policy') return fs_policy();
    fs_assert($in['op']==='cart');
    return fs_cart($in['country'],$in['local'],$in['buyer'],$in['action']);
}
