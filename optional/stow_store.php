<?php
// CLI-only laboratory. No existing site or customer's cart may be used.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || !isset($role,$input)
    || $role!=='stow_cart' || !function_exists('gauge_rules')
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || wp_get_environment_type()!=='local'
    || get_current_user_id() || $_COOKIE || ABSPATH !== getenv('OW_LAB').'/wordpress/') exit(1);
offerwatch_patch_guard();
offerwatch_meter_store();
gauge_check(array_keys($input)===['scene','swap','mode','keys'] && is_bool($input['swap'])
    && is_array($input['keys']) && array_is_list($input['keys']) && count($input['keys'])<=48
    && in_array($input['scene'],['same','plus','minus','zone','class','single','patch','across','blend','pack','added','route','routeDrop'],true));
$mode=$input['mode'];
gauge_check(in_array($mode,['plain','fresh','ready','joined','pair','classpair'],true));
$ids=array_slice(sparse_ids(),0,48,true);
$keys=$input['keys'];
gauge_check(count(array_unique($keys))===count($keys) && !array_diff($keys,array_keys($ids)));
gauge_rules($input['scene'],$input['swap']);
wc_load_cart();
$wc=WC();
remove_action('shutdown',[$wc->customer,'save'],10);
$rows=$seen=[];
$prefix='/wc/store/v1/';
foreach(array_chunk($keys,match($mode){'joined'=>4,'pair','classpair'=>2,default=>1}) as $group) {
    $wc->session->destroy_session();
    $wc->customer=new WC_Customer(0,true);
    $guest=$wc->session->get_customer_id();
    gauge_check($guest && !isset($seen[$guest]) && !$wc->customer->get_id() && !$wc->customer->get_shipping_postcode()
        && !$wc->session->get('cart') && !$wc->session->get('shipping_for_package_0')
        && !$wc->session->get('gauge_added') && !$wc->session->get('gauge_api')
        && !$wc->cart->get_cart() && !$wc->cart->get_fees() && !$wc->shipping()->get_packages());
    $seen[$guest]=true;
    $t=hrtime(true);
    $nonce=$mode==='ready'?wp_create_nonce('wc_store_api'):null;
    $calls=[];
    $request=static function($path,$body=null) use (&$nonce,&$calls,$prefix) {
        $r=new WP_REST_Request($body===null?'GET':'POST',$prefix.$path);
        if ($body!==null) {
            gauge_check(is_string($nonce) && $nonce!=='');
            $r->set_header('Nonce',$nonce);
            $r->set_header('Content-Type','application/json');
            $r->set_body(wp_json_encode($body));
        }
        $res=rest_do_request($r);
        $nonce=$res->get_headers()['Nonce']??null;
        $encoded=wp_json_encode($res->get_data());
        $cart=json_decode($encoded,true,64,JSON_THROW_ON_ERROR);
        $calls[]=[$path,$res->get_status(),strlen($encoded)];
        gauge_check(in_array($res->get_status(),[200,201,207],true) && empty($cart['errors']));
        return $cart;
    };
    if ($mode!=='ready') gauge_check($request('cart')['items']===[]);
    $address=['country'=>'KR','state'=>'','postcode'=>'63122'];
    $parts=[['cart/update-customer',['billing_address'=>$address,'shipping_address'=>$address]]];
    foreach ($group as $key) $parts[]=['cart/add-item',['id'=>$ids[$key],'quantity'=>1]];
    $answers=[];
    if($mode==='plain') {
        foreach ($parts as [$path,$body]) $answers[]=$request($path,$body);
    } else {
        $sub=[];
        foreach ($parts as [$path,$body]) $sub[]=['path'=>$prefix.$path,'method'=>'POST','cache'=>'no-store','body'=>$body,'headers'=>['Nonce'=>$nonce]];
        $batch=$request('batch',['requests'=>$sub]);
        gauge_check(count($batch['responses'])===count($sub));
        foreach($batch['responses'] as $result) {
            if (!in_array($result['status'],[200,201],true)) throw new RuntimeException('Store batch item '.count($answers).' status '.$result['status'].' '.($result['body']['code']??'').': '.($result['body']['message']??''));
            $answers[]=$result['body'];
        }
    }
    foreach ($answers as $i=>$reply) {
        gauge_check(empty($reply['errors']) && $reply['coupons']===[] && count($reply['items'])===$i
            && $reply['shipping_address']['country']==='KR' && str_replace('-','',$reply['shipping_address']['postcode'])==='63122');
    }
    $reply=end($answers);
    $tot=$reply['totals'];
    $rates=$reply['shipping_rates'][0]['shipping_rates'];
    $units=[];
    foreach ($reply['items'] as $item) {
        $key=$item['sku'];
        gauge_check(in_array($key,$group,true) && !isset($units[$key]) && $item['id']===$ids[$key] && $item['quantity']===1);
        $units[$key]=gauge_won($item['prices']['price']);
    }
    gauge_check(count($units)===count($group) && $wc->session->get_customer_id()===$guest && $reply['items_count']===count($group)
        && $reply['has_calculated_shipping'] && count($reply['shipping_rates'])===1 && count($rates)===1
        && $rates[0]['selected']===true && $rates[0]['price']===$tot['total_shipping'] && $tot['currency_code']==='KRW'
        && $tot['currency_minor_unit']===0 && $tot['total_items']===(string)array_sum($units) && $tot['total_tax']==='0' && $tot['total_discount']==='0');
    $rows[]=['units'=>$units,'ship'=>gauge_won($tot['total_shipping']),'fees'=>gauge_won($tot['total_fees']),
             'total'=>(int)$tot['total_price'],'rate'=>$rates[0]['method_id'],'calls'=>$calls,'changes'=>count($answers),'ns'=>hrtime(true)-$t];
}
$wc->session->destroy_session();
gauge_check(count($keys)===did_action('woocommerce_add_to_cart') && !$wc->cart->get_cart());
ow_reply($rows);
