<?php
// Observe a filtered update on the disposable shop only. Never start a delivery.
(static function () use ($role, $input) {
    $dir = getenv('OW_LAB');
    if (PHP_SAPI !== 'cli' || !$dir || !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_-]+$~D', $dir)
        || getcwd() !== $dir || !defined('ABSPATH') || ABSPATH !== "$dir/wordpress/"
        || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
        || WP_ENVIRONMENT_TYPE !== 'local' || WP_HOME !== 'http://offerwatch.invalid'
        || DB_HOST !== "localhost:$dir/store.sock") exit(1);
    $path = "$dir/knock.json";
    if ($role === 'knock_read') {
        if (!is_file($path)) exit(1);
        ow_reply(json_decode(file_get_contents($path),true,16,JSON_THROW_ON_ERROR));
    }
    if ($role !== 'agenda_store' || $input['job'] !== null) return;
    $dates = false;
    $updates = 0;
    add_action('woocommerce_product_object_updated_props', static function ($product,$fields) use (&$dates) {
        if ($product->get_id() === 11 && array_intersect($fields,['date_on_sale_from','date_on_sale_to'])) $dates = true;
    },10,2);
    add_action('woocommerce_update_product',static function ($id,$product) use (&$dates,&$updates) {
        if ($dates && $id === 11 && $product->get_sku() === 'LEAD-B'
            && current_user_can('manage_woocommerce')) $updates++;
    },99,2);
    add_action('shutdown',static function () use (&$updates, $path) {
        $out = json_encode(['at'=>(int)floor(microtime(true)*1000),'updates'=>$updates,
            'sku'=>$updates===1?'LEAD-B':null],JSON_THROW_ON_ERROR);
        if (file_put_contents($path,$out)!==strlen($out)) throw new RuntimeException('Local event log');
    },99);
})();
