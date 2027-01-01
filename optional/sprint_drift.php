<?php
// Separate temporary test-shop controls. No route or hook is installed in a live site.
if (!defined('ABSPATH') || !defined('WC_ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || get_current_user_id() || wp_get_environment_type()!=='local' ||
    ABSPATH !== getenv('OW_LAB').'/wordpress/' || DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock' ||
    get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
if (PHP_SAPI==='cli-server') {
    if ($_SERVER['REMOTE_ADDR']!=='127.0.0.1' || !getenv('OW_LAB_KEY') ||
        !hash_equals(getenv('OW_LAB_KEY'),$_SERVER['HTTP_X_OW_LAB']??'') ||
        !in_array($path,['cart','cart/update-customer','cart/add-item'],true)) exit(1);
    if (getenv('OW_DRIFT_GUARD')==='yes') {
        require_once __DIR__.'/../woocommerce/offerwatch-sprint/offerwatch-sprint.php';
    }
    if (is_file(getenv('OW_LAB').'/lead-fee.flag')) {
        add_action('woocommerce_cart_calculate_fees',static function($cart){
            $cart->add_fee('Synthetic packing',2200,false);
        });
    }
    add_filter('rest_post_dispatch',static function($result) {
        $result->header('X-Lab-Rate-Calls',(string)did_filter('woocommerce_package_rates'));
        return $result;
    },999);
    return;
}
if (PHP_SAPI!=='cli' || ($role??'')!=='sprint_drift') exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
$manager=get_user_by('login','lead-manager');
if (!$manager) exit(1);
wp_set_current_user($manager->ID);
if (!current_user_can('manage_woocommerce')) exit(1);
$ids=get_option('ow_methods');
$flat='woocommerce_flat_rate_'.$ids['flat_rate'].'_settings';
$free='woocommerce_free_shipping_'.$ids['free_shipping'].'_settings';
$op=$input['op'];
$before=WC_Cache_Helper::get_transient_version('shipping');
switch($op) {
    case 'option-up':
    case 'option-down':
        $settings=get_option($flat);
        $settings['cost']=$op==='option-up'?'4000':'2500';
        update_option($flat,$settings);
        break;
    case 'option-free':
    case 'option-paid':
        $settings=get_option($free);
        $settings['min_amount']=$op==='option-paid'?'100000':'97500';
        update_option($free,$settings);
        break;
    case 'invalidate':
        WC_Cache_Helper::get_transient_version('shipping',true);
        break;
    case 'inspect':
        break;
    default: exit(1);
}
$after=WC_Cache_Helper::get_transient_version('shipping');
ow_reply(['version'=>$after,'changed'=>$before!==$after,
    'cost'=>(int)get_option($flat)['cost'],'minimum'=>(int)get_option($free)['min_amount']]);
