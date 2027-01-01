<?php
// Called only in QuotePulse's isolated shop helper. Never discover installations.
if (PHP_SAPI !== 'cli' || !defined('WP_CLI') || !WP_CLI || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || WP_HOME!=='http://offerwatch.invalid' || wp_get_environment_type()!=='local' ||
    !getenv('OW_LAB') || DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock') exit(2);

$fixture=__DIR__.'/catch_renew_quotepulse_plugin.php';
if ($role==='seed') {require $fixture;return;}
if ($role==='configure') {
    if (!wp_mkdir_p(WPMU_PLUGIN_DIR)) exit(3);
    $observer=__DIR__.'/catch_renew_warmquote_schedule_observe.php';
    $hook=dirname(__DIR__).'/tools/offerwatch_renew_quotepulse_hook.php';
    $target=WPMU_PLUGIN_DIR.'/warmquote.php';
    $file="<?php\nrequire ".var_export($observer,true).";\nrequire ".var_export($hook,true).";\n";
    if (file_exists($target) || file_put_contents($target,$file)!==strlen($file)) exit(4);
    require $fixture;
    return;
}
if (!function_exists('schedule_stamp') || get_current_user_id() || wp_timezone_string()!=='Asia/Seoul' ||
    WDR_VERSION!=='2.6.18' || date_default_timezone_get()!=='UTC') exit(5);
$offset=(int)get_option('gmt_offset')*3600;
$frame=['mu'=>$GLOBALS['schedule_start'],'entry'=>schedule_stamp(),'offset'=>$offset,
        'versions'=>[get_bloginfo('version'),WC_VERSION,WDR_VERSION,PHP_VERSION]];
if ($role==='schedule') {
    [$enabled,$pct,$from,$to,$utc]=$params;
    $shift=$utc ? 0 : $offset;
    $form=new \Wdr\App\Helpers\RuleForm();
    $form->title='Window';
    $form->enabled=$enabled;
    $form->discount_type='wdr_bulk_discount';
    $form->edit_rule=(int)get_option('window_lab_id',0);
    $form->setFilter('products','in_list',[wc_get_product_id_by_sku('OW-Q')]);
    $form->setCumulativeOption('product');
    $form->setBulkRange(2,2,$pct,'percentage','');
    $form->date_from=gmdate('Y-m-d H:i:s',$from+$shift);
    $form->date_to=gmdate('Y-m-d H:i:s',$to+$shift);
    $rule=new \Wdr\App\Helpers\Rule();
    $number=$rule->save($form->getForm());
    if(!is_numeric($number) || (int)$number<1) exit(6);
    update_option('window_lab_id',(int)$number,false);
} elseif ($role==='read') {
    [$reverse,$pause]=$params;
    if ($pause!==null) {
        $remaining=$pause*1000000+50000-schedule_stamp();
        if ($remaining<=0 || $remaining>3000000) exit(7);
        usleep($remaining);
    }
    $params=$reverse;
    $frame['render']=schedule_stamp();
    ob_start();
    require $fixture;
    $frame['quote']=json_decode(ob_get_clean(),true,32,JSON_THROW_ON_ERROR);
    $frame['finish']=schedule_stamp();
} else exit(8);
global $wpdb;
$fields=$wpdb->get_row("SELECT id, enabled, date_from,date_to FROM {$wpdb->prefix}wdr_rules ORDER BY id DESC LIMIT 1",ARRAY_N);
if (!$fields) exit(9);
$frame['stored']=array_map('intval',$fields);
$frame['events']=$GLOBALS['schedule_counts'];
$frame['sql']=$GLOBALS['schedule_select'];
$frame['end']=schedule_stamp();
echo json_encode($frame,JSON_THROW_ON_ERROR);
