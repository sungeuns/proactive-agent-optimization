<?php
// Only loaded for CLI fixture changes. Never participate in an HTTP request.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || getcwd() !== getenv('OW_LAB') || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL
    || WP_HOME !== 'http://offerwatch.invalid' || DB_HOST !== 'localhost:'.getcwd().'/store.sock'
    || ($GLOBALS['role'] ?? null) !== 'versions' || !isset($GLOBALS['input']['stage'])) return;
add_action('wp_loaded', static function () {
    if (get_current_user_id() !== 0) throw new RuntimeException('Expected guest');
    $op = $GLOBALS['input']['stage'];
    if ($op === 'init') {
        update_option('woocommerce_feature_ucp_enabled','yes');
    }
    $c = new WC_Coupon(wc_get_coupon_id_by_code('save10'));
    if (!$c->get_id() || $c->get_amount()!=10000 || $c->get_code()!=='save10') throw new RuntimeException('Expected fixture');
    $store = $c->get_data_store();
    if ($op === 'hold') {
        $key = $store->check_and_hold_coupon($c);
        if (!is_string($key) || !str_starts_with($key,'_coupon_held_') || !add_option('ow_trial_hold',$key)
            || (int)$store->get_tentative_usage_count($c->get_id()) !== 1) throw new RuntimeException('Expected hold');
    } elseif ($op === 'release') {
        $key = get_option('ow_trial_hold');
        if (!is_string($key) || !str_starts_with($key,'_coupon_held_') || !delete_post_meta($c->get_id(),$key)
            || !delete_option('ow_trial_hold') || (int)$store->get_tentative_usage_count($c->get_id()) !== 0)
            throw new RuntimeException('Release failed');
    } elseif (in_array($op,['init','spent','available','expire','resume','minimum','restore'],true)) {
        $c->set_usage_limit(1);
        $c->set_usage_count($op==='spent'?1:0);
        $c->set_date_expires($op==='expire'?time()-3600:time()+3600);
        $c->set_minimum_amount($op==='minimum'?104201:0);
        $c->save();
    } else throw new RuntimeException('Unknown stage');
});
