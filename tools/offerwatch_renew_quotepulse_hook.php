<?php
/**
 * Plugin Name: OfferWatch QuotePulse local observer (lab)
 * Description: Mark local guest quotes dirty. No price, storage, requests or delivery.
 * Version: 0.1
 */
defined('ABSPATH') || exit;

// A signal only requests a new calculation. Do not send any customer or rule arguments.
foreach ([
    'advanced_woo_discount_rules_after_save_rule' => 'rule',
    'advanced_woo_discount_rules_after_delete_rule' => 'rule',
    'advanced_woo_discount_rules_after_delete_rules' => 'rule',
    'woocommerce_update_product' => 'product',
    'woocommerce_update_product_variation' => 'product',
] as $quotepulse_hook => $quotepulse_kind) {
    add_action($quotepulse_hook, static function () use ($quotepulse_kind) {
        do_action('offerwatch_quotepulse_dirty', $quotepulse_kind);
    }, 10, 0);
}
unset($quotepulse_hook, $quotepulse_kind);
