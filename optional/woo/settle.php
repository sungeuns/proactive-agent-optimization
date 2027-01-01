<?php
// Only executed by the disposable, non-networked WP fixture.
if (PHP_SAPI!=='cli' || $role!=='settle' || !defined('ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || wp_get_environment_type()!=='local' || get_current_user_id() ||
    wp_using_ext_object_cache() || get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();
const ST_KEY='ow_settle_fee';

function st_db(): array {
    global $wpdb;
    $row=$wpdb->get_row($wpdb->prepare("SELECT option_value,autoload FROM {$wpdb->options} WHERE option_name=%s",ST_KEY),ARRAY_A);
    if (!in_array($row['option_value'],['0','1100','2200'],true)) exit(1);
    return [(int)$row['option_value'],$row['autoload']];
}
function st_cache(): array {
    $all=wp_cache_get('alloptions','options');
    $single=wp_cache_get(ST_KEY,'options');
    return [isset($all[ST_KEY])?(int)$all[ST_KEY]:null,$single===false?null:(int)$single];
}
if ($input['op']==='reset' || $input['op']==='save') {
    wp_set_current_user(1);
    if (!current_user_can('manage_woocommerce')) exit(1);
    if ($input['op']==='reset') {
        delete_option(ST_KEY);
        if (!add_option(ST_KEY,(string)$input['initial'],'',$input['autoload'])) exit(1);
        ow_reply(['state'=>st_db()]);
    }
    $writes=[];
    $before=hrtime(true);
    if ($input['rollback']) $wpdb->query('START TRANSACTION');
    foreach ($input['values'] as $value) {
        if (!in_array($value,[0,1100,2200],true)) exit(1);
        $ok=update_option(ST_KEY,(string)$value);
        $writes[]=[$value,$ok,st_db()[0],hrtime(true)];
    }
    if ($input['rollback']) $wpdb->query('ROLLBACK');
    ow_reply(['begin'=>$before,'writes'=>$writes,'state'=>st_db(),'done'=>hrtime(true)]);
}
if ($input['op']!=='rest') exit(1);
$path=$input['path'];
if (!in_array($path,['cart','cart/update-customer','cart/add-item'],true)) exit(1);
$req=new WP_REST_Request($_SERVER['REQUEST_METHOD'],'/wc/store/v1/'.$path);
if (isset($input['key'])) $req->set_header('Cart-Token',$input['key']);
if ($_SERVER['REQUEST_METHOD']==='POST') {
    $addr=['country'=>'KR','postcode'=>'04524','state'=>'','city'=>''];
    $req->set_header('Content-Type','application/json');
    $req->set_body(wp_json_encode($path==='cart/add-item'?['id'=>10,'quantity'=>1]:
        ['shipping_address'=>$addr,'billing_address'=>$addr]));
}
$mode=$input['mode']??'normal';
$phase=$input['phase']??'none';
$barriers=[];
$charges=[];
$begin=hrtime(true);
$isolation=$input['snapshot']??null;
if ($isolation) {
    // Deliberate counterexample only, separate from the ordinary Woo measurement.
    if ($isolation==='repeatable') $wpdb->query('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ');
    elseif ($isolation==='committed') $wpdb->query('SET TRANSACTION ISOLATION LEVEL READ COMMITTED');
    else exit(1);
    if ($wpdb->last_error!=='' || $wpdb->query('START TRANSACTION')===false) exit(1);
}
$early=!empty($input['warm'])?(int)get_option(ST_KEY):null;
function st_lookup(): int {
    global $mode;
    return $mode==='db'?st_db()[0]:(int)get_option(ST_KEY);
}
function st_barrier(string $point): void {
    global $phase,$barriers,$mode,$input;
    if ($phase!==$point || $barriers) return;
    $dir=$input['dir'];
    if (!preg_match('~^/tmp/ow-settle-[a-zA-Z0-9_-]+$~D',$dir) ||
        filetype($dir.'/ready')!=='fifo' || filetype($dir.'/go')!=='fifo') exit(1);
    $signal=fopen($dir.'/ready','wb');
    $resume=fopen($dir.'/go','r+');
    $packet=$input['seq']."\n";
    $before=st_db();
    $cache=st_cache();
    $start=hrtime(true);
    if (fwrite($signal,$packet)!==strlen($packet) || !fflush($signal)) exit(1);
    $read=[$resume];
    $w=$e=null;
    $ready=stream_select($read,$w,$e,$input['timeout']?0:6,$input['timeout']?60000:0);
    if ($ready===false || ($ready && fgets($resume,64)!==$packet)) exit(1);
    $end=hrtime(true);
    $after=st_db();
    $cached=st_cache();
    if (in_array($mode,['key','both'],true)) wp_cache_delete(ST_KEY,'options');
    if ($mode==='both') wp_cache_delete('alloptions','options');
    $barriers[]=['point'=>$point,'begin'=>$start,'resume'=>$end,'ack'=>(bool)$ready,
        'before'=>$before,'after'=>$after,'cache'=>$cache,'cached'=>$cached,'retained'=>st_cache()];
    fclose($signal);
    fclose($resume);
}
add_filter('rest_request_before_callbacks',static function($result,$handler,$request) use ($req) {
    if ($request===$req) st_barrier('before');
    return $result;
},1,3);
add_action('woocommerce_cart_calculate_fees',static function($cart) use (&$charges) {
    if (!$cart->get_cart_contents_count()) return;
    st_barrier('fee');
    $fee=st_lookup();
    $charges[]=[hrtime(true),$fee];
    if ($fee) $cart->add_fee('Synthetic packing',$fee,false);
},20);
add_filter('rest_request_after_callbacks',static function($res,$handler,$request) use ($req) {
    if ($request===$req) st_barrier('after');
    return $res;
},PHP_INT_MAX,3);
$res=rest_do_request($req);
$body=json_decode(wp_json_encode(rest_get_server()->response_to_data($res,false)),true,64,JSON_THROW_ON_ERROR);
if (get_current_user_id() || !in_array($res->get_status(),[200,201],true) ||
    !empty($body['coupons']) || !empty($body['errors'])) exit(1);
$totals=null;
if ($body['items']) {
    $item=$body['items'][0];
    $t=$body['totals'];
    if (count($body['items'])!==1 || $item['id']!==10 || $item['sku']!=='LAST-LAMP' ||
        $item['quantity']!==1 || $t['currency_code']!=='KRW' || $t['currency_minor_unit']!==0 ||
        $body['shipping_address']['country']!=='KR' || $body['shipping_address']['postcode']!=='04524' ||
        $t['total_tax']!=='0' || $t['total_discount']!=='0') exit(1);
    $totals=[(int)$t['total_items'],(int)$t['total_shipping'],(int)$t['total_fees'],(int)$t['total_price']];
} elseif ($path==='cart/update-customer' && $body['shipping_address']['postcode']!=='04524') exit(1);
$hint=st_lookup();
$summary=['begin'=>$begin,'status'=>$res->get_status(),'early'=>$early,
    'barriers'=>$barriers,'charges'=>$charges,'cart'=>$totals,
    'hint'=>$hint,'option'=>(int)get_option(ST_KEY),'db'=>st_db(),'cache'=>st_cache(),'done'=>hrtime(true)];
if ($isolation) {
    if ($wpdb->query('COMMIT')===false) exit(1);
    $summary['db_outside']=st_db();
}
ow_reply(['key'=>$res->get_headers()['Cart-Token']??null,'summary'=>$summary]);
