<?php
// Disposable site only. Capture the native outgoing HTTP arguments before any transport.
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
if (!in_array($role,['retime_store','evening_store'],true) || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || wp_get_environment_type()!=='local' || get_current_user_id()) exit(1);
$evening=$role==='evening_store';
$topic=$evening?'action.wc_offerwatch_evening':'action.wc_offerwatch_retime_earlier';
$url='https://receiver.invalid/'.($evening?'evening':'earlier');
if (isset($input['secret'])) {
    $actor=get_user_by('login','lead-manager');
    if (!$actor || !user_can($actor,'manage_woocommerce') ||
        !preg_match('/^[0-9a-f]{64}$/D',$input['secret']) || !wc_is_webhook_valid_topic($topic)) exit(1);
    wp_set_current_user($actor->ID);
    $hook=new WC_Webhook();
    $hook->set_user_id($actor->ID);
    $hook->set_name('Check time in isolated lab');
    $hook->set_delivery_url($url);
    $hook->set_topic($topic);
    $hook->set_secret($input['secret']);
    $hook->set_status('active');
    $hook->set_api_version('wp_api_v3');
    $hook->save();
    ow_reply(['topic'=>$hook->get_topic(),'active'=>$hook->get_status(),'id'=>$hook->get_id()]);
}
$ids=as_get_scheduled_actions([
    'hook'=>'woocommerce_deliver_webhook_async','group'=>'woocommerce-webhooks',
    'status'=>ActionScheduler_Store::STATUS_PENDING,'per_page'=>3,'orderby'=>'action_id','order'=>'ASC',
], 'ids');
$out=[];
add_filter('pre_http_request', static function($pre,$args,$to) use (&$out,$url,$topic) {
    if ($to!==$url || $args['method']!=='POST' || $args['headers']['X-WC-Webhook-Topic']!==$topic) return $pre;
    $out[]=['signature'=>$args['headers']['X-WC-Webhook-Signature'],'body'=>$args['body']];
    return ['headers'=>[], 'body'=>'', 'response'=>['code'=>204,'message'=>'Lab interception'],'cookies'=>[]];
},PHP_INT_MAX,3);
foreach ($ids as $job) {
    if (ActionScheduler::store()->fetch_action($job)->get_schedule()->get_date()->getTimestamp()>time()) exit(1);
    ActionScheduler::runner()->process_action($job,'Retime test');
    if (ActionScheduler::store()->get_status($job)!==ActionScheduler_Store::STATUS_COMPLETE) exit(1);
}
if (count($ids)!==count($out)) throw new RuntimeException('Unobserved lab delivery');
ow_reply(['queued'=>count($ids),'packets'=>$out]);
