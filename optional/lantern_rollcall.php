<?php
// Store owner of the disposable shop can change only the synthetic simple SKUs.
if (PHP_SAPI !== 'cli' || !in_array($role,['rollcall','lead_woo'],true) || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type() !== 'local' || get_option('active_plugins') !== ['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
if ($role==='lead_woo') {
    if ($input['op']!=='prepare') exit(1);
    $uid=wp_insert_user(['user_login'=>'lead-manager','role'=>'shop_manager','user_pass'=>bin2hex(random_bytes(24))]);
    if (is_wp_error($uid)) exit(1);
    update_option('woocommerce_coming_soon','no');
    ow_reply(['ok'=>true]);
}
$pid=$input['id'];
if (!is_int($pid) || $pid<10 || $pid>35) exit(1);
$manager=get_user_by('login','lead-manager');
if (!$manager || !user_can($manager,'manage_woocommerce')) exit(1);
wp_set_current_user($manager->ID);
$p=wc_get_product($pid);
if (!$p || sprintf('LOC%02d',$pid-9)!==$p->get_sku() || !$p->is_type('simple')) exit(1);
require_once __DIR__.'/woo/hooks.php';
if (null !== $input['job']) {
    $edge=$input['job'];
    if (!in_array($edge,['start','end'],true)) exit(1);
    [$id,$due]=ow_sale_job($pid,$edge);
    if ($due>time()) exit(1);
    $before=get_post_meta($pid,'_price',true);
    wp_set_current_user(0);
    $count=did_action('woocommerce_update_product');
    ActionScheduler::runner()->process_action($id,'Agenda test');
    if (ActionScheduler::store()->get_status($id)!==ActionScheduler_Store::STATUS_COMPLETE) exit(1);
    ow_reply(['edge'=>$edge,'due'=>$due,'saved'=>(int)get_post_meta($pid,'_price',true),
        'was'=>(int)$before,'updates'=>did_action('woocommerce_update_product')-$count]);
}
$start=$input['start'];
if (!is_int($start) || $start<=time() || $start>time()+180 || $pid<12) exit(1);
$p->set_sale_price($pid===12?'97501':'97500');
$p->set_date_on_sale_from($start);
$p->set_date_on_sale_to($start+3);
$p->save();
ow_reply(['jobs'=>[ow_sale_job($pid,'start')[1],ow_sale_job($pid,'end')[1]],
    'regular'=>(int)get_post_meta($pid,'_price',true)]);
