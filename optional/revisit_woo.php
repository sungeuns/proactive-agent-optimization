<?php
// Real local Woo changes on the five synthetic LEAD products only.
if (PHP_SAPI!=='cli' || $role!=='revisit_woo' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()) exit(1);
require_once __DIR__.'/woo/patch.php';
require_once __DIR__.'/woo/fixture.php';
offerwatch_patch_guard();
$manager=get_user_by('login','lead-manager');
if (!$manager || wp_get_environment_type()!=='local' ||
    get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
wp_set_current_user($manager->ID);
if (!current_user_can('edit_products') || !current_user_can('manage_woocommerce')) exit(1);
$step=$input['op'];
if (!in_array($step,['sale','before_again','sale_again','close'],true)) exit(1);
$cancel=in_array($step,['before_again','close'],true);
$start=$step==='sale'?(new DateTimeImmutable('yesterday 03:04:05',wp_timezone()))->getTimestamp():time()-1;
$end=$step==='sale'?(new DateTimeImmutable('tomorrow 08:09:10',wp_timezone()))->getTimestamp():time()+3600;
foreach ([10=>95000,11=>97500,12=>99000,14=>99999] as $id=>$amount) {
    $p=wc_get_product($id);
    if (!$p || !$p->is_type('simple') || $p->get_sku()!=='LEAD-'.chr($id+55) ||
        !$p->is_in_stock() || $p->is_on_sale()!==$cancel) exit(1);
    $p->set_sale_price($cancel?'':(string)$amount);
    $p->set_date_on_sale_from($cancel?null:$start);
    $p->set_date_on_sale_to($cancel?null:$end);
    if ($p->save()!==$id) exit(1);
}
if ($cancel) {
    if ($step==='before_again' && !unlink(getenv('OW_LAB').'/lead-fee.flag')) exit(1);
    ow_terms(['cost'=>4000,'threshold'=>100000]);
}
ow_reply(['active'=>!$cancel]);
