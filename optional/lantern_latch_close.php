<?php
// Instrument only this disposable shop's serialized manager edits. This hint can
// shorten an existing display, never start it, re-price it or renew a deadline.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || getcwd() !== getenv('OW_LAB') ||
    !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_-]+$~D',getcwd()) ||
    wp_get_environment_type() !== 'local' || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON ||
    get_current_user_id() || !isset(OFFERWATCH_TAG['route'])) exit(2);

(function () {
    $all = false;
    $targets = [];
    $broad = static function () use (&$all) { $all = true; };
    foreach (['woocommerce_after_shipping_zone_object_save','woocommerce_delete_shipping_zone',
        'woocommerce_delete_shipping_zone_method','woocommerce_shipping_zone_method_added',
        'woocommerce_shipping_zone_method_deleted','woocommerce_shipping_zone_method_status_toggled',
        'woocommerce_update_non_option_setting','woocommerce_update_product','woocommerce_product_set_stock_status',
        'woocommerce_product_set_stock','save_post_product','trashed_post','deleted_post'] as $hook) {
        add_action($hook,$broad,1,0);
    }
    foreach (['added_option','deleted_option'] as $hook) {
        add_action($hook, static function ($key) use ($broad) {
            if (str_starts_with($key,'woocommerce_')) $broad();
        },1,1);
    }
    add_action('updated_option',static function ($key,$old,$new) use (&$targets,$broad) {
        if (!str_starts_with($key,'woocommerce_')) return;
        if (!preg_match('/^woocommerce_flat_rate_([1-9][0-9]{0,11})_settings$/D',$key,$m) ||
            !is_array($old) || !is_array($new) || !isset($old['cost'],$new['cost']) ||
            !OfferWatch\Tag\won($old['cost']) || !OfferWatch\Tag\won($new['cost'])) {
            $broad();
            return;
        }
        unset($old['cost'],$new['cost']);
        if ($old !== $new) { $broad(); return; }
        $targets['flat_rate:'.$m[1]]=true;
    },1,3);
    add_action('offerwatch_tap_dirty',static function ($id) use (&$targets,&$all) {
        if ((int)$id !== 10 || !current_user_can('manage_woocommerce')) return;
        $signal=OfferWatch\Tag\tap_signal(10);
        if (!$signal) return;
        $methods=$all || !$targets || count($targets)>12 ? [] : array_keys($targets);
        sort($methods,SORT_STRING);
        $line=json_encode([$signal[0],$methods],JSON_THROW_ON_ERROR);
        $file=getenv('OW_LATCH_HINT');
        if (!preg_match('/^note-[0-9]{1,3}$/D',$file)) return;
        $h=fopen(getcwd().'/private/'.$file,'xb');
        if (!$h || fwrite($h,$line)!==strlen($line) || !fclose($h)) exit(2);
    },9,1);
})();
