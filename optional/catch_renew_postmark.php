<?php
// CLI only. The original guards enforce a disposable WooCommerce database.
require __DIR__.'/nativequeue.php';


const HT_URLS = [
    'queue'=>'http://127.0.0.1:8080/queue',
    'ledger'=>'http://127.0.0.1:8080/ledger',
    'direct'=>'http://127.0.0.1:8080/direct',
    'both'=>'http://127.0.0.1:8080/both',
];
function ht_arm($hook) {
    $arm = array_search($hook->get_delivery_url(), HT_URLS, true);
    nq_check($arm !== false && $hook->get_topic() === NQ_TOPIC);
    return $arm;
}
function ht_sku($id) {
    $sku = wc_get_product($id)->get_sku();
    nq_check($sku==='RP-01');
    return $sku;
}
function ht_jobs() {
    $jobs=[];
    foreach(nq_pending() as $j) {
        $jobs[]=[ht_arm(new WC_Webhook($j['webhook'])), ht_sku($j['product']), 1000*$j['due']];
    }
    return $jobs;
}

add_filter('woocommerce_webhook_enable_delivery_log', '__return_false', PHP_INT_MAX);
define('WP_ACCESSIBLE_HOSTS','127.0.0.1');
add_filter('http_request_host_is_external', static fn($allowed,$host,$url)=>
    $host==='127.0.0.1' && in_array($url,HT_URLS,true), PHP_INT_MAX, 3);
add_filter('pre_http_request',static function($blocked,$args,$url) {
    nq_check(is_wp_error($blocked) && $blocked->get_error_code()==='offline');
    if ($args['method']!=='POST' || !in_array($url,HT_URLS,true)) return $blocked;
    return false;
},PHP_INT_MAX,3);

$op=$input['op'];
$r=['op'=>$op,'start'=>nq_ms(),'updates'=>[],'eligible'=>[],'jobs'=>[],'responses'=>[],'workers'=>[]];
add_filter('woocommerce_webhook_deliver_async',static function($async,$hook) use ($input) {
    if ($input['defer']??false) return $async;
    return in_array(ht_arm($hook),['direct','both'],true)?false:$async;
},10,2);
add_filter('woocommerce_webhook_payload', static function($body,$resource,$id,$hook) use (&$r) {
    $arm=ht_arm(new WC_Webhook($hook));
    $r['workers'][]=[$arm,nq_ms()];
    nq_check($resource==='product' && $body['sku']===ht_sku($id));
    [$record,$prior]=get_option('pm_stamp');
    [$seq,$tick,$total,$available]=$record;
    nq_check((int)$body['price']+4000===$total && $available===1);
    $body['ow_stamp']=[$seq,$tick,$tick+4000,4000];
    if (in_array($arm,['ledger','both'],true)) $body['ow_before']=$prior;
    return $body;
},10,4);
add_action('woocommerce_webhook_process_delivery', static function($hook,$id) use (&$r) {
    $r['eligible'][]=[ht_arm($hook),ht_sku($id)];
},11,2);
add_action('woocommerce_update_product', static function($id,$product) use (&$r) {
    $prior=get_option('pm_stamp', [null])[0];
    $total=4000+(int)get_post_meta($id,'_price',true);
    nq_check(ht_sku($id)==='RP-01' && $product->is_in_stock() && $product->is_purchasable());
    $record=[1+($prior[0]??0),nq_ms(),$total,1];
    nq_check(update_option('pm_stamp',[$record,$prior]));
    $r['updates'][]=$record;
},9,2);
add_action('woocommerce_webhook_delivery',static function($args,$response,$elapsed,$arg,$id) use (&$r) {
    $hook=new WC_Webhook($id);
    $r['responses'][]=[ht_arm($hook),ht_sku($arg),wp_remote_retrieve_response_code($response),
        strlen($args['body']),nq_ms(),$hook->get_failure_count()];
},10,5);

if ($op==='run') {
    foreach(nq_pending() as $job) {
        $unused=[];
        $start=nq_ms();
        nq_run($job['id'],$job['due'],$unused);
        $r['jobs'][]=[$start,nq_ms(),$unused['jobs'][0]['us']];
    }
} else {
    wp_set_current_user(get_user_by('login','local-operator')->ID);
    nq_check(current_user_can('manage_woocommerce'));
    if ($op==='register') {
        foreach(HT_URLS as $arm=>$url) {
            $req=new WP_REST_Request('POST','/wc/v3/webhooks');
            $req->set_param('topic', NQ_TOPIC);
            $req->set_param('delivery_url', $url);
            $req->set_param('secret', $input['keys'][$arm]);
            $result=rest_do_request($req);
            nq_check($result->get_status()===201);
            $hook=new WC_Webhook($result->get_data()['id']);
            nq_check(ht_arm($hook)===$arm && $hook->get_status()==='active' && !$hook->get_pending_delivery());
            $r['registration'][$arm]=[$result->get_status(),$hook->get_api_version()];
        }
    } else {
        nq_check($op==='save' && in_array($input['total'],[100000,105000],true));
        $p=wc_get_product(wc_get_product_id_by_sku('RP-01'));
        $price=(string)($input['total']-4000);
        $p->set_regular_price($price);
        $p->set_price($price);
        $p->set_name('RP-01 '.nq_ms());
        $p->save();
    }
}
add_action('shutdown', static function() use (&$r) {
    $r['pending']=ht_jobs();
    $count=fn($status)=>count(wc_get_orders(['limit'=>-1,'return'=>'ids','status'=>$status]));
    $r['orders']=[$count(array_keys(wc_get_order_statuses())),$count(['wc-checkout-draft'])];
    $r['end']=nq_ms();
    ow_reply($r);
},PHP_INT_MAX);
exit(0);
