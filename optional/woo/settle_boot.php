<?php
// Required BEFORE wp-settings.php in a disposable local CLI store only.
if (PHP_SAPI!=='cli' || $role!=='settle_boot' || !defined('ABSPATH') ||
    ABSPATH!==getenv('OW_LAB').'/wordpress/' || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON ||
    WP_ENVIRONMENT_TYPE!=='local') exit(1);
const SB_FEE='ow_boot_fee_10';
const SB_REV='ow_boot_revision_10';
function sb_now(): int {return (int)floor(microtime(true)*1000000);}
function sb_sql(string $key) {
    global $wpdb;
    return maybe_unserialize($wpdb->get_var($wpdb->prepare(
        "SELECT option_value FROM {$wpdb->options} WHERE option_name=%s",$key)));
}
function sb_cache(): array {
    $all=wp_cache_get('alloptions','options');
    $item=wp_cache_get(SB_FEE,'options');
    return [isset($all[SB_FEE])?(int)$all[SB_FEE]:null,$item===false?null:(int)$item];
}
function sb_pause(array $input): array {
    $dir=$input['dir'];
    if (!preg_match('~^/tmp/ow-boot-[a-zA-Z0-9_-]+$~D',$dir) ||
        filetype($dir.'/ready')!=='fifo' || filetype($dir.'/go')!=='fifo') exit(1);
    $signal=fopen($dir.'/ready','wb');
    $resume=fopen($dir.'/go','r+');
    $packet=$input['seq']."\n";
    $start=hrtime(true);
    if (fwrite($signal,$packet)!==strlen($packet) || !fflush($signal)) exit(1);
    $read=[$resume];
    $w=$e=null;
    if (stream_select($read,$w,$e,6)!==1 || fgets($resume,64)!==$packet) exit(1);
    $end=hrtime(true);
    fclose($signal);
    fclose($resume);
    return [$start,$end];
}
function sb_enter(): void {
    global $input,$boot;
    if (did_action('wp_loaded') || did_action('rest_api_init') || !did_action('plugins_loaded')) exit(1);
    $boot['plugins']=hrtime(true);
    $boot['initial']=sb_cache();
    if (!empty($input['warm'])) get_option(SB_FEE);
    $boot['cache']=sb_cache();
    $boot['gate']=isset($input['dir'])?sb_pause($input):[];
    $boot['resumed']=sb_cache();
}
function sb_main(array $input): never {
    global $boot;
    require_once __DIR__.'/patch.php';
    offerwatch_patch_guard();
    if (get_current_user_id() || wp_using_ext_object_cache() ||
        get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
    if ($input['op']==='edit') {
        wp_set_current_user(1);
        if (!current_user_can('manage_woocommerce') || !current_user_can('edit_post',10)) exit(1);
        $start=hrtime(true);
        $rev=$input['rev'];
        $fee=$input['fee'];
        if (!in_array($fee,[0,2200],true) || !is_int($rev)) exit(1);
        $changed=null;
        if ($rev) {
            if (!empty($input['reset'])) delete_option(SB_FEE);
            $changed=update_option(SB_FEE,(string)$fee,$input['auto']);
            $written=sb_now();
            if ((int)sb_sql(SB_FEE)!==$fee || !update_option(SB_REV,[$rev,$written],true)) exit(1);
        }
        ow_reply(['begin'=>$start,'saved'=>$changed,'fee'=>(int)sb_sql(SB_FEE),
            'state'=>sb_sql(SB_REV),'done'=>hrtime(true)]);
    }
    if ($input['op']!=='rest' || $input['path']!=='cart' || empty($input['key'])) exit(1);
    $boot['loaded']=hrtime(true);
    define('OFFERWATCH_NEXT',[10]);
    define('OFFERWATCH_PACKING',[10]);
    define('OFFERWATCH_SETTLE','guard');
    foreach (['next','select','sprint','settle'] as $slug) {
        require __DIR__."/../../woocommerce/offerwatch-$slug/offerwatch-$slug.php";
    }
    if ($input['fixed']) require __DIR__.'/../../woocommerce/offerwatch-settle-start/offerwatch-settle-start.php';
    $nonce=bin2hex(random_bytes(16));
    $req=new WP_REST_Request('GET','/wc/store/v1/cart');
    $req->set_header('Cart-Token',$input['key']);
    $req->set_header('X-OfferWatch-Packing',$nonce);
    $req->set_header('X-OfferWatch-Check',$nonce);
    add_filter('offerwatch_settle_snapshot',static function($base,$ids) use (&$boot,$input) {
        if ($ids!==[10] || $base!==null) exit(1);
        $db=sb_sql(SB_REV);
        [$rev,$written]=$input['source']==='cache'?get_option(SB_REV):$db;
        $values=['_rev'=>$rev];
        if ($input['fixed'] && $input['source']!=='missing') $values['_written_us']=$written;
        $boot['reads'][]=[hrtime(true),sb_now(),(int)sb_sql(SB_FEE),$db,$values];
        return $values;
    },10,2);
    add_action('woocommerce_cart_calculate_fees',static function($cart) use (&$boot) {
        if ($cart->get_cart_contents_count()!==1) return;
        $fee=(int)get_option(SB_FEE);
        $boot['fees'][]=[hrtime(true),$fee];
        if ($fee) $cart->add_fee('Packing',$fee,false);
    });
    add_filter('offerwatch_packing_krw',static function($fee,$p) use (&$boot) {
        if ($p->get_id()!==10) exit(1);
        $value=(int)get_option(SB_FEE);
        $boot['panel'][]=[hrtime(true),$value];
        return $value;
    },10,2);
    $res=rest_do_request($req);
    $headers=$res->get_headers();
    $data=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
    $ext=$data['extensions'];
    $offers=$ext['offerwatch-packing']['offers'];
    $item=$data['items'][0];
    $t=$data['totals'];
    if (get_current_user_id() || $res->get_status()!==200 || ($headers['X-OfferWatch-Packing']??null)!==$nonce ||
        ($headers['X-OfferWatch-Rates']??null)!==$nonce || count($offers)!==1 || $offers[0]['product']!==10 ||
        $offers[0]['sku']!=='LAST-LAMP' || $offers[0]['unit']!==97500 || $data['errors'] || $data['coupons'] ||
        count($data['items'])!==1 || $item['id']!==10 || $item['quantity']!==1 || $item['sku']!=='LAST-LAMP' ||
        $t['currency_code']!=='KRW' || $t['currency_minor_unit']!==0 ||
        preg_match('/"(_written_us|_rev)"/',wp_json_encode($ext))) throw new RuntimeException('Unexpected guest response');
    $boot['body']=['packing'=>$offers[0]['packing'],'clear'=>$ext['offerwatch-settle']['clear']??null,
        'cart'=>[(int)$t['total_items'],(int)$t['total_shipping'],(int)$t['total_fees'],(int)$t['total_price']]];
    $boot['done']=hrtime(true);
    ow_reply(['trace'=>$boot,'key'=>$headers['Cart-Token']??null]);
}
if ($input['op']==='rest') {
    $boot=['entry'=>hrtime(true),'start_us'=>(int)floor($_SERVER['REQUEST_TIME_FLOAT']*1000000)];
    $GLOBALS['wp_filter']['plugins_loaded'][-100][]=['function'=>'sb_enter','accepted_args'=>0];
}
