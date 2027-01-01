<?php
// Isolated fixture. The existing WP transport blocker remains in place on every request.
if (PHP_SAPI!=='cli' || $role!=='ack_woo' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type()!=='local' || get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
const OW_ACK_URL='https://offerwatch.invalid/ack';
const OW_ACK_EVENT='woocommerce_ack_notice';
const OW_ACK_HOOK='woocommerce_deliver_webhook_async';
function ack_require($ok,string $where): void {
    if (!$ok) throw new RuntimeException('Unexpected isolated webhook result: '.$where);
}
function ack_state(int $id): array {
    $w=new WC_Webhook($id);
    ack_require($id && $w->get_id()===$id,'reopen');
    return ['status'=>$w->get_status(),'count'=>(int)$w->get_failure_count(),'pending_ping'=>(bool)$w->get_pending_delivery()];
}
function ack_pending(): array {
    $ids=as_get_scheduled_actions(['hook'=>OW_ACK_HOOK,'group'=>'woocommerce-webhooks',
        'status'=>ActionScheduler_Store::STATUS_PENDING,'per_page'=>50],'ids');
    sort($ids,SORT_NUMERIC);
    return $ids;
}
$ack_actor=get_user_by('login','local-operator');
ack_require($ack_actor && user_can($ack_actor,'manage_woocommerce'),'temporary operator');
$op=$input['op'];
$code=$input['code']??null;
$persist=$input['persist']??false;
$attempts=[];
$disabled=0;
add_action('woocommerce_webhook_disabled_due_delivery_failures',static function() use (&$disabled){ ++$disabled; });
add_filter('pre_http_request',static function($blocked,$args,$url) use ($code,$persist,&$attempts) {
    // Never return false. All non-fixture traffic retains the original error.
    if ($url!==OW_ACK_URL) return new WP_Error('offline','No remote calls in lab');
    ack_require(is_wp_error($blocked) && $blocked->get_error_code()==='offline','missing earlier HTTP block');
    ack_require($args['method']==='POST' && $code!==null,'unexpected HTTP request');
    $headers=$args['headers'];
    $ping=!isset($headers['X-WC-Webhook-Delivery-ID']);
    $row=['ping'=>$ping,'code'=>$code,'blocked'=>true,'redirects'=>$args['redirection']];
    if ($ping) {
        ack_require(str_starts_with($args['body'],'webhook_id='),'ping body');
    } else {
        $payload=json_decode($args['body'],true,8,JSON_THROW_ON_ERROR);
        $key=$payload['arg'];
        ack_require($payload['action']===OW_ACK_EVENT && is_int($key) && $key>0,'event');
        // Use the actual header only inside the throwaway store. Export equality classes only.
        $seen=get_option('ow_ack_headers',[]);
        $id=$headers['X-WC-Webhook-Delivery-ID'];
        if (!isset($seen[$id])) {
            $seen[$id]=count($seen)+1;
            update_option('ow_ack_headers',$seen,false);
        }
        $stored=$persist && add_option('ow_ack_entry_'.$key,1,'',false);
        $row+=['event'=>$key,'delivery_group'=>$seen[$id],'receiver_commit'=>$persist,'new_entry'=>$stored];
    }
    $attempts[]=$row;
    if (in_array($code,['connect','lost'],true)) return new WP_Error('http_request_failed','Lab transport outcome');
    ack_require(is_int($code) && $code>=100 && $code<=599,'mock response code');
    return ['response'=>['code'=>$code,'message'=>'Test result'],'headers'=>($code>=300 && $code<400)?
        ['location'=>'https://offerwatch.invalid/later']:[],'body'=>'','cookies'=>[]];
},PHP_INT_MAX,3);
if ($op==='init') {
    $w=new WC_Webhook();
    $w->set_user_id($ack_actor->ID);
    $w->set_name('Isolated synthetic event');
    $w->set_delivery_url(OW_ACK_URL);
    $w->set_topic('action.'.OW_ACK_EVENT);
    $w->set_status('active');
    $w->set_secret(bin2hex(random_bytes(32)));
    $w->set_api_version('wp_api_v3');
    $id=$w->save();
    add_option('ow_ack_hook_id',$id,'',false);
    ow_reply(['state'=>ack_state($id),'threshold'=>apply_filters('woocommerce_max_webhook_delivery_failures',5),
        'scheduler'=>ActionScheduler_Versions::instance()->latest_version()]);
}
$id=(int)get_option('ow_ack_hook_id');
$before=ack_state($id);
$result=[];
if ($op==='emit') {
    foreach ($input['events'] as $n) {
        ack_require(is_int($n) && $n>0,'arg');
        do_action(OW_ACK_EVENT,$n);
    }
    // The real shutdown hook schedules deliveries after returning this observation.
    $result=['enqueued'=>did_action('woocommerce_webhook_process_delivery')];
} elseif ($op==='run') {
    $ids=ack_pending();
    $result['jobs_before']=count($ids);
    if (!empty($input['align'])) while (microtime(true)-time()>0.12) usleep(10000);
    $job_status=[];
    // The worker may stop taking work with pending jobs still in its queue.
    foreach (array_slice($ids,0,$input['limit']??count($ids)) as $job) {
        $started=(int)floor(microtime(true)*1000);
        ActionScheduler::runner()->process_action($job,'local-ack-lab');
        $job_status[]=['began'=>$started,'end'=>(int)floor(microtime(true)*1000),
            'status'=>ActionScheduler::store()->get_status($job),'state'=>ack_state($id)];
    }
    $result['jobs']=$job_status;
} elseif ($op==='ping') {
    $result['accepted']=(new WC_Webhook($id))->deliver_ping()===true;
} elseif ($op==='state') {
    wp_set_current_user($ack_actor->ID);
    ack_require(in_array($input['status'],['active','paused'],true),'status');
    $req=new WP_REST_Request('PUT','/wc/v3/webhooks/'.$id);
    $req->set_header('Content-Type','application/json');
    $req->set_body(wp_json_encode(['status'=>$input['status']]));
    $res=rest_do_request($req);
    ack_require($res->get_status()===200,'REST update '.$res->get_status());
} elseif ($op==='inspect') {
    $result['receipts']=[];
    foreach ($input['events'] as $key) {
        if (get_option('ow_ack_entry_'.$key,false)) $result['receipts'][]=$key;
    }
} else exit(1);
ow_reply($result+['before'=>$before,'after'=>ack_state($id),'attempts'=>$attempts,
    'disabled_calls'=>$disabled,'pending_jobs'=>count(ack_pending())]);
