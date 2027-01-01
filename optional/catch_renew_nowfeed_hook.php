<?php
// This file is only loaded by the disposable shop fixture.
if (PHP_SAPI !== 'cli' || !defined('WP_CLI') || !WP_CLI || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || !getenv('OW_LAB') || DB_HOST !== 'localhost:'.getenv('OW_LAB').'/store.sock' ||
    WP_HOME !== 'http://offerwatch.invalid' || wp_get_environment_type() !== 'local') exit(2);
if ($role==='seed' || $role==='context') {
    require __DIR__.'/catch_renew_rulefeed_exports.php';
    return;
}
if (WDR_VERSION !== '2.6.18' || wp_timezone_string() !== 'Asia/Seoul' ||
    date_default_timezone_get() !== 'UTC' || get_current_user_id()) exit(3);
require_once ABSPATH.'wp-admin/includes/plugin.php';
$nfPlugin='offerwatch_renew_nowfeed_hook.php';
$nfSource=dirname(__DIR__).'/tools/'.$nfPlugin;
$nfTarget=WP_PLUGIN_DIR.'/'.$nfPlugin;
$nfActive=is_plugin_active($nfPlugin);
$nfMarks=[];
$nfMark=static function($name)use(&$nfMarks) {
    $nfMarks[]=[$name,hrtime(true)];
};
foreach ([-101,-99] as $priority) {
    add_action('shutdown',static fn()=>$nfMark((string)$priority),$priority,0);
}
add_action('advanced_woo_discount_rules_after_save_rule',static fn()=>$nfMark('saved'),5,0);
add_action('offerwatch_quotepulse_dirty',static fn()=>$nfMark('old'),5,0);
add_action('offerwatch_nowfeed_refresh',static fn()=>$nfMark('refresh'),10,0);
// WordPress inserts an empty placeholder for ordinary callbacks with
// accepted_args=1. Inspect the original arity, never the payloads.
$nfArity=[];
add_action('all',static function($hook)use(&$nfArity){
    if ($hook==='offerwatch_nowfeed_refresh') $nfArity[]=func_num_args()-1;
},1,99);
$nfRole=$role;
ob_start(static function($raw)use(&$nfMarks,&$nfArity,$nfActive,$nfRole) {
    $answer=json_decode($raw,true,32,JSON_THROW_ON_ERROR);
    $value=match ($nfRole) {
        'cart'=>$answer['cart'],
        'run'=>$answer['ok'],
        'write'=>$answer[0],
        'invalid'=>($answer['success']===false && !empty($answer['data'])),
        'activate','deactivate'=>$answer,
    };
    return json_encode([
        'active'=>$nfActive, 'value'=>$value, 'marks'=>$nfMarks, 'arity'=>$nfArity,
        'calls'=>did_action('offerwatch_nowfeed_refresh'),
    ],JSON_THROW_ON_ERROR);
});
$nfMark('start');
if ($role==='activate' || $role==='deactivate') {
    wp_set_current_user(1);
    if (!current_user_can('activate_plugins') || !current_user_can('manage_woocommerce')) exit(4);
    if ($role==='activate') {
        if (file_exists($nfTarget) || !copy($nfSource,$nfTarget)) exit(5);
        wp_clean_plugins_cache(false);
        $ok=activate_plugin($nfPlugin);
        if (is_wp_error($ok) || !is_plugin_active($nfPlugin)) exit(6);
    } else {
        if (!$nfActive) exit(7);
        deactivate_plugins($nfPlugin);
        if (is_plugin_active($nfPlugin)) exit(8);
    }
    echo json_encode([
        'enabled'=>is_plugin_active($nfPlugin),
        'digest'=>hash_file('sha256',$nfTarget),
        'name'=>get_plugin_data($nfTarget,false,false)['Name'],
    ],JSON_THROW_ON_ERROR);
    return;
}
if ($role==='cart' || $role==='write') {
    if ($role==='cart') { $role='read'; $params=0; }
    // A direct Rule::save via the plugin helper without the older observer,
    // or a separate guest request with a newly initialized Store API cart.
    require __DIR__.'/catch_renew_quotepulse_plugin.php';
    return;
}
if ($role==='invalid') {
    wp_set_current_user(1);
    require_once ABSPATH.'wp-admin/includes/admin.php';
    set_current_screen('dashboard');
    if (!is_admin() || !current_user_can('manage_woocommerce')) exit(9);
    $_POST=$_REQUEST=[
        'action'=>'wdr_ajax', 'method'=>'save_rule','awdr_nonce'=>wp_create_nonce('wdr_ajax_save_rule'),
        'title'=>'Invalid date trial', 'enabled'=>'1', 'discount_type'=>'wdr_bulk_discount',
        'date_from'=>'invalid',
    ];
    do_action('wp_ajax_wdr_ajax');
    exit(10);
}
if ($role!=='run') exit(11);
// Real administrator dispatcher, complete with the previous QuotePulse observer.
require __DIR__.'/catch_renew_rulerelay_hooks.php';
