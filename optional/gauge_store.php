<?php
// No web entry point. For disposable offline CLI stores with synthetic SKUs only.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || !isset($role,$input) || $role !== 'gauge'
    || !function_exists('sparse_ids') || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
    || wp_get_environment_type() !== 'local' || get_current_user_id() || $_COOKIE) exit(1);
offerwatch_patch_guard();
offerwatch_meter_store();
require_once dirname(__DIR__).'/tools/switch.php';

function gauge_check($ok): void {
    if (!$ok) throw new RuntimeException('Gauge fixture, unexpected data at '.debug_backtrace(DEBUG_BACKTRACE_IGNORE_ARGS,1)[0]['line']);
}
function gauge_won($v): int {
    gauge_check(is_numeric($v) && (int)$v >= 0 && (int)$v < 20000 && (float)(int)$v === (float)$v);
    return (int)$v;
}

// Isolate the tariff module here. Cart readers receive no target prices.
function gauge_rules(string $scene, bool $swap): void {
    add_filter('woocommerce_package_rates', static function($rates,$package) use($scene,$swap) {
        $item = array_values($package['contents'])[0];
        $p = $item['data'];
        $i = (int)substr($p->get_sku(),1);
        $remote = $package['destination']['postcode']==='63122';
        $delta = match($scene) {
            'plus' => 1, 'minus'=>-1,
            'zone' => $remote ? -30 : 0,
            'class' => $p->get_shipping_class_id() ? -38 : 0,
            'single' => $remote && $i===($swap?24:23) ? -35 : 0,
            'patch' => $i%5===2 ? ($remote ? -42 : 1) : 0,
            'across' => -60,
            'blend' => -25,
            'routeDrop' => WC()->session->get('gauge_api') && $i%4===3 ? -60 : 0,
            default=>0,
        };
        foreach ($rates as $rate) {
            gauge_check($rate->get_method_id()==='flat_rate' && gauge_won($rate->get_cost())===301);
            $rate->set_cost(301+$delta);
        }
        return $rates;
    },50,2);
    add_action('woocommerce_add_to_cart',static function(){
        WC()->session->set('gauge_added',true);
    },1,0);
    add_filter('rest_request_before_callbacks',static function($value,$handler,$request){
        if ($request->get_route()==='/wc/store/v1/cart/add-item') WC()->session->set('gauge_api',true);
        return $value;
    },10,3);
    add_action('woocommerce_cart_calculate_fees',static function($cart) use($scene) {
        if (!$cart->get_cart()) return;
        $p=array_values($cart->get_cart())[0]['data'];
        $i=(int)substr($p->get_sku(),1);
        $delta=match($scene) {
            'pack'=> $i%3===1 ? 1 : 0,
            'blend'=>5,
            'added'=> WC()->session->get('gauge_added') && $i%4===1 ? 1 : 0,
            'route'=> WC()->session->get('gauge_api') && $i%4===3 ? 1 : 0,
            default=>0,
        };
        if ($delta) $cart->add_fee('Synthetic packing',$delta,false);
    },50);
}

function gauge_api(string $code, int $id, string $sku, int $unit): array {
    $nonce=null;
    $call=static function($path,$args=null) use (&$nonce){
        $r=new WP_REST_Request($args===null?'GET':'POST','/wc/store/v1/cart'.$path);
        if ($args!==null) {
            gauge_check(is_string($nonce) && $nonce!=='');
            $r->set_header('Nonce',$nonce);
            $r->set_header('Content-Type','application/json');
            $r->set_body(wp_json_encode($args));
        }
        $res=rest_do_request($r);
        $nonce=$res->get_headers()['Nonce']??null;
        $cart=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
        gauge_check(in_array($res->get_status(),[200,201],true) && empty($cart['errors']) && $cart['coupons']===[]);
        return $cart;
    };
    gauge_check($call('')['items']===[]);
    $address=['country'=>'KR','state'=>'','postcode'=>$code];
    $call('/update-customer',['billing_address'=>$address,'shipping_address'=>$address]);
    $reply=$call('/add-item',['id'=>$id,'quantity'=>1]);
    $tot=$reply['totals'];
    $item=$reply['items'][0];
    $rates=$reply['shipping_rates'][0]['shipping_rates'];
    gauge_check($reply['items_count']===1 && count($reply['items'])===1 && $item['id']===$id
        && $item['sku']===$sku && $item['quantity']===1 && $item['prices']['price']===(string)$unit
        && $reply['shipping_address']['country']==='KR' && str_replace('-','',$reply['shipping_address']['postcode'])===$code
        && $reply['has_calculated_shipping'] && count($reply['shipping_rates'])===1
        && count($rates)===1 && $rates[0]['selected']===true && $rates[0]['price']===$tot['total_shipping']
        && $tot['currency_code']==='KRW' && $tot['currency_minor_unit']===0 && $tot['total_items']===(string)$unit
        && $tot['total_tax']==='0' && $tot['total_discount']==='0');
    return [gauge_won($tot['total_shipping']),gauge_won($tot['total_fees']),gauge_won($tot['total_price'])];
}

function gauge_calc(string $how, string $code, int $id, string $sku, int $unit): array {
    $wc=WC();
    $cart=$wc->cart;
    $p=wc_get_product($id);
    gauge_check($p->get_sku()===$sku && $p->get_price()===(string)$unit);
    foreach (['billing','shipping'] as $k) {
        $wc->customer->{'set_'.$k.'_country'}('KR');
        $wc->customer->{'set_'.$k.'_postcode'}($code);
        $wc->customer->{'set_'.$k.'_state'}('');
    }
    $wc->customer->set_calculated_shipping(true);
    if ($how==='add') {
        gauge_check($cart->add_to_cart($id,1));
    } else {
        $key=$cart->generate_cart_id($id);
        $line=['key'=>$key,'product_id'=>$id,'variation_id'=>0,'variation'=>[],'quantity'=>1,
            'data'=>$p,'data_hash'=>wc_get_cart_item_data_hash($p),'line_subtotal'=>$unit,
            'line_total'=>$unit,'line_subtotal_tax'=>0,'line_tax'=>0,'line_tax_data'=>['total'=>[],'subtotal'=>[]]];
        $cart->set_cart_contents([$key=>$line]);
        if ($how==='rates') {
            $cart->set_subtotal($unit);
            $cart->set_cart_contents_total($unit);
            $rates=$cart->calculate_shipping();
            gauge_check(count($rates)===1 && $cart->has_calculated_shipping());
            $fee=gauge_won($rates[0]->get_cost());
            return [$fee,0,$unit+$fee];
        }
        $cart->calculate_totals();
    }
    gauge_check($cart->get_cart_contents_count()===1 && $cart->has_calculated_shipping()
        && gauge_won($cart->get_cart_contents_total())===$unit && !$cart->get_applied_coupons()
        && !gauge_won($cart->get_total_tax()) && !gauge_won($cart->get_discount_total()));
    return [gauge_won($cart->get_shipping_total()),gauge_won($cart->get_fee_total()),gauge_won($cart->get_total('edit'))];
}

$ids=array_slice(sparse_ids(),0,48,true);
gauge_check(array_keys($input)===['scene','swap','how'] && is_bool($input['swap'])
    && in_array($input['how'],['rates','total','add','api'],true)
    && in_array($input['scene'],['same','plus','minus','zone','class','single','patch','across','blend','pack','added','route','routeDrop'],true));
$how=$input['how'];
$swap=$input['swap'];
$catalog=offerwatch_switch_read(array_values($ids));
gauge_check($catalog['zones']===['default'=>[301,301,20000],63122=>[301,301,20000]]);
foreach ($catalog['items'] as $i=>[$sku,$unit,$regular,$member]) {
    gauge_check($sku===sprintf('X%02d',$i) && $unit===(string)(9700+$i) && $regular==='11000'
        && $member===(($i%2)===(int)$swap));
}
// Only the fixture deliberately introduces synthetic callbacks after the static read.
gauge_rules($input['scene'],$swap);
$writes=[];
$reads=0;
add_filter('query',static function($sql) use (&$writes,&$reads){
    if (preg_match('/^\s*(UPDATE|INSERT|DELETE|TRUNCATE|CREATE|ALTER|DROP|REPLACE|RENAME)\b/i',$sql,$m)) {
        $kind=str_contains($sql,'woocommerce_sessions')?'session':(str_contains($sql,'ow_options')?'option':'other');
        $op=strtoupper($m[1]).'-'.$kind;
        $writes[$op]=($writes[$op]??0)+1;
    } else $reads++;
    return $sql;
});
$signals=static fn()=>[did_action('woocommerce_add_to_cart'),did_action('woocommerce_cart_updated'),
    did_filter('woocommerce_package_rates'),did_action('woocommerce_cart_calculate_fees')];
$before=$signals();
$started=hrtime(true);
$mem=in_array($how,['rates','total'],true);
$wc=WC();
if ($mem) {
    $wc->session=new WC_Session_Handler();
    $wc->customer=new WC_Customer(0);
    $wc->cart=new WC_Cart();
    gauge_check(!$wc->cart->get_cart());
} else {
    wc_load_cart();
    remove_action('shutdown',[$wc->customer,'save'],10);
}
$rows=$guests=$spans=[];
foreach ($swap?['63122','04524']:['04524','63122'] as $code) {
    foreach (($swap?array_reverse($ids,true):$ids) as $sku=>$id) {
        $prior=hrtime(true);
        if ($mem) {
            $wc->cart->empty_cart(false);
            $wc->session=new WC_Session_Handler();
            $wc->customer=new WC_Customer(0);
        } else {
            $wc->session->destroy_session();
            $wc->customer=new WC_Customer(0,true);
            $guest=$wc->session->get_customer_id();
            gauge_check($guest && !isset($guests[$guest]));
            $guests[$guest]=true;
        }
        gauge_check(!$wc->customer->get_id() && !$wc->customer->get_shipping_postcode() && !$wc->session->get('cart')
            && !$wc->session->get('shipping_for_package_0') && !$wc->session->get('gauge_added') && !$wc->session->get('gauge_api')
            && !$wc->cart->get_cart() && !$wc->cart->get_fees() && !$wc->shipping()->get_packages());
        $unit=9700+(int)substr($sku,1);
        $amount=$how==='api'?gauge_api($code,$id,$sku,$unit):gauge_calc($how,$code,$id,$sku,$unit);
        gauge_check($amount[2]===$unit+$amount[0]+$amount[1] && ($mem || $wc->session->get_customer_id()===$guest));
        $rows[$code][$sku]=$amount;
        $spans[]=hrtime(true)-$prior;
    }
    ksort($rows[$code]);
}
if ($mem) $wc->cart->empty_cart(false);
else $wc->session->destroy_session();
$elapsed=hrtime(true)-$started;
ksort($rows);
$counts=array_map(static fn($n,$m)=>$n-$m,$signals(),$before);
$n=count($guests);
gauge_check($n===($mem?0:96) && $counts[0]===($mem?0:96) && $counts[2]>=96 && !$wc->cart->get_cart());
ow_reply(compact('rows','counts','writes','reads','elapsed','spans','n'));
