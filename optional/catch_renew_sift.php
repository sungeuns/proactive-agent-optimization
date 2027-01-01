<?php
// Isolated CLI lab. Measure one public read at shutdown, even on multi-product saves.
defined('ABSPATH') || exit;
if (PHP_SAPI !== 'cli' || OFFERWATCH_SWITCHBOARD_DIR !== '/tmp/change') return;
add_action('woocommerce_update_product', static function ($id) {
    static $queued = false;
    if ($queued || !in_array($id, OFFERWATCH_BULLETIN_IDS, true)) return;
    $queued = true;
    add_action('shutdown', static function () {
        global $wpdb;
        $q = $wpdb->num_queries;
        $begin = hrtime(true);
        $page = OfferWatch_Renew_Bulletin::read(false)->get_data();
        $cost = [intval(microtime(true)*1000), hrtime(true)-$begin, $wpdb->num_queries-$q];
        file_put_contents('/tmp/sift.log', json_encode([$cost, $page], JSON_THROW_ON_ERROR)."\n", FILE_APPEND | LOCK_EX);
    }, PHP_INT_MAX);
}, 10, 1);
