<?php
// Store owner of the disposable shop can change only the synthetic simple SKU.
if (PHP_SAPI !== 'cli' || $role !== 'agenda_store' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type() !== 'local' || get_option('active_plugins') !== ['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
$manager=get_user_by('login','lead-manager');
if (!$manager || !user_can($manager,'manage_woocommerce')) exit(1);
wp_set_current_user($manager->ID);
$p=wc_get_product(11);
if (!$p || 'LEAD-B'!==$p->get_sku() || !$p->is_type('simple')) exit(1);
require_once __DIR__.'/woo/hooks.php';
if (null !== $input['job']) {
    $edge=$input['job'];
    if (!in_array($edge,['start','end'],true)) exit(1);
    [$id,$due]=ow_sale_job(11,$edge);
    if ($due>time()) exit(1);
    $before=get_post_meta(11,'_price',true);
    wp_set_current_user(0);
    $signals=[];
    add_action('offerwatch_agenda_active', static function($notice) use (&$signals){ $signals[]=$notice; });
    $count=did_action('woocommerce_update_product');
    ActionScheduler::runner()->process_action($id,'Agenda test');
    if (ActionScheduler::store()->get_status($id)!==ActionScheduler_Store::STATUS_COMPLETE) exit(1);
    ow_reply(['edge'=>$edge,'due'=>$due,'saved'=>(int)get_post_meta(11,'_price',true),
        'signals'=>$signals,'was'=>(int)$before,'updates'=>did_action('woocommerce_update_product')-$count]);
}
$from=$input['start'];
$until=$input['end'];
if (($from===null)!==($until===null)) exit(1);
if ($from!==null && (!is_int($from) || !is_int($until) ||
    abs(time()-$from)>240 || $from<=time() || $until<=time() || $until-time()>240)) exit(1);
update_option('woocommerce_coming_soon','no');
$unit=$input['unit'];
if (!in_array($unit, [97500,97501,98500,99000,100000],true)) exit(1);
$p->set_sale_price($from===null ? '' : (string)$unit);
$p->set_date_on_sale_from($from);
$p->set_date_on_sale_to($until);
$p->save();
$jobs=[];
if ($from!==null) {
    foreach (['start','end'] as $edge) $jobs[] = ow_sale_job(11,$edge)[1];
}
ow_reply(['jobs'=>$jobs,'regular'=>(int)get_post_meta(11,'_price',true)]);
