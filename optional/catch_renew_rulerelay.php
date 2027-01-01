<?php
// Injected only into the isolated shop's guarded loopback test router.
if (!defined('ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON ||
    !getenv('OW_LAB') || WP_HOME!=='http://offerwatch.invalid' ||
    DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock' || get_current_user_id() ||
    PHP_SAPI!=='cli-server' || __DIR__!==getenv('OW_LAB') || $task!=='check' ||
    $step!==1 || wp_get_environment_type()!=='local' || wp_timezone_string()!=='Asia/Seoul' ||
    (int)get_option('gmt_offset')!==9) exit(2);
wp_set_current_user(1);
require_once ABSPATH.'wp-admin/includes/admin.php';
set_current_screen('dashboard');
oc_need(is_admin() && current_user_can('manage_woocommerce'));
$_POST=['wdr-export'=>'1','security'=>wp_create_nonce('awdr_export_rules')];
$t=hrtime(true);
ob_start(static function($csv) use ($ids,$t) {
    return json_encode(['product'=>$ids[0],'us'=>intdiv(hrtime(true)-$t,1000),'csv'=>$csv],JSON_THROW_ON_ERROR);
});
ob_start();
(new \Wdr\App\Controllers\ManageDiscount())->awdrExportCsv();
exit(5);
