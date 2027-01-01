<?php
// Store owner of the disposable shop can change only the synthetic simple SKU.
if (PHP_SAPI !== 'cli' || $role !== 'ledger_store' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type() !== 'local' || get_option('active_plugins') !== ['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
$manager=get_user_by('login','lead-manager');
if (!$manager || !user_can($manager,'manage_woocommerce')) exit(1);
wp_set_current_user($manager->ID);
$p=wc_get_product(11);
if (!$p || 'LEAD-B'!==$p->get_sku() || !$p->is_type('simple')) exit(1);
$from=$input['start'];
$until=$input['end'];
if (($from===null)!==($until===null)) exit(1);
if ($from!==null && (!is_int($from) || !is_int($until) ||
    abs(time()-$from)>240 || $from>time() || $until<=time() || $until-time()>240)) exit(1);
update_option('woocommerce_coming_soon','no');
$unit=$input['unit'];
if (!in_array($unit, [97500,97501,98500,99000,100000],true)) exit(1);
$p->set_sale_price($from===null ? '' : (string)$unit);
$p->set_date_on_sale_from($from);
$p->set_date_on_sale_to($until);
if (isset($input['visibility'])) {
    if (!in_array($input['visibility'],['visible','hidden'],true)) exit(1);
    $p->set_catalog_visibility($input['visibility']);
}
$p->save();
$ref=get_post_meta(11, '_offerwatch_window_instance', true);
if (($from!==null)!==wp_is_uuid($ref,4)) exit(1);
ow_reply(['instance'=>$ref?:null,'start'=>$from,'end'=>$until]);
