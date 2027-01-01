<?php
// In-process Woo requests, only against the one-use synthetic store.
if (PHP_SAPI!=='cli' || !defined('ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || get_current_user_id() || wp_get_environment_type()!=='local' ||
    get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/woo/store_return.php';
offerwatch_patch_guard();
$p=wc_get_product(11);
if (!$p || !$p->is_type('simple') || $p->get_sku()!=='LEAD-B' ||
    $p->get_regular_price()!=='111000' || !$p->is_purchasable()) exit(1);
function ledger_ms(): int { return (int)floor(microtime(true)*1000); }

if ($role==='next_woo' && $input['op']==='ledger_put') {
    $fields=$input['fields'];
    $t=$fields['from'];
    if (!function_exists('OfferWatch\\Window\\window') || !is_int($t) ||
        abs($t-time())>15 || $fields['to']!==$t+300 ||
        !in_array($fields['sale'],[93000,97500,99000,100000,104000],true)) exit(1);
    $manager=get_user_by('login','lead-manager');
    if (!$manager || !user_can($manager,'manage_woocommerce')) exit(1);
    wp_set_current_user($manager->ID);
    $events=[];
    add_action('woocommerce_update_product',static function($id) use (&$events) {
        if ($id===11) $events[]=ledger_ms();
    });
    $began=ledger_ms();
    $r=sr_write($p,['sale_price'=>(string)$fields['sale'],
        'date_on_sale_from_gmt'=>gmdate('Y-m-d\TH:i:s',$t),
        'date_on_sale_to_gmt'=>gmdate('Y-m-d\TH:i:s',$t+300)]);
    $saved=ledger_ms();
    if ($r['status']!==200 || !$r['can_edit']) exit(1);
    ow_reply(compact('began','saved','events'));
}
if ($role!=='ledger_woo' || $input['op']!=='quote' || !$p->is_on_sale()) exit(1);
$choice=$input['choice'];
if (!in_array($choice,['standard','express','waiver','packing','one','voucher'],true)) exit(1);
// Only the courier and packing adjustments are synthetic rules. The Store API calculates all totals.
if ($choice==='express' || $choice==='waiver') {
    add_filter('woocommerce_package_rates',static function($rates) use ($choice) {
        foreach ($rates as $rate) {
            if ($rate->get_method_id()==='flat_rate') {
                $rate->set_cost($choice==='express' ? 4000 : 0);
            }
        }
        return $rates;
    },100);
}
if ($choice==='packing') {
    add_action('woocommerce_cart_calculate_fees',static function($cart){
        $cart->add_fee('Synthetic packing',2200,false);
    });
}
$began=ledger_ms();
$nonce=null;
$calls=[];
$request=static function(string $path,?array $body=null) use (&$nonce,&$calls) {
    $r=new WP_REST_Request($body===null?'GET':'POST','/wc/store/v1/cart'.$path);
    if ($body!==null) {
        if (!$nonce) exit(1);
        $r->set_header('Nonce',$nonce);
        $r->set_header('Content-Type','application/json');
        $r->set_body(wp_json_encode($body));
    }
    $res=rest_do_request($r);
    $calls[]=$res->get_status();
    $nonce=$res->get_headers()['Nonce']??null;
    $data=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
    if (!in_array($res->get_status(),[200,201],true) || !empty($data['errors'])) exit(1);
    return $data;
};
$empty=$request('');
if (!empty($empty['items']) || !empty($empty['coupons'])) exit(1);
$address=['country'=>'KR','postcode'=>'04524','state'=>'','city'=>''];
$request('/update-customer',['billing_address'=>$address,'shipping_address'=>$address]);
$cart=$request('/add-item',['id'=>11,'quantity'=>1]);
if (!empty($cart['coupons'])) exit(1);
$coupon=match($choice) {'one'=>'one','voucher'=>'save10',default=>null};
if ($coupon) $cart=$request('/apply-coupon',['code'=>$coupon]);
$done=ledger_ms();
if (count($cart['items'])!==1 || get_current_user_id() ||
    count($cart['coupons'])!==(int)($coupon!==null)) exit(1);
$line=$cart['items'][0];
$totals=$cart['totals'];
if ($line['id']!==11 || $line['sku']!=='LEAD-B' || $line['quantity']!==1 ||
    $totals['currency_code']!=='KRW' || $totals['currency_minor_unit']!==0 ||
    $totals['total_tax']!=='0' || count($cart['shipping_rates'])!==1) exit(1);
$r=array_values(array_filter($cart['shipping_rates'][0]['shipping_rates'],
    static fn($rate)=>$rate['selected']===true));
if (count($r)!==1 || $r[0]['price']!==$totals['total_shipping']) exit(1);
$values=['unit'=>$line['totals']['line_subtotal'],'net'=>$line['totals']['line_total'],
    'discount'=>$totals['total_discount'],'shipping'=>$totals['total_shipping'],
    'fee'=>$totals['total_fees'],'total'=>$totals['total_price']];
foreach ($values as $x) if (!is_string($x) || !ctype_digit($x)) exit(1);
ow_reply(compact('calls','began','done')+array_map('intval',$values)+[
    'method'=>$r[0]['method_id'],'sha256'=>hash('sha256',wp_json_encode($cart))]);
