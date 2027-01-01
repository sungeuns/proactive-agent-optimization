<?php
// Test-only WP-CLI helper in the disposable QuotePulse fixture. No external shop.
if (PHP_SAPI!=='cli' || !defined('WP_CLI') || !WP_CLI || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || wp_get_environment_type()!=='local' ||
    WP_HOME!=='http://offerwatch.invalid' || !getenv('OW_LAB') ||
    DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock' ||
    !preg_match('~/tmp/ow-wc-[a-zA-Z0-9_-]+$~D',getenv('OW_LAB')))exit(2);
if ($role==='seed') {require __DIR__.'/catch_renew_quotepulse_plugin.php';return;}
if (get_current_user_id() || is_admin() || PHP_INT_SIZE!==8 ||
    WDR_VERSION!=='2.6.18' || date_default_timezone_get()!=='UTC')exit(3);

function rc_need($ok) {
    if (!$ok)throw new RuntimeException('Unexpected disposable clock fixture');
}
function rc_zone($zone){
    if (is_int($zone)) {
        update_option('timezone_string','');
        update_option('gmt_offset',$zone/3600);
    } else update_option('timezone_string',$zone);
    return wp_timezone();
}
function rc_save($a,$b,$edit=0){
    global $wpdb;
    $sku=wc_get_product_id_by_sku('OW-Q');
    rc_need($sku>0);
    $form=new \Wdr\App\Helpers\RuleForm();
    $form->title='RuleFeed clock';
    $form->enabled=1;
    $form->discount_type='wdr_bulk_discount';
    if($edit)$form->edit_rule=$edit;
    $form->setFilter('products','in_list',[$sku]);
    $form->setCumulativeOption('product');
    $form->setBulkRange(2,2,10,'percentage','');
    $form->date_from=$a;
    $form->date_to=$b;
    $id=(int)(new \Wdr\App\Helpers\Rule())->save($form->getForm());
    rc_need($id>0 && (!$edit || $edit===$id));
    $actual=$wpdb->get_row($wpdb->prepare("SELECT date_from,date_to FROM {$wpdb->prefix}wdr_rules WHERE id=%d AND enabled=1 AND deleted=0",$id),ARRAY_N);
    rc_need(is_array($actual) && count($actual)===2);
    return [$id,array_map('intval',$actual)];
}
function rc_stamp(){
    return (int)floor(microtime(true)*1000000);
}
function rc_selected($ids,$cache){
    $current=\Wdr\App\Models\DBTable::getRules(null,null,null,$cache);
    rc_need(is_array($current));
    $seen=array_map(static fn($r)=>(int)$r->id,$current);
    return array_map(static fn($id)=>in_array($id,$seen,true),$ids);
}
if ($role==='cases'){
    [$zone,$pairs]=$params;
    $tz=rc_zone($zone);
    $lo=strtotime('2025-12-15 UTC');
    $hi=strtotime('2027-01-15 UTC');
    $changes=$tz->getTransitions($lo,$hi);
    $segments=$changes===false ? [[$lo,$tz->getOffset(new DateTimeImmutable('@'.$lo))]]
        : array_map(static fn($v)=>[$v['ts'],$v['offset']],$changes);
    $rows=[];
    $id=0;
    foreach($pairs as [$a,$b]){
        [$id,$stored]=rc_save($a,$b,$id);
        $native=[];
        foreach([$a,$b] as $label){
            $parsed=new DateTimeImmutable($label,$tz);
            $native[]=[$parsed->getTimestamp(),$parsed->format('Y-m-d H:i')];
        }
        $rows[]=compact('stored','native');
    }
    $reply=['zone'=>wp_timezone_string(),'segments'=>$segments,'rows'=>$rows,
        'versions'=>[get_bloginfo('version'),WC_VERSION,WDR_VERSION,PHP_VERSION]];
} elseif($role==='probes') {
    [$target,$zones]=$params;
    rc_need($target%60===0 && $target>time() && $target<time()+15);
    $keys=$samples=$storage=[];
    foreach($zones as $zone){
        $tz=rc_zone($zone);
        $label=wp_timezone_string();
        $local=(new DateTimeImmutable('@'.$target))->setTimezone($tz);
        $minute=$local->format('Y-m-d H:i');
        foreach([[$local->modify('-1 minute')->format('Y-m-d H:i'),$minute],
                 [$minute,$local->modify('+1 minute')->format('Y-m-d H:i')],
                 [$minute,$minute]] as [$a,$b]){
            [$keys[$label][],$storage[$label][]]=rc_save($a,$b);
        }
    }
    $sql=[];
    add_filter('query',static function($q)use(&$sql){
        if(str_contains($q,'wdr_rules') && preg_match('/date_from <= (\d+).*date_to >= (\d+)/',$q,$m)) {
            $sql[]=[rc_stamp(), (int)$m[1], (int)$m[2]];
        }
        return $q;
    });
    foreach([-1,0,1] as $delta) {
        $left=($target+$delta)*1000000+100000-rc_stamp();
        rc_need($left>0);
        usleep($left);
        // Finish at the same zone that opens the next second, for a cache control.
        foreach($delta===0?array_reverse($zones):$zones as $j=>$zone) {
            $tz=rc_zone($zone);
            $label=wp_timezone_string();
            $sql=[];
            $start=rc_stamp();
            $option=get_option('gmt_offset');
            $clock=current_time('timestamp');
            $cached=($j===0 && $delta!==-1)?rc_selected($keys[$label],true):null;
            rc_need(!$sql);
            $fresh=rc_selected($keys[$label],false);
            rc_need(count($sql)===1);
            $finish=rc_stamp();
            $samples[$label][]=compact('start','option','clock','sql','fresh','cached','finish');
        }
    }
    $reply=compact('target','storage','samples');
} else exit(4);
echo json_encode($reply,JSON_THROW_ON_ERROR);
