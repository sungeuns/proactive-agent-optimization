<?php
// Private local fixture. The product's merchant packing rule and its revision
// occupy one WP option so that a read cannot straddle separate writes.
if (PHP_SAPI!=='cli' || $role!=='settle_serial' || !defined('ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || wp_get_environment_type()!=='local' || get_current_user_id() ||
    wp_using_ext_object_cache() || get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();
define('OFFERWATCH_NEXT',[10]);
define('OFFERWATCH_PACKING',[10]);
define('OFFERWATCH_SETTLE','guard');
foreach (['next','select','sprint','settle'] as $slug) {
    require __DIR__."/../../woocommerce/offerwatch-$slug/offerwatch-$slug.php";
}
const SS_KEY='ow_serial_10';
function ss_db(): array {
    global $wpdb;
    $row=maybe_unserialize($wpdb->get_var($wpdb->prepare(
        "SELECT option_value FROM {$wpdb->options} WHERE option_name=%s",SS_KEY)));
    if (!is_array($row) || !is_int($row[0]) || !is_int($row[1])) exit(1);
    return $row;
}
if ($input['op']==='start' || $input['op']==='edit') {
    wp_set_current_user(1);
    if (!current_user_can('manage_woocommerce') || !current_user_can('edit_post',10)) exit(1);
    if ($input['op']==='start') {
        $p=wc_get_product(10);
        $p->set_sale_price('');
        $p->set_date_on_sale_from(null);
        $p->set_date_on_sale_to(null);
        $p->save();
        $p=wc_get_product(10);
        $p->set_sale_price('97500');
        $p->set_date_on_sale_from(time()-60);
        $p->set_date_on_sale_to(time()+7200);
        $p->save();
        ow_reply(['id'=>$p->get_id()]);
    }
    $start=hrtime(true);
    $values=$input['values'];
    $saved=null;
    if ($values!==null) {
        if (!is_int($values[0]) || $values[0]<1 || !in_array($values[1],[0,2200],true)) exit(1);
        $saved=update_option(SS_KEY,$values,true);
    }
    ow_reply(['start'=>$start,'saved'=>$saved,'db'=>ss_db(),'done'=>hrtime(true)]);
}
if ($input['op']!=='rest' || $input['path']!=='cart' || empty($input['key'])) exit(1);
$source=$input['source'];
$reads=[];
$panel=[];
$gate=[];
$nonce=bin2hex(random_bytes(16));
$req=new WP_REST_Request('GET','/wc/store/v1/cart');
$req->set_header('Cart-Token',$input['key']);
$req->set_header('X-OfferWatch-Packing',$nonce);
$req->set_header('X-OfferWatch-Check',$nonce);
add_filter('offerwatch_settle_snapshot',static function($base,$ids) use (&$reads,$source) {
    if ($ids!==[10] || $base!==null) exit(1);
    $db=ss_db();
    $option=get_option(SS_KEY);
    $rev=match ($source) {'cache'=>$option[0],'missing'=>null,'sql'=>$db[0]};
    $reads[]=[hrtime(true),$db,$option,$rev];
    return $rev===null?[]:['_rev'=>$rev];
},10,2);
add_action('woocommerce_cart_calculate_fees',static function($cart) {
    if ($cart->get_cart_contents_count()!==1) return;
    $fee=get_option(SS_KEY)[1];
    if ($fee) $cart->add_fee('Packing',$fee,false);
});
add_filter('offerwatch_packing_krw',static function($fee,$p) use (&$panel) {
    if ($p->get_id()!==10) exit(1);
    $value=get_option(SS_KEY)[1];
    $panel[]=[hrtime(true),$value];
    return $value;
},10,2);
function ss_observe($res,string $nonce): array {
    if (!$res instanceof WP_REST_Response || $res->get_status()!==200) exit(1);
    $headers=$res->get_headers();
    $data=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
    $ext=$data['extensions'];
    $offers=$ext['offerwatch-packing']['offers'];
    $item=$data['items'][0];
    $t=$data['totals'];
    if (($headers['X-OfferWatch-Packing']??null)!==$nonce || ($headers['X-OfferWatch-Rates']??null)!==$nonce ||
        count($offers)!==1 || $offers[0]['product']!==10 || $offers[0]['sku']!=='LAST-LAMP' ||
        $offers[0]['unit']!==97500 || $data['errors'] || $data['coupons'] ||
        count($data['items'])!==1 || $item['id']!==10 || $item['quantity']!==1 || $item['sku']!=='LAST-LAMP' ||
        $t['currency_code']!=='KRW' || $t['currency_minor_unit']!==0 ||
        str_contains(wp_json_encode($ext),'"_rev"')) throw new RuntimeException('Unexpected guest response');
    return ['packing'=>$offers[0]['packing'],'clear'=>$ext['offerwatch-settle']['clear']??null,
        'cart'=>[(int)$t['total_items'],(int)$t['total_shipping'],(int)$t['total_fees'],(int)$t['total_price']]];
}
// Select schedules its finish at 30 and Settle at 40, both at PHP_INT_MAX.
if (isset($input['dir'])) {
    add_filter('rest_request_before_callbacks',static function($pre,$handler,$request) use ($req,$input,&$gate,$nonce) {
        if ($request!==$req) return $pre;
        add_filter('rest_request_after_callbacks',static function($res,$h,$r) use ($req,$input,&$gate,$nonce) {
            if ($req!==$r) return $res;
            $body=ss_observe($res,$nonce);
            $dir=$input['dir'];
            if (!preg_match('~^/tmp/ow-serial-[a-zA-Z0-9_-]+$~D',$dir) ||
                filetype($dir.'/ready')!=='fifo' || filetype($dir.'/go')!=='fifo') exit(1);
            $signal=fopen($dir.'/ready','wb');
            $resume=fopen($dir.'/go','r+');
            $packet=$input['seq']."\n";
            $begin=hrtime(true);
            if (fwrite($signal,$packet)!==strlen($packet) || !fflush($signal)) exit(1);
            $read=[$resume];
            $w=$e=null;
            if (stream_select($read,$w,$e,6)!==1 || fgets($resume,64)!==$packet) exit(1);
            $gate=['body'=>$body,'begin'=>$begin,'resume'=>hrtime(true)];
            fclose($signal);
            fclose($resume);
            return $res;
        },PHP_INT_MAX,3);
        return $pre;
    },$input['late']?45:35,3);
}
$res=rest_do_request($req);
$body=ss_observe($res,$nonce);
if (get_current_user_id()) exit(1);
ow_reply(['key'=>$res->get_headers()['Cart-Token']??null,'trace'=>[
    'reads'=>$reads,'panel'=>$panel,'gate'=>$gate,'body'=>$body,'db'=>ss_db(),'done'=>hrtime(true)]]);
