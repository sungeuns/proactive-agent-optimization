<?php
/** Ephemeral observer installed only inside the disposable WooCommerce fixture. */
if (!defined('ABSPATH') || !in_array(PHP_SAPI,['cli','cli-server'],true)
    || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
    || wp_get_environment_type()!=='local' || is_multisite()) return;

(static function () {
    $root=getenv('OW_LAB');
    if (!$root || !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_-]+$~D',$root)
        || ABSPATH!==$root.'/wordpress/' || DB_HOST!=="localhost:$root/store.sock"
        || WP_HOME!=='http://offerwatch.invalid' || is_file(ABSPATH.'wp-config.php')) return;
    $folder=$root.'/beacon';
    // Setup and worker warm-up precede enrollment.
    if (!is_dir($folder)) return;
    $bump=static function (string $field) use ($folder) {
        $path=$folder.'/state.json';
        $lock=fopen($folder.'/writer.lock','r+');
        if (!$lock || !flock($lock,LOCK_EX)) throw new RuntimeException('Beacon lock failed');
        $temp=$folder.'/.'.bin2hex(random_bytes(12));
        try {
            $value=json_decode(file_get_contents($path),true,4,JSON_THROW_ON_ERROR);
            if (array_keys($value)!==['product','shipping']) throw new RuntimeException('Unexpected counters');
            foreach ($value as $n) {
                if (!is_int($n) || $n<0 || $n>=PHP_INT_MAX) throw new RuntimeException('Invalid counter');
            }
            ++$value[$field];
            $bytes=json_encode($value,JSON_THROW_ON_ERROR);
            $stream=fopen($temp,'xb');
            if (!$stream) throw new RuntimeException('Beacon creation failed');
            try {
                if (!chmod($temp,0600) || fwrite($stream,$bytes)!==strlen($bytes) || !fflush($stream)) {
                    throw new RuntimeException('Beacon write failed');
                }
            } finally {
                fclose($stream);
            }
            if (!rename($temp,$path)) throw new RuntimeException('Beacon replacement failed');
        } finally {
            if (is_file($temp)) unlink($temp);
            fclose($lock);
        }
    };
    add_action('woocommerce_update_product',static function ($id) use ($bump) {
        if ($id===11) $bump('product');
    },100);
    $shipping=static function ($option) use ($bump) {
        if (!preg_match('/^woocommerce_(flat_rate|free_shipping)_([0-9]+)_settings$/D',$option,$parts)) return;
        $ids=get_option('ow_methods');
        if (($ids[$parts[1]]??null)===(int)$parts[2]) $bump('shipping');
    };
    foreach (['added_option','updated_option','deleted_option'] as $action) {
        add_action($action,$shipping,100);
    }
})();
