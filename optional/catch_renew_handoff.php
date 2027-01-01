<?php
// Loaded only in the isolated CLI harness. The primary and the always-on control
// are registered for every event. The other two are scheduled on demand.
require __DIR__.'/receipt.php';
add_filter('woocommerce_webhook_should_deliver',static function($enabled,$hook,$arg) {
    return $enabled && in_array(ht_arm($hook),['queue','ledger'],true);
},10,3);
function ow_extra($arm,$product,&$r) {
    $routes=get_option('bs_receivers');
    $backup=new WC_Webhook($routes[$arm]);
    nq_check(ht_arm($backup)===$arm && $backup->get_status()==='active');
    $job=as_schedule_single_action(time(),NQ_JOB,
        ['webhook_id'=>$backup->get_id(),'arg'=>$product],'woocommerce-webhooks');
    nq_check($job>0);
    $r['extra'][$arm]=$job;
}
add_action('woocommerce_webhook_delivery',static function($args,$result,$elapsed,$product,$id) use (&$r) {
    $hook=new WC_Webhook($id);
    if (ht_arm($hook)!=='queue') return;
    $header=wp_remote_retrieve_header($result,'x-ow-stored');
    $code=(int)wp_remote_retrieve_response_code($result);
    $sent=json_decode($args['body'],true,32,JSON_THROW_ON_ERROR);
    $seq=$sent['ow_stamp'][0];
    $r['ack']=[$code,$header,$seq];
    nq_check(get_option('pm_stamp')[0][0]===$seq);
    if (!\OfferWatch\ReceiptTrial\stored($code,$header,ht_sku($product),$seq)) {
        ow_extra('both',$product,$r);
    }
    update_option('handoff_finished',$seq);
},11,5);
if ($op==='run' && ($input['check']??false)) {
    $id=wc_get_product_id_by_sku('RP-01');
    $current=get_option('pm_stamp')[0][0];
    $seen=(int)get_option('handoff_finished',0);
    $r['guard']=[$current,$seen,nq_ms()];
    if ($seen!==$current && (int)get_option('handoff_requested',0)!==$current) {
        ow_extra('direct',$id,$r);
        update_option('handoff_requested',$current);
    }
}
