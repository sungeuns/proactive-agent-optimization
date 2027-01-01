<?php
/**
 * Plugin Name: OfferWatch NowFeed local refresh observer
 * Description: Request a local recheck once at shutdown in a Flycart 2.6.18 development shop. No publication or transport.
 * Version: 0.1
 */
defined('ABSPATH') || exit;

(static function () {
    if (!function_exists('wp_get_environment_type') || wp_get_environment_type() !== 'local') {
        return;
    }
    // Check at signal time: the discount plugin may load after this observer.
    $supported = static function () {
        return wp_get_environment_type() === 'local' &&
            defined('WDR_VERSION') && WDR_VERSION === '2.6.18';
    };
    $pending = false;
    $sent = false;
    $mark = static function () use (&$pending, $supported) {
        if ($supported()) $pending = true;
    };
    // Work with or without the earlier QuotePulse observer.
    foreach ([
        'offerwatch_quotepulse_dirty',
        'advanced_woo_discount_rules_after_save_rule',
        'advanced_woo_discount_rules_after_delete_rule',
        'advanced_woo_discount_rules_after_delete_rules',
        'woocommerce_update_product',
        'woocommerce_update_product_variation',
    ] as $hook) {
        add_action($hook, $mark, 10, 0);
    }
    // Flycart sends its JSON and exits inside its priority-10 AJAX handler.
    // This request may fail or make no change. Never treat it as confirmation.
    add_action('wp_ajax_wdr_ajax', static function () use ($mark) {
        if (current_user_can('manage_woocommerce') && in_array($_POST['method'] ?? '', [
            'save_rule', 'manage_status', 'bulk_action', 'delete_rule',
            'duplicate_rule', 'update_priority_order',
        ], true)) {
            $mark();
        }
    }, 1, 0);
    add_action('shutdown', static function () use (&$pending, &$sent, $supported) {
        if ($pending && !$sent && $supported()) {
            $sent = true;
            do_action('offerwatch_nowfeed_refresh');
        }
    }, -100, 0);
})();
