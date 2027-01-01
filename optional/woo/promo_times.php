<?php
/** Synthetic coupon dates in the private CLI store. Never change the system clock. */
require_once __DIR__.'/patch.php';
require_once __DIR__.'/rest.php';
offerwatch_patch_guard();

function pt_require($ok) {
    if (!$ok) throw new RuntimeException('Unexpected coupon time fixture');
}

function pt_save(int $id, $input, bool $draft=false): array {
    $coupon=new WC_Coupon($id);
    pt_require($coupon->get_code()==='save10' && (int)$coupon->get_amount()===10000);
    $coupon->set_status($draft?'draft':'publish');
    $coupon->set_date_expires($input);
    pt_require($coupon->save()===$id);
    wp_cache_flush();
    $stored=(int)get_post_meta($id,'date_expires',true);
    $read=new WC_Coupon($id);
    pt_require($stored>0 && $stored===$read->get_date_expires('edit')->getTimestamp()
        && $read->get_status()===($draft?'draft':'publish'));
    return ['given'=>$input,'stored'=>$stored];
}

function promo_times(array $in): array {
    pt_require(WP_HTTP_BLOCK_EXTERNAL && !get_current_user_id() && get_option('ow_methods'));
    $id=wc_get_coupon_id_by_code('save10');
    pt_require($id>0);
    if ($in['op']==='calendar') {
        $observed=[];
        pt_require(count($in['cases'])<=80);
        foreach ($in['cases'] as $key=>$value) {
            pt_require(is_int($value) || (is_string($value) && preg_match('/^[0-9T :Z+\-]{10,30}$/D',$value)));
            $observed[$key]=pt_save($id,$value);
        }
        return $observed;
    }
    pt_require($in['op']==='quote');
    $pid=wc_get_product_id_by_sku('SCHEDULE');
    pt_require($pid>0);
    $mode=$in['mode'];
    $delta=$in['delta'];
    pt_require(in_array($delta,[-900,-1,0,1,900],true));
    if (abs($delta)<=1 && microtime(true)-time()>.6) usleep(420000);
    $now=time();
    $target=$now+$delta;
    $local=(new DateTimeImmutable("@$target"))->setTimezone(wp_timezone());
    $value=match($mode) {
        'compact'=>$local->format('Y-m-d\TH:i:sO'),
        'colon'=>$local->format('Y-m-d\TH:i:sP'),
        'utc'=>gmdate('Y-m-d\TH:i:s\Z',$target),
        'epoch','draft'=>$target,
        'exclusive'=>$target-1,
        'naive_utc'=>gmdate('Y-m-d\TH:i:s',$target),
        'today'=>wp_date('Y-m-d',$now),
        'tomorrow'=>(new DateTimeImmutable("@$now"))->setTimezone(wp_timezone())->modify('+1 day')->format('Y-m-d'),
    };
    $record=pt_save($id,$value,$mode==='draft');
    $start=time();
    $quote=offerwatch_rest($pid,['coupon'=>'save10']);
    return $record+['now'=>$now,'start'=>$start,'end'=>time(),'quote'=>$quote];
}
