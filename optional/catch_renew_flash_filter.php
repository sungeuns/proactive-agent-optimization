<?php
// Isolated experiment only. Read current seller terms once after a product save.
defined('ABSPATH') || exit;
if (PHP_SAPI !== 'cli' || OFFERWATCH_SWITCHBOARD_DIR !== '/tmp/change') return;
add_action('woocommerce_update_product', static function ($id) {
    static $queued = false;
    if ($id !== 10 || $queued) return;
    $queued = true;
    add_action('shutdown', static function () {
        global $wpdb;
        $before = $wpdb->num_queries;
        $start = hrtime(true);
        $page = OfferWatch_Renew_Bulletin::read(false)->get_data();
        $found = false;
        foreach ($page['items'] as $item) {
            if ($item[5]) $found = true;
        }
        file_put_contents('/tmp/eligible/cost', json_encode([
            (int)(microtime(true) * 1000), hrtime(true)-$start,
            $wpdb->num_queries-$before, $found
        ]) . "\n", FILE_APPEND);
        if ($found) {
            file_put_contents('/tmp/eligible/staged', '1');
            rename('/tmp/eligible/staged', '/tmp/eligible/tick');
        }
    }, PHP_INT_MAX);
}, 10, 1);
