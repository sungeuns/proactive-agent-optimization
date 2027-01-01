<?php
// Only included by the isolated CLI before the store operation.
require __DIR__.'/receipt.php';
add_filter('woocommerce_webhook_should_deliver',static function($enabled,$hook,$arg) {
    return $enabled && in_array(ht_arm($hook),['queue','ledger'],true);
},10,3);
add_action('woocommerce_webhook_delivery',static function($args,$result,$elapsed,$product,$id) use (&$r) {
    $hook=new WC_Webhook($id);
    if (ht_arm($hook)!=='queue') return;
    $header=wp_remote_retrieve_header($result,'x-ow-stored');
    $code=(int)wp_remote_retrieve_response_code($result);
    $seq=get_option('pm_stamp')[0][0];
    $r['ack']=[$code,$header,$seq];
    $routes=get_option('bs_receivers');
    $required=['direct'=>$code<200 || $code>=300,
        'both'=>!\OfferWatch\ReceiptTrial\stored($code,$header,ht_sku($product),$seq)];
    foreach ($required as $arm=>$send) {
        if (!$send) continue;
        $backup=new WC_Webhook($routes[$arm]);
        nq_check(ht_arm($backup)===$arm && $backup->get_status()==='active');
        $job=as_schedule_single_action(time(),NQ_JOB,
            ['webhook_id'=>$backup->get_id(),'arg'=>$product],'woocommerce-webhooks');
        nq_check($job>0);
        $r['extra'][$arm]=$job;
    }
},11,5);
