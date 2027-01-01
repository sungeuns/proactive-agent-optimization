<?php
// Preload disjoint one-second sales in an isolated CLI lab.
if(PHP_SAPI!=='cli'||!defined('WP_CLI')||!WP_CLI||!WP_HTTP_BLOCK_EXTERNAL||!DISABLE_WP_CRON||
   !getenv('OW_LAB')||DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock'||WP_HOME!=='http://offerwatch.invalid')exit(2);
if($role!=='configure'){
    require __DIR__.'/catch_renew_quotepulse_plugin.php';
    return;
}
if(!$params || get_current_user_id() || wp_timezone_string()!=='Asia/Seoul' || WDR_VERSION!=='2.6.18')exit(3);
ob_start();require __DIR__.'/catch_renew_quotepulse_plugin.php';ob_end_clean();
$times=[1,4,3,5,2,3,2,5,1,4];
$rates=[5,8,15,7,12,10,6,14,9,11];
$base=time()+9;
$offset=(int)get_option('gmt_offset')*3600;
if($offset!==32400)throw new RuntimeException("zone");
foreach($rates as $index=>$rate){
    $when=$base+10*$index+$times[$index];
    $form=new \Wdr\App\Helpers\RuleForm();
    $form->title='QuotePulse local';
    $form->enabled=1;
    $form->discount_type='wdr_bulk_discount';
    $form->setFilter('products','in_list',[$ids[0]]);
    $form->setCumulativeOption('product');
    $form->setBulkRange(2,2,$rate,'percentage','');
    $form->date_from=gmdate('Y-m-d H:i:s',$when+$offset);
    $form->date_to=gmdate('Y-m-d H:i:s',$when+$offset);
    $rule=new \Wdr\App\Helpers\Rule();
    $number=$rule->save($form->getForm());
    if(!is_numeric($number)||(int)$number<1)throw new RuntimeException("save $index");
}
global $wpdb;
$stored=$wpdb->get_results("SELECT enabled,date_from,date_to FROM {$wpdb->prefix}wdr_rules WHERE enabled = 1 ORDER BY id",ARRAY_N);
foreach($times as $index=>$t){
   $second=$base+10*$index+$t+$offset;
   if(array_map('intval',$stored[$index])!==[1,$second,$second])throw new RuntimeException(json_encode([$second,$index,$stored]));
}
echo json_encode(['base'=>$base,'count'=>count($stored)]);
