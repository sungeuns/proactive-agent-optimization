<?php
// Short, timed windows on a throwaway WooCommerce shop. Not for installation.
if (PHP_SAPI !== 'cli' || !defined('WP_CLI') || !WP_CLI ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON ||
    !getenv('OW_LAB') || DB_HOST !== 'localhost:'.getenv('OW_LAB').'/store.sock' ||
    WP_HOME !== 'http://offerwatch.invalid' || wp_get_environment_type() !== 'local') exit(2);
if ($role !== 'configure') {
    require __DIR__.'/catch_renew_quotepulse_plugin.php';
    return;
}
ob_start(); require __DIR__.'/catch_renew_quotepulse_plugin.php'; ob_end_clean();
oc_need(WDR_VERSION==='2.6.18' && wp_timezone_string()==='Asia/Seoul' &&
        (int)get_option('gmt_offset')===9 && date_default_timezone_get()==='UTC');
$when = time()+12;
$starts = [2,1,3,4,2,1,4,3,2,4,1,3];
$spans = [1,2,2,1,3,4,1,2,3,1,2,3];
$rates = [5,10,7,12,8,6,9,15,11,14,3,10];
foreach ($rates as $i=>$rate) {
    $quantity=$i===11 ? 3 : 2;
    $form=new \Wdr\App\Helpers\RuleForm();
    $form->title="Local ".$i;
    $form->enabled=1;
    $form->discount_type='wdr_bulk_discount';
    $form->setFilter('products','in_list',[$ids[0]]);
    $form->setCumulativeOption('product');
    $form->setBulkRange($quantity,$quantity,$rate,'percentage','');
    $start=$when+8*$i+$starts[$i];
    $form->date_from=wp_date('Y-m-d H:i:s',$start);
    $form->date_to=wp_date('Y-m-d H:i:s',$start+$spans[$i]-1);
    $id=(new \Wdr\App\Helpers\Rule())->save($form->getForm());
    oc_need(is_numeric($id) && (int)$id>0);
}
wp_set_current_user(1);
require_once ABSPATH.'wp-admin/includes/admin.php';
set_current_screen('dashboard');
oc_need(is_admin() && current_user_can('manage_woocommerce'));
$_POST=['wdr-export'=>'1','security'=>wp_create_nonce('awdr_export_rules')];
$t=hrtime(true);
ob_start(static function($csv) use ($when,$ids,$t) {
    return json_encode(['base'=>$when,'product'=>$ids[0],'us'=>intdiv(hrtime(true)-$t,1000),
        'csv'=>$csv],JSON_THROW_ON_ERROR);
});
ob_start();
(new \Wdr\App\Controllers\ManageDiscount())->awdrExportCsv();
exit(5);
