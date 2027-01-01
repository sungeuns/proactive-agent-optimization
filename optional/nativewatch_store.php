<?php
// Disposable store with a real product.updated registration, no outward HTTP.
if (PHP_SAPI !== 'cli' || $role !== 'nativewatch' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type() !== 'local' || get_option('active_plugins') !== ['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/woo/patch.php';
require_once __DIR__.'/woo/hooks.php';
$_SERVER['HTTPS']='on';
$_SERVER['SERVER_PORT']='443';
offerwatch_patch_guard();
$manager=get_user_by('login','lead-manager');
if (!$manager || !user_can($manager,'manage_woocommerce')) exit(1);
$id=11;
$p=wc_get_product($id);
if (!$p || 'LEAD-B'!==$p->get_sku() || !$p->is_type('simple')) exit(1);
$url='https://lab.offerwatch.invalid/native';
$messages=[];
$code=($input['op']==='fail')?503:200;
add_filter('woocommerce_webhook_enable_delivery_log', '__return_false');
add_filter('pre_http_request',static function($prior,$args,$destination) use (&$messages,$url,$code) {
    if ($url!==$destination || $args['method']!=='POST') return $prior;
    $h=$args['headers'];
    if (isset($h['X-WC-Webhook-Topic'])) {
        $messages[]=['at'=>(int)floor(microtime(true)*1000),'source'=>$h['X-WC-Webhook-Source'],
        'topic'=>$h['X-WC-Webhook-Topic'],'signature'=>$h['X-WC-Webhook-Signature'],'body'=>$args['body']];
    }
    return ['headers'=>[],'body'=>'','response'=>['code'=>$code,'message'=>$code===200?'OK':'Service Unavailable'],'cookies'=>[]];
},PHP_INT_MAX,3);
$op=$input['op'];
if ($op==='init') {
    wp_set_current_user($manager->ID);
    update_option('woocommerce_coming_soon','no');
    if (get_option('nativewatch_id') || !preg_match('/^[a-f0-9]{64}$/D',$input['secret'])) exit(1);
    $wh=new WC_Webhook();
    $wh->set_topic('product.updated');
    $wh->set_status('active');
    $wh->set_user_id($manager->ID);
    $wh->set_delivery_url($url);
    $wh->set_secret($input['secret']);
    $wh->set_api_version('wp_api_v3');
    $wh->set_name('Local product signal');
    $wid=$wh->save();
    if (!$wid || !add_option('nativewatch_id',$wid)) exit(1);
    ow_reply(['version'=>$wh->get_api_version(),'topic'=>$wh->get_topic(),'id'=>$wid]);
}
$wid=(int)get_option('nativewatch_id');
if (!$wid) exit(1);
$pending=static function() use ($wid,$id) {
    $actions=as_get_scheduled_actions(['hook'=>'woocommerce_deliver_webhook_async','group'=>'woocommerce-webhooks',
        'status'=>ActionScheduler_Store::STATUS_PENDING,'per_page'=>20],'ids');
    $ids=[];
    foreach ($actions as $job) {
        $args=ActionScheduler::store()->fetch_action($job)->get_args();
        if ((int)$args['webhook_id']===$wid && (int)$args['arg']===$id) $ids[]=$job;
    }
    return array_values($ids);
};
$before=$pending();
if ($op==='inspect') {
    ow_reply(['pending'=>$before,'failures'=>(int)wc_get_webhook($wid)->get_failure_count()]);
}
if ($op==='deliver' || $op==='fail') {
    if (count($before)!==1) throw new RuntimeException('Expected one queued job, got '.count($before));
    $job=$before[0];
    ActionScheduler::runner()->process_action($job,'Native trial');
    if (ActionScheduler::store()->get_status($job)!==ActionScheduler_Store::STATUS_COMPLETE) exit(1);
    if (count($messages)!==1) throw new RuntimeException('Expected a webhook');
    if ($op==='fail' && ($input['retry']??false)===true) {
        $wh=wc_get_webhook($wid);
        if ($wh->get_status()!=='active' || $wh->get_topic()!=='product.updated' ||
            $wh->get_delivery_url()!==$url || (int)$wh->get_failure_count()!==1 || $pending()) exit(1);
        // One explicitly authorized retry in the disposable fixture, no second attempt on failure.
        wc_webhook_process_delivery($wh, $id);
    }
} elseif (in_array($op,['start','end'],true)) {
    [$job,$due]=ow_sale_job($id,$op);
    if ($due>time()) exit(1);
    ActionScheduler::runner()->process_action($job,'Native trial');
    if (ActionScheduler::store()->get_status($job)!==ActionScheduler_Store::STATUS_COMPLETE) exit(1);
} else {
    wp_set_current_user($manager->ID);
    if ($op==='edit') {
        $p->set_description('Revised product care instructions '.(int)floor(microtime(true)*1000));
    } elseif ($op==='reset' || $op==='sale') {
        $from=$op==='sale' ? $input['start'] : null;
        $end=$op==='sale' ? $input['end'] : null;
        if ($op==='sale' && (!is_int($from) || !is_int($end) || abs($from-time())>180 ||
            abs($end-time())>180 || $from>=$end || !in_array($input['unit'],[97500,97501],true))) exit(1);
        $p->set_sale_price($from===null ? '' : (string)$input['unit']);
        $p->set_date_on_sale_from($from);
        $p->set_date_on_sale_to($end);
    } else exit(1);
    $p->save();
    wp_set_current_user(0);
}
// Observe the actual shutdown-queued job after WooCommerce has processed the request once.
add_action('shutdown', static function() use ($op,$before,$pending,&$messages,$id,$wid,$code) {
$after=$pending();
$live=new WC_Product_Simple($id);
ow_reply(['op'=>$op,'before'=>$before,'after'=>$after,'response'=>$messages ? $code : null,'failures'=>(int)wc_get_webhook($wid)->get_failure_count(),'messages'=>$messages,
    'price'=>(int)$live->get_price('edit'),'on_sale'=>$live->is_on_sale(),
    'start'=>$live->get_date_on_sale_from('edit')?->getTimestamp(),
    'end'=>$live->get_date_on_sale_to('edit')?->getTimestamp()]);
}, PHP_INT_MAX);
exit(0);
