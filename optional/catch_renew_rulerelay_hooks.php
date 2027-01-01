<?php
// Only the existing Unix-socket disposable shop. No admin HTML, account or token is returned.
if (PHP_SAPI !== 'cli' || !defined('WP_CLI') || !WP_CLI || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || !getenv('OW_LAB') || DB_HOST !== 'localhost:'.getenv('OW_LAB').'/store.sock' ||
    WP_HOME !== 'http://offerwatch.invalid' || wp_get_environment_type() !== 'local') exit(2);
if (in_array($role, ['seed', 'context', 'export'], true)) {
    require __DIR__.'/catch_renew_rulefeed_exports.php';
    return;
}
if ($role !== 'run' || WDR_VERSION !== '2.6.18' || wp_timezone_string() !== 'Asia/Seoul' ||
    date_default_timezone_get() !== 'UTC' || get_current_user_id()) exit(3);
wp_set_current_user(1);
require_once ABSPATH.'wp-admin/includes/admin.php';
set_current_screen('dashboard');
if (!is_admin() || !current_user_can('manage_woocommerce') ||
    has_action('wp_ajax_wdr_ajax', [\Wdr\App\Router::$ajax_requests,'wdr_ajax_requests']) !== 10) exit(4);
require dirname(__DIR__).'/tools/offerwatch_renew_quotepulse_hook.php';

global $wpdb;
$table = $wpdb->prefix.'wdr_rules';
$read = static function () use ($table, $wpdb) {
    $rows = $wpdb->get_results("SELECT id,enabled,priority,date_from,date_to,bulk_adjustments FROM $table WHERE id>3 AND deleted=0 ORDER BY id",ARRAY_A);
    if ($wpdb->last_error) exit(5);
    return array_map(static function($r) {
        $bulk = json_decode($r['bulk_adjustments'],true,16,JSON_THROW_ON_ERROR);
        return [(int)$r['id'], (int)$r['enabled'], (int)$r['priority'], (int)$r['date_from'],
            (int)$r['date_to'], (int)$bulk['ranges'][0]['value']];
    },$rows);
};
[$method,$arg]=$params;
$product=wc_get_product_id_by_sku('OW-Q');
if (!$product) exit(6);
if ($method==='save_rule' || $method==='helper') {
    [$id,$time,$pct]=$arg;
    $form=[
        'edit_rule'=>(string)$id,'title'=>'Scheduled Q','enabled'=>'1','exclusive'=>'0',
        'usage_limits'=>'0','discount_type'=>'wdr_bulk_discount',
        'filters'=>[['type'=>'products','method'=>'in_list','value'=>[(string)$product]]],
        'additional'=>['condition_relationship'=>'and'],
        'bulk_adjustments'=>['operator'=>'product','ranges'=>[[
            'from'=>'2','to'=>'2','type'=>'percentage','value'=>(string)$pct,'label'=>'',
        ]]],
        'date_from'=>wp_date('Y-m-d H:i',$time),
        'date_to'=>wp_date('Y-m-d H:i',$time+600),
    ];
    $nonce='wdr_ajax_save_rule';
} elseif ($method==='manage_status') {
    $form=['rowid'=>(string)$arg[0], 'changeto'=>(string)$arg[1]];
    $nonce='wdr_ajax_manage_status'.$arg[0];
} elseif ($method==='delete_rule') {
    $form=['rowid'=>(string)$arg[0]];
    $nonce='wdr_ajax_delete_rule'.$arg[0];
} elseif ($method==='bulk_action') {
    $form=['wdr_bulk_action'=>$arg[0],'saved_rules'=>array_map('strval',$arg[1])];
    $nonce='awdr_ajax_rule_bulk_actions';
} elseif ($method==='update_priority_order') {
    $form=['position'=>['drag_position'=>(string)$arg[0],'drop_position'=>(string)$arg[1]]];
    $nonce='awdr_rule_list';
} else exit(7);
if ($method!=='helper') {
    $_POST=$_REQUEST=wp_slash($form+[
        'action'=>'wdr_ajax','method'=>$method,'awdr_nonce'=>wp_create_nonce($nonce)
    ]);
}
$events=[];
$shutdown=null;
$t0=0;
$stamp=static function($kind)use(&$events,&$t0){
    $events[]=[$kind,intdiv(hrtime(true)-$t0,1000)];
};
add_action('wp_ajax_wdr_ajax',static fn()=>$stamp('early'),1,0);
add_action('wp_ajax_wdr_ajax',static fn()=>$stamp('late'),99,0);
add_action('offerwatch_quotepulse_dirty',static fn($kind)=>$stamp('dirty_'.$kind),10,1);
foreach (['updated_option','save_post_product','advanced_woo_discount_rules_after_save_rule',
    'advanced_woo_discount_rules_after_delete_rule','advanced_woo_discount_rules_after_delete_rules'] as $hook) {
    add_action($hook,static fn()=>$stamp($hook),9,0);
}
// A query filter runs before the database call. Never keep SQL text or alter the query.
add_filter('query',static function($query)use($table,$stamp){
    if (stripos($query,$table)!==false && preg_match('/^\s*(INSERT|UPDATE|DELETE|REPLACE)\b/i',$query)) $stamp('write_attempt');
    return $query;
},1);
add_action('shutdown',static function()use(&$shutdown,$read,$stamp){
    $stamp('shutdown');
    $shutdown=$read();
    $stamp('sample');
},-100,0);
$before=$read();
ob_start(static function($raw)use(&$events,&$shutdown,$before,$method) {
    $reply=json_decode($raw,true,32,JSON_THROW_ON_ERROR);
    $ok=match ($method) {
        'helper'=>is_int($reply)&&$reply>0,
        'save_rule'=>($reply['success']??false)===true,
        'manage_status'=>in_array($reply['status']??null,[0,1],true),
        'delete_rule','update_priority_order'=>!empty($reply['html']),
        'bulk_action'=>in_array($reply[$_POST['wdr_bulk_action']]??'',['enabled','disabled','deleted'],true),
    };
    return json_encode(compact('ok','before','shutdown','events'),JSON_THROW_ON_ERROR);
});
$t0=hrtime(true);
if ($method==='helper') {
    echo json_encode((int)(new \Wdr\App\Helpers\Rule())->save($form));
    return;
}
do_action('wp_ajax_wdr_ajax');
exit(8);
