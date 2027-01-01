<?php
// Pause the disposable stamp_one worker after WP startup, before the SKU arrives.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || !isset($role, $input)
    || $role !== 'stamp_one' || !defined('WP_HTTP_BLOCK_EXTERNAL')
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()
    || $_COOKIE || wp_get_environment_type() !== 'local') exit(1);
offerwatch_patch_guard();
$mode = $input['mode'] ?? null;
offerwatch_meter_check(array_keys($input) === ['mode']
    && in_array($mode, ['idle','reset','catalog','catalogReset'], true)
    && !wp_using_ext_object_cache());
if (in_array($mode, ['catalog','catalogReset'], true)) {
    // All eight public items, independently of the future requested SKU.
    foreach (array_slice(sparse_ids(), 34, 8, true) as $key=>$id) {
        $p = wc_get_product($id);
        offerwatch_meter_check($p && $p->get_sku() === $key && $p->get_price() !== ''
            && $p->is_in_stock() && (int)$p->get_shipping_class_id() >= 0);
        unset($p);
    }
    foreach (['04524','63122'] as $postcode) {
        $key = zone_methods($postcode)['flat_rate']->get_instance_option_key();
        offerwatch_meter_check(is_array(get_option($key)));
    }
}
fwrite(STDOUT, "ready\n");
fflush(STDOUT);
$input = json_decode(fgets(STDIN, 128), true, 4, JSON_THROW_ON_ERROR);
if (in_array($mode, ['reset','catalogReset'], true)) {
    offerwatch_meter_check(function_exists('wp_cache_flush_runtime')
        && function_exists('wp_cache_supports') && wp_cache_supports('flush_runtime')
        && !wp_using_ext_object_cache() && wp_cache_flush_runtime());
}
// The original stamp_one handler validates the second message and opens the cart.
