<?php
// Runs through WP-CLI in the isolated lab or the fixed loopback router after its guards.
if (!defined('ABSPATH') || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || !getenv('OW_LAB') || WP_HOME!=='http://offerwatch.invalid' ||
    DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock' || get_current_user_id() ||
    !preg_match('~/tmp/ow-wc-[a-zA-Z0-9_-]+$~D',getenv('OW_LAB')))exit(2);
$cli=PHP_SAPI==='cli' && defined('WP_CLI') && WP_CLI;
if ($cli) {
    if ($role!=='configure'){require __DIR__.'/catch_renew_quotepulse_plugin.php';return;}
    ob_start();require __DIR__.'/catch_renew_quotepulse_plugin.php';ob_end_clean();
} elseif (PHP_SAPI!=='cli-server'||$task!=='save'||__DIR__!==getenv('OW_LAB'))exit(3);
oc_need(WDR_VERSION==='2.6.18' && wp_timezone_string()==='Asia/Seoul' &&
        (int)get_option('gmt_offset')===9);
global $wpdb;
$signal=[];
if(!$cli){
    require __DIR__.'/signal.php';
    add_action('offerwatch_quotepulse_dirty',static function($kind)use(&$signal){
        oc_need($kind==='rule');
        $signal[]=hrtime(true);
    });
}
// [local start, first inactive second, percent, quantity]
$before=[[2,3,10,2],[1,7,6,2],[4,7,8,2],[2,4,9,2],[3,6,12,2],null,null,
    [4,7,3,2],[2,5,10,2],[1,4,12,2],[3,8,7,2],null,[2,6,4,2],[1,3,5,2],null];
$after=[2=>[2,4,8,2],3=>[6,8,9,2],4=>null,5=>[4,5,11,2],6=>[3,5,7,2],
 7=>[4,7,9,2],8=>[2,5,10,3],9=>[1,7,12,2],10=>[3,5,7,2],11=>[2,4,15,2],
 12=>[2,6,8,2],13=>null,14=>[4,9,14,2]];
$setup=$cli?['base'=>time()+9,'ids'=>[]]:get_option('feedbridge_lab');
$records=[];
foreach(($cli?$before:[$step-1=>$after[$step-1]]) as $i=>$event){
    if(!$event && $cli)continue;
    [$a,$b,$rate,$quantity]=$event??$before[$i];
    $origin=$setup['base']+$i*10+32400;
    $form=new \Wdr\App\Helpers\RuleForm();
    $form->title="Local ".$i;
    $form->enabled=$event?1:0;
    $form->discount_type='wdr_bulk_discount';
    if(isset($setup['ids'][$i]))$form->edit_rule=$setup['ids'][$i];
    $form->setFilter('products','in_list',[$ids[0]]);
    $form->setCumulativeOption('product');
    $form->setBulkRange($quantity,$quantity,$rate,'percentage','');
    $form->date_from=gmdate('Y-m-d H:i:s',$origin+$a);
    $form->date_to=gmdate('Y-m-d H:i:s',$origin+$b-1);
    $rule=new \Wdr\App\Helpers\Rule();
    $id=$rule->save($form->getForm());
    oc_need(is_numeric($id) && (int)$id>0 && (!isset($setup['ids'][$i]) || (int)$id===$setup['ids'][$i]));
    $setup['ids'][$i]=(int)$id;
    $stored=array_map('intval',$wpdb->get_row($wpdb->prepare("SELECT enabled,date_from,date_to FROM {$wpdb->prefix}wdr_rules WHERE id=%d",$id),ARRAY_N));
    oc_need($stored===[(int)(bool)$event,$origin+$a,$origin+$b-1]);
    $record=['promotionId'=>'Sale'.$i,'versionNumber'=>(!$cli && $before[$i])?'2':'1'];
    if ($stored[0]) {
        $record['attributes']=['itemIdInclusion'=>['A'],'promotionEffectiveTimePeriod'=>[
            'startTime'=>gmdate('Y-m-d\TH:i:s\Z',$stored[1]-32400),
            'endTime'=>gmdate('Y-m-d\TH:i:s\Z',$stored[2]-32400+1)]];
    } else $record['withdraw']=true;
    $records[]=$record;
}
if ($cli) update_option('feedbridge_lab',$setup,false);
else {
    oc_need(count($signal)===1);
    header('X-OW-Start: '.$signal[0]);
}
echo json_encode(['base'=>$setup['base'],'rows'=>$records],JSON_THROW_ON_ERROR);
return;
