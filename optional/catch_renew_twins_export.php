<?php
// This file is loaded only by the CLI bootstrap in a disposable store.
use Automattic\WooCommerce\GoogleListingsAndAds\Proxies\WC as GlaWC;
use Automattic\WooCommerce\GoogleListingsAndAds\Google\GoogleHelper;
use Automattic\WooCommerce\GoogleListingsAndAds\Shipping\{ShippingZone, ZoneLocationsParser, ZoneMethodsParser, LocationRatesProcessor, CountryRatesCollection};
use Automattic\WooCommerce\GoogleListingsAndAds\Shipping\GoogleAdapter\WCShippingSettingsAdapter;
use Automattic\WooCommerce\GoogleListingsAndAds\Product\WCProductInputAdapter;

if (PHP_SAPI!=='cli' || !defined('ABSPATH') || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL ||
    !defined('DISABLE_WP_CRON') || !DISABLE_WP_CRON || WP_HOME!=='http://offerwatch.invalid' ||
    !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_-]+$~D', getcwd()) || getenv('OW_LAB')!==getcwd() ||
    DB_HOST!=='localhost:'.getcwd().'/store.sock' || ABSPATH!==getcwd().'/wordpress/' ||
    is_file(ABSPATH.'wp-config.php') || get_current_user_id() || WC_VERSION!=='11.4.1' ||
    $wp_version!=='7.2' || get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);

function tw_need($ok) {
    if (!$ok) throw new RuntimeException('Unexpected store state, line '.debug_backtrace(DEBUG_BACKTRACE_IGNORE_ARGS,1)[0]['line']);
}

function tw_setup($in) {
    tw_need(!get_option('ow_tw_products') && !WC_Shipping_Zones::get_zones());
    foreach (['default_country'=>'KR','currency'=>'KRW','price_num_decimals'=>'0','calc_taxes'=>'no',
        'enable_shipping_calc'=>'yes','allowed_countries'=>'all','ship_to_countries'=>'all',
        'default_customer_address'=>'base','coming_soon'=>'no','enable_coupons'=>'yes',
        'shipping_hide_rates_when_free'=>$in['hide']?'yes':'no'] as $k=>$v) update_option('woocommerce_'.$k,$v);
    foreach ($in['zones'] as $index=>[$postcode,$methods]) {
        $zone=new WC_Shipping_Zone();
        $zone->set_zone_name('Test '.$index);
        $zone->set_zone_order($index+1);
        $zone->add_location($in['country'],'country');
        if ($postcode!==null) $zone->add_location($postcode,'postcode');
        $zone->save();
        foreach ($methods as [$method,$amount,$mode]) {
            tw_need(in_array($method,['flat_rate','free_shipping'],true));
            $id=$zone->add_shipping_method($method);
            tw_need($id);
            $settings=$method==='flat_rate' ?
                ['cost'=>(string)$amount,'tax_status'=>'none','type'=>'order'] :
                ['requires'=>$mode,'min_amount'=>(string)$amount,'ignore_discounts'=>'no'];
            update_option("woocommerce_{$method}_{$id}_settings",$settings);
        }
    }
    WC_Cache_Helper::get_transient_version('shipping',true);
    $products=[];
    foreach ($in['amounts'] as $amount) {
        $item=new WC_Product_Simple();
        $item->set_name('Test '.$amount);
        $item->set_sku('TW-'.$amount);
        $item->set_status('publish');
        $item->set_tax_status('none');
        $item->set_regular_price('120000');
        $item->set_sale_price((string)$amount);
        $item->set_price((string)$amount);
        $products[$amount]=$item->save();
        tw_need($products[$amount]);
    }
    tw_need(add_option('ow_tw_products',$products));
    return [count($products)];
}

function tw_map($country) {
    require_once __DIR__.'/google-listings-and-ads/vendor/autoload.php';
    $wc=new GlaWC();
    $g=new GoogleHelper($wc);
    $parser=new ZoneMethodsParser($wc);
    $locations=new ZoneLocationsParser($g);
    $map=new ShippingZone($wc,$locations,$parser,new LocationRatesProcessor());
    $zones=[];
    foreach ($wc->get_shipping_zones() as $zone) {
        $z=$wc->get_shipping_zone($zone['zone_id']);
        $stored=[];
        foreach ($z->get_shipping_methods(true) as $m) {
            $stored[]=$m->id==='flat_rate' ? [$m->id,$m->get_option('cost'),null] :
                [$m->id,$m->get_option('min_amount'),$m->get_option('requires')];
        }
        $parsed=array_map(fn($r)=>[$r->get_rate(),$r->get_min_order_amount()],$parser->parse($z));
        $postal=[];
        foreach ($z->get_zone_locations() as $loc) if ($loc->type==='postcode') $postal[]=$loc->code;
        $zones[]=['postal'=>$postal,'stored'=>$stored,'parsed'=>$parsed];
    }
    $rows=$map->get_shipping_rates_for_country($country);
    $groups=[new CountryRatesCollection($country,$rows)];
    $adapter=new WCShippingSettingsAdapter(['currency'=>'KRW','delivery_times'=>[$country=>['time'=>1,'max_time'=>2]],'rates_collections'=>$groups]);
    $services=$adapter->get_services();
    $regions=$adapter->get_regions();
    foreach ($services as &$service) {
        tw_need($service['active'] && $service['deliveryCountries']===[$country] && $service['currencyCode']==='KRW');
        // Names and numeric region IDs are random. Resolve references to their actual area.
        unset($service['serviceName']);
        foreach ($service['rateGroups'] as &$group) {
            if (isset($group['mainTable'])) {
                $table=&$group['mainTable'];
                foreach ($table['rowHeaders']['postalCodeGroupNames'] as &$id) {
                    $area=$regions[$id]['postalCodeArea'];
                    tw_need($area['regionCode']===$country && count($area['postalCodes'])===1);
                    $id=$area['postalCodes'][0]['begin'];
                }
                unset($id);
            }
        }
        unset($group);
    }
    unset($service);
    global $post,$product;
    $product=wc_get_product(get_option('ow_tw_products')[100000]);
    $post=get_post($product->get_id());
    $builder=new WC_Structured_Data();
    $builder->generate_product_data($product);
    $data=$builder->get_structured_data(['product']);
    $offer=$data['offers'][0];
    tw_need($offer['priceCurrency']==='KRW' && (int)$offer['price']===100000);
    $attrs=(new WCProductInputAdapter($product,$country))->get_product_input()->to_array()['productAttributes'];
    $productShipping=array_intersect_key($attrs,array_fill_keys(['shipping','freeShippingThreshold','shippingLabel'],1));
    return ['zones'=>$zones,'services'=>$services,'regions'=>count($regions),'hide'=>get_option('woocommerce_shipping_hide_rates_when_free'),
        'publicDetails'=>$offer['shippingDetails']??null,'productShipping'=>$productShipping];
}

function tw_cart($in) {
    $nonce=null;
    $request=static function($route,$params=null) use (&$nonce) {
        $req=new WP_REST_Request($params===null?'GET':'POST','/wc/store/v1/cart'.$route);
        if ($params!==null) {
            tw_need($nonce);
            $req->set_header('Nonce',$nonce);
            $req->set_header('Content-Type','application/json');
            $req->set_body(wp_json_encode($params));
        }
        $res=rest_do_request($req);
        tw_need($res->get_status()===($route==='/add-item'?201:200));
        $nonce=$res->get_headers()['Nonce']??null;
        $doc=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
        tw_need(!get_current_user_id() && WC()->customer->get_id()===0 && !$doc['coupons'] && $doc['totals']['currency_code']==='KRW' &&
            (int)$doc['totals']['currency_minor_unit']===0 && !$doc['totals']['total_tax'] && !$doc['totals']['total_fees']);
        return $doc;
    };
    try {
        $empty=$request('');
        tw_need(!$empty['items']);
        $address=['country'=>$in['country'],'state'=>$in['state'],'postcode'=>$in['zip']];
        $request('/update-customer',['shipping_address'=>$address,'billing_address'=>$address]);
        $id=get_option('ow_tw_products')[$in['price']];
        $cart=$request('/add-item',['id'=>$id,'quantity'=>1]);
        tw_need(count($cart['items'])===1 && $cart['items'][0]['id']===$id && $cart['items'][0]['quantity']===1);
        tw_need((int)$cart['totals']['total_items']===$in['price']);
        $matched=$cart['shipping_address']['postcode']===$in['zip'] && $cart['shipping_address']['country']===$in['country'];
        tw_need(($matched && $cart['needs_shipping']) || !$cart['shipping_rates']);
        $rates=[];
        $free=null;
        foreach ($cart['shipping_rates'][0]['shipping_rates']??[] as $r) {
            $rates[]=[$r['method_id'],(int)$r['price'],$r['selected']];
            if ($r['method_id']==='free_shipping' && !$r['selected']) $free=$r['rate_id'];
        }
        $selected=$rates?(int)$cart['totals']['total_shipping']:null;
        $after=null;
        if ($free) {
            $changed=$request('/select-shipping-rate',['package_id'=>0,'rate_id'=>$free]);
            $active=array_filter($changed['shipping_rates'][0]['shipping_rates'],fn($r)=>$r['selected']);
            tw_need(count($active)===1 && current($active)['rate_id']===$free && (int)$changed['totals']['total_shipping']===0);
            $after=(int)$changed['totals']['total_price'];
        }
        return ['price'=>$in['price'],'zip'=>$in['zip'],'status'=>201,'rates'=>$rates,'selected'=>$selected,
            'needsShipping'=>$cart['needs_shipping'],'matched'=>$matched,
            'total'=>(int)$cart['totals']['total_price'],'afterSelection'=>$after,'errors'=>count($cart['errors'])];
    } finally {
        if(WC()->session) WC()->session->destroy_session();
    }
}
ow_reply(match($input['op']){
    'setup'=>tw_setup($input),
    'map'=>tw_map($input['country']),
    'cart'=>tw_cart($input),
    'end'=>[count(wc_get_orders(['limit'=>-1,'return'=>'ids','status'=>array_merge(array_keys(wc_get_order_statuses()),['wc-checkout-draft'])]))]
});
