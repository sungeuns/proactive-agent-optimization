<?php
// Invoked inside a disposable, local-only lab. No external object cache.
if ($input['op']==='qb_loop') {
    $dir=$input['dir'];
    $mode=$input['mode'];
    shelf_need($role==='livecross' && PHP_SAPI==='cli' && !wp_using_ext_object_cache() &&
        is_dir($dir) && str_starts_with($dir,'/tmp/') &&
        in_array($mode,['fields','cached','flush'],true));
    $open=hrtime(true);
    shelf_need(touch($dir.'/ready'));
    for ($idx=0;$idx<30;$idx++) {
        while (!is_file($dir.'/read'.$idx)) {
            shelf_need(hrtime(true)-$open<51000000000);
            usleep(500);
        }
        $receipt=qb_measure(static function() use ($mode) {
            if ($mode==='fields') return [qb_fields(),qb_reservations(false)];
            if ($mode==='flush') shelf_need(wp_cache_flush());
            $catalog=lcs_products();
            $out=[];
            foreach (['04524','63122'] as $zone) {
                foreach (['OW-Q','OW-S'] as $sku) $out[]=$catalog['seller'][$sku]['quote'][$zone];
            }
            return $out;
        });
        shelf_need(file_put_contents($dir.'/staged',json_encode($receipt,JSON_THROW_ON_ERROR))>0);
        shelf_need(rename($dir.'/staged',$dir.'/result'.$idx));
    }
    ow_reply([$mode,$idx]);
}
