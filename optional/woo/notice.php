<?php
// Synthetic seller request and anonymous quote control, in a disposable store only.
if (PHP_SAPI!=='cli' || !defined('ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON ||
    wp_get_environment_type()!=='local' || get_current_user_id() ||
    get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();
if ($role==='lead_woo' && $input['op']==='cart') {
    add_action('woocommerce_cart_calculate_fees',static function($cart) {
        $n=(int)get_option('ow_notice_pack',0);
        if ($n) $cart->add_fee('Lab wrap',$n,false);
    });
    return;
}
if ($role!=='notice') exit(1);
$op=$input['op'];
$manager=get_user_by('login','lead-manager');
if (!$manager) exit(1);
wp_set_current_user($manager->ID);
if (!current_user_can('manage_woocommerce') || !current_user_can('edit_products')) exit(1);
$methods=get_option('ow_methods');
$flat='woocommerce_flat_rate_'.$methods['flat_rate'].'_settings';
$free='woocommerce_free_shipping_'.$methods['free_shipping'].'_settings';
$pack='ow_notice_pack';
if ($op==='prepare') {
    $p=wc_get_product(11);
    $p->set_sale_price('97500');
    $p->save();
    $x=get_option($flat);
    $x['cost']='2500';
    update_option($flat,$x);
    add_option($pack,0,'',false);
    ow_reply(['prepared'=>true]);
}
$pipe=$input['pipe'];
if (!preg_match('~^/tmp/ow-notice-[a-zA-Z0-9_-]+/events$~D',$pipe) || filetype($pipe)!=='fifo') exit(1);
$fd=fopen($pipe,'wb');
$ack=null;
if (!empty($input['ack'])) {
    $ackpath=dirname($pipe).'/ack';
    if (filetype($ackpath)!=='fifo') exit(1);
    $ack=fopen($ackpath,'r+');
}
$seq=$input['seq'];
$events=[];
$labels=[$pack=>'pack',$flat=>'flat',$free=>'free'];
function nt(string $kind,bool $notify=true): void {
    global $events,$seq,$fd,$ack;
    $at=hrtime(true);
    $sent=null;
    if ($notify) {
        $frame=$seq.' '.count($events)."\n";
        if (fwrite($fd,$frame)!==strlen($frame) || !fflush($fd)) exit(1);
        $sent=hrtime(true);
    }
    $events[]=[$kind,$at,$sent];
    if ($ack && str_starts_with($kind,'before:')) {
        $read=[$ack];
        $write=$except=null;
        $ready=stream_select($read,$write,$except,0,320000);
        if ($ready===false) exit(1);
        $event=$ready===0?'timeout':(fgets($ack,64)===$frame?'ack':'wrong');
        nt($event,false);
    }
}
add_filter('pre_update_option',static function($value,$key,$old) use ($labels) {
    if (isset($labels[$key])) nt('filter:'.$labels[$key]);
    return $value;
},1,3);
foreach (['update_option'=>'before','updated_option'=>'after'] as $action=>$tag) {
    add_action($action,static function($key) use ($labels,$tag) {
        if (isset($labels[$key])) nt($tag.':'.$labels[$key]);
    },1);
}
foreach (['woocommerce_before_product_object_save'=>'filter','woocommerce_after_product_object_save'=>'finish'] as $action=>$tag) {
    add_action($action,static function($p) use ($tag) {
        if (in_array($p->get_id(),[11,13],true)) nt($tag.':item'.$p->get_id());
    },1);
}
foreach (['update_post_meta'=>'before','updated_post_meta'=>'after'] as $action=>$tag) {
    add_action($action,static function($meta,$id,$key) use ($tag) {
        if ((int)$id===11 && $key==='_price') nt($tag.':price');
    },1,3);
}
// No SQL or payload leaves the process. Pre-execution bound, not a commit timestamp.
add_filter('query',static function($sql) use ($labels) {
    global $wpdb;
    if (str_starts_with(ltrim($sql),'UPDATE')) {
        if (str_contains($sql,$wpdb->options)) {
            foreach ($labels as $key=>$name) if (str_contains($sql,"'".$key."'")) nt('sql:'.$name,false);
        }
        if (str_contains($sql,$wpdb->postmeta) && str_contains($sql,"'_price'")) nt('sql:price',false);
    }
    return $sql;
},PHP_INT_MAX);
function nt_api(string $path,array $data): int {
    $req=new WP_REST_Request('PUT','/wc/v3/'.$path);
    $req->set_header('Content-Type','application/json');
    $req->set_body(wp_json_encode($data));
    return rest_do_request($req)->get_status();
}
$shipping='shipping/zones/1/methods/';
$cost=(int)$input['value'];
$status=0;
$begin=hrtime(true);
switch ($op) {
    case 'pack': case 'blocked': case 'rollback': case 'roundtrip':
        if ($op==='blocked') add_filter('pre_update_option',static fn($value,$key,$old)=>$key==='ow_notice_pack'?$old:$value,999,3);
        if ($op==='rollback') $wpdb->query('START TRANSACTION');
        $status=(int)update_option($pack,$cost);
        if ($op==='rollback') {
            $wpdb->query('ROLLBACK');
            nt('rollback',false);
        }
        if ($op==='roundtrip') update_option($pack,0);
        break;
    case 'silent':
        $status=$wpdb->update($wpdb->options,['option_value'=>(string)$cost],['option_name'=>$pack]);
        break;
    case 'file':
        $file=getenv('OW_LAB').'/lead-fee.flag';
        $status=(int)($cost?file_put_contents($file,'1'):unlink($file));
        break;
    case 'price': case 'other': case 'description': case 'denied': case 'bad':
        $id=$op==='other'?13:11;
        if ($op==='denied') wp_set_current_user(0);
        $data=$op==='description'?['description'=>'Synthetic copy']:['sale_price'=>(string)$cost];
        if ($op==='bad') $data=['status'=>'not-a-product-status'];
        $status=nt_api('products/'.$id,$data);
        break;
    case 'meta':
        $status=(int)update_post_meta(11,'_price',(string)$cost);
        break;
    case 'flat': case 'title': case 'minimum':
        $method=$methods[$op==='minimum'?'free_shipping':'flat_rate'];
        $setting=match($op) {
            'title'=>['title'=>'Other label'],'minimum'=>['min_amount'=>(string)$cost],
            default=>['cost'=>(string)$cost],
        };
        $status=nt_api($shipping.$method,['settings'=>$setting]);
        break;
    default: exit(1);
}
$done=hrtime(true);
fclose($fd);
ow_reply(['begin'=>$begin,'done'=>$done,'status'=>$status,'events'=>$events]);
