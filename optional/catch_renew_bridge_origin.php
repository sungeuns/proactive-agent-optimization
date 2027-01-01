<?php
// Private harness only. Publish one revision atomically, separately from scheduled jobs.
require_once __DIR__.'/origin.php';
add_action('woocommerce_update_product',static function($id,$product) use (&$r) {
    [$current,$prior]=get_option('pm_stamp');
    $until=($product->get_date_on_sale_to('edit')?->getTimestamp()??0)*1000;
    $end=$until>$current[1]?$until:$current[1]+4000;
    $data=['seq'=>$current[0],'time'=>$current[1],'sale'=>$until>$current[1]];
    foreach(['current','history'] as $v) {
        foreach(['html','json'] as $format) {
            $name=$v.'.'.$format;
            $body=\OfferWatch\Bridge\render($current,$v==='history'?$prior:null,$end,$format);
            $data[$name]=$body;
            $r['publications'][$name]=[strlen($body),hash('sha256',$body)];
        }
    }
    $path=__DIR__.'/revision.json';
    $blob=json_encode($data,JSON_THROW_ON_ERROR);
    $r['publish_start']=nq_ms();
    nq_check(file_put_contents($path.'.tmp',$blob)===strlen($blob));
    nq_check(rename($path.'.tmp',$path));
    $r['publish_end']=nq_ms();
},15,2);
