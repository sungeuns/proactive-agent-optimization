<?php
// Throwaway CLI stores only. No public route, account, persistent guest or outbound requests.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || !isset($role,$input)
    || $role!=='booth_cart' || !function_exists('gauge_rules')
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || wp_get_environment_type()!=='local'
    || get_current_user_id() || $_COOKIE || ABSPATH !== getenv('OW_LAB').'/wordpress/') exit(1);
offerwatch_patch_guard();
offerwatch_meter_store();
gauge_check(array_keys($input)===['scene','swap','mode','limit'] && is_bool($input['swap'])
    && in_array($input['limit'],[4,48],true));
$mode=$input['mode'];
$scene=$input['scene'];
$swap=$input['swap'];
$extra=['address','exception','read','joint','cancel'];
gauge_check(in_array($mode,['full','address','read','single'],true));
gauge_check(in_array($scene,array_merge($extra,['same','plus','minus','zone','class','single','patch',
    'across','blend','pack','added','route','routeDrop']),true));
$ids=array_slice(sparse_ids(),0,$input['limit'],true);
$withRead=in_array($mode,['full','read'],true);
$withAddress=in_array($mode,['full','address'],true);
gauge_rules(in_array($scene,$extra,true)?'same':$scene,$swap);
$events=[];
add_filter('rest_request_before_callbacks',static function($value,$handler,$req) use (&$events) {
    $name=match ($req->get_route()) {
        '/wc/store/v1/cart'=>'read',
        '/wc/store/v1/cart/update-customer'=>'address',
        '/wc/store/v1/cart/add-item'=>'add',
        default=>null
    };
    if ($name!==null) {
        $events[]=$name;
        if ($name!=='add') WC()->session->set('booth_'.$name,true);
    }
    return $value;
},20,3);
// These callbacks intentionally depend on entry points, not just on the final address.
if(in_array($scene,$extra,true)) {
    add_filter('woocommerce_package_rates',static function($rates,$package) use($scene) {
        $s=WC()->session;
        $i=(int)substr(array_values($package['contents'])[0]['data']->get_sku(),1);
        $remote=$package['destination']['postcode']==='63122';
        $discount=match($scene) {
            'read'=> $s->get('booth_read') && $i%4===3 ? 60 : 0,
            'joint'=> $s->get('booth_read') && $s->get('booth_address') && $remote ? 45 : 0,
            'cancel'=> $s->get('booth_read') ? 1 : 0,
            default=>0
        };
        foreach($rates as $rate) $rate->set_cost(301-$discount);
        return $rates;
    },80,2);
    add_action('woocommerce_cart_calculate_fees',static function($cart) use($swap,$scene) {
        if (!$cart->get_cart() || !WC()->session->get('booth_address')) return;
        $sku=array_values($cart->get_cart())[0]['data']->get_sku();
        if (in_array($scene,['address','cancel'],true) ||
            ($scene==='exception' && $sku===($swap?'X24':'X23'))) $cart->add_fee('Synthetic bag',1,false);
    },80);
}
$writes=$reads=0;
add_filter('query',static function($sql) use (&$writes,&$reads) {
    if (preg_match('/^\s*(UPDATE|INSERT|DELETE|TRUNCATE|CREATE|ALTER|DROP|REPLACE|RENAME)\b/i',$sql)) $writes++;
    else $reads++;
    return $sql;
});
$t=hrtime(true);
wc_load_cart();
$wc=WC();
remove_action('shutdown',[$wc->customer,'save'],10);
$rows=$seen=$spans=[];
$bytes=$calls=0;
foreach($swap?['63122','04524']:['04524','63122'] as $code) {
    foreach($swap?array_reverse($ids,true):$ids as $sku=>$id) {
        $at=hrtime(true);
        $wc->session->destroy_session();
        $wc->customer=new WC_Customer(0,true);
        $guest=$wc->session->get_customer_id();
        gauge_check($guest && !isset($seen[$guest]) && !$wc->customer->get_id() && !$wc->customer->get_shipping_postcode()
            && !$wc->session->get('cart') && !$wc->session->get('shipping_for_package_0')
            && !$wc->session->get('gauge_added') && !$wc->session->get('gauge_api')
            && !$wc->session->get('booth_read') && !$wc->session->get('booth_address')
            && !$wc->cart->get_cart() && !$wc->cart->get_fees() && !$wc->shipping()->get_packages());
        $seen[$guest]=true;
        $events=[];
        $nonce=$withRead?null:wp_create_nonce('wc_store_api');
        $call=static function($path,$body=null) use (&$nonce,&$bytes,&$calls) {
            $req=new WP_REST_Request($body===null?'GET':'POST','/wc/store/v1/cart'.$path);
            if ($body!==null) {
                gauge_check(is_string($nonce) && $nonce!=='');
                $req->set_header('Nonce',$nonce);
                $req->set_header('Content-Type','application/json');
                $req->set_body(wp_json_encode($body));
            }
            $res=rest_do_request($req);
            $nonce=$res->get_headers()['Nonce']??null;
            $response=wp_json_encode($res->get_data(),JSON_THROW_ON_ERROR);
            $reply=json_decode($response,true,64,JSON_THROW_ON_ERROR);
            $bytes+=strlen($response);
            $calls++;
            gauge_check(in_array($res->get_status(),[200,201],true) && empty($reply['errors']) && $reply['coupons']===[]);
            return $reply;
        };
        if ($withRead) gauge_check($call('')['items']===[]);
        if ($withAddress) {
            $address=['country'=>'KR','state'=>'','postcode'=>$code];
            $r=$call('/update-customer',['billing_address'=>$address,'shipping_address'=>$address]);
            gauge_check($r['items']===[] && str_replace('-','',$r['shipping_address']['postcode'])===$code);
        } else {
            foreach (['shipping','billing'] as $prefix) {
                $wc->customer->{'set_'.$prefix.'_country'}('KR');
                $wc->customer->{'set_'.$prefix.'_state'}('');
                $wc->customer->{'set_'.$prefix.'_postcode'}($code);
            }
            $wc->customer->set_calculated_shipping(true);
        }
        $r=$call('/add-item',['id'=>$id,'quantity'=>1]);
        $unit=9700+(int)substr($sku,1);
        $tot=$r['totals'];
        $item=$r['items'][0];
        $rates=$r['shipping_rates'][0]['shipping_rates'];
        gauge_check($events===array_merge($withRead?['read']:[],$withAddress?['address']:[],['add'])
            && $wc->session->get_customer_id()===$guest && $r['items_count']===1 && count($r['items'])===1
            && $item['id']===$id && $item['sku']===$sku && $item['quantity']===1 && $item['prices']['price']===(string)$unit
            && $r['shipping_address']['country']==='KR' && str_replace('-','',$r['shipping_address']['postcode'])===$code
            && $r['has_calculated_shipping'] && count($r['shipping_rates'])===1 && count($rates)===1
            && $rates[0]['selected']===true && $rates[0]['price']===$tot['total_shipping']
            && $tot['currency_code']==='KRW' && $tot['currency_minor_unit']===0 && $tot['total_items']===(string)$unit
            && $tot['total_tax']==='0' && $tot['total_discount']==='0');
        $ship=gauge_won($tot['total_shipping']);
        $fee=gauge_won($tot['total_fees']);
        $amount=gauge_won($tot['total_price']);
        gauge_check($amount===$unit+$ship+$fee);
        $rows[$code][$sku]=[$ship,$fee,$amount];
        $spans[]=hrtime(true)-$at;
    }
    ksort($rows[$code]);
}
ksort($rows);
$wc->session->destroy_session();
$n=count($seen);
gauge_check(did_action('woocommerce_add_to_cart')===$n && $n===2*count($ids) && !$wc->cart->get_cart());
$elapsed=hrtime(true)-$t;
$signals=[did_action('woocommerce_add_to_cart'),did_action('woocommerce_cart_updated'),did_filter('woocommerce_package_rates'),did_action('woocommerce_cart_calculate_fees')];
ow_reply(compact('rows','reads','writes','bytes','calls','spans','signals','n','elapsed'));
