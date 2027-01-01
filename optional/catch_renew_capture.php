<?php
// Synthetic controls only. The observer has no access to these commands.
require_once __DIR__.'/clerk.php';
function cap_batch($in) {
    $states=$in['states'];
    ck_need(is_array($states) && count($states)>0 && count($states)<=50);
    $steps=[];
    foreach ($states as $i=>$state) {
        $steps[]=ck_change(['state'=>$state]);
        if (!$i && ($in['barrier']??false)) {
            $dir=getenv('OW_LAB');
            ck_need(touch($dir.'/mid'));
            $until=ck_now()+10000;
            while(!file_exists($dir.'/resume')) {
                ck_need(ck_now()<$until);
                usleep(5000);
                clearstatcache();
            }
        }
    }
    return ['steps'=>$steps];
}
function cap_input($in) {
    switch ($in['op']) {
        case 'read': return OfferWatchCapture::read();
        case 'refresh': OfferWatchCapture::refresh();return ['at'=>ck_now()];
        case 'batch': return cap_batch($in);
        case 'miss':
            ck_need(remove_action('updated_option',[OfferWatchCapture::class,'rate'],20));
            return ck_change($in);
        case 'abort':
            ck_need(remove_action('shutdown',[OfferWatchCapture::class,'finish'],PHP_INT_MAX));
            return ck_change($in);
        default: throw new RuntimeException('Unknown control');
    }
}
ow_reply(cap_input($input));
