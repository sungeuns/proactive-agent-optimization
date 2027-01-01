<?php
/**
 * Experimental local helper for an operator's own CLI edit. No listener is
 * installed at import. The hooks are hints for this one request only.
 * Outside writes, unobserved hooks and failed edits require a fresh full read.
 */
if (PHP_SAPI !== 'cli' || !defined('ABSPATH')) exit(1);
(static function () {
    require_once __DIR__.'/switch.php';
})();

// Only applies to an already vetted, still-valid sale. Neither the price,
// stock nor the expiry of that sale is refreshed by this projection.
function offerwatch_switch_terms(array $approved): array {
    offerwatch_meter_ids(array_values($approved));
    offerwatch_meter_store();
    foreach (['woocommerce_get_zone_criteria', 'woocommerce_shipping_zone_shipping_methods',
        'woocommerce_shipping_zone_get_zone_locations', 'woocommerce_shipping_zone_get_zone_order',
        'woocommerce_get_shipping_classes', 'woocommerce_product_get_shipping_class_id',
        'woocommerce_flat_rate_shipping_add_rate','woocommerce_shipping_flat_rate_instance_option',
        'woocommerce_shipping_free_shipping_instance_option'] as $hook) offerwatch_meter_check(!has_filter($hook));
    $classes = WC()->shipping()->get_shipping_classes();
    offerwatch_meter_check(count($classes) === 1 && $classes[0] instanceof WP_Term
        && $classes[0]->taxonomy === 'product_shipping_class' && $classes[0]->term_id > 0);
    $class = $classes[0];
    $zones = offerwatch_switch_zones($class);
    $terms = wp_get_object_terms(array_values($approved), 'product_shipping_class',
        ['fields'=>'all_with_object_id']);
    offerwatch_meter_check(is_array($terms));
    $members = [];
    foreach ($terms as $term) {
        offerwatch_meter_check($term->term_id === $class->term_id && !isset($members[$term->object_id]));
        $members[$term->object_id] = true;
    }
    $items = [];
    foreach ($approved as $sku=>$id) {
        $p = wc_get_product($id);
        $has = isset($members[$id]);
        offerwatch_meter_check($p && get_class($p) === 'WC_Product_Simple' && $p->get_sku() === (string)$sku
            && $p->get_status() === 'publish' && $p->get_catalog_visibility() === 'visible'
            && get_post_field('post_password', $id, 'raw') === '' && $p->needs_shipping()
            && !$p->is_virtual() && !$p->is_downloadable() && !$p->has_options()
            && $p->get_tax_status() === 'none' && $p->get_backorders() === 'no'
            && (int)$p->get_shipping_class_id() === ($has ? $class->term_id : 0)
            && $p->get_shipping_class() === ($has ? $class->slug : ''));
        $items[] = [(string)$sku, $has];
    }
    return compact('items', 'zones');
}

/**
 * $approved is the private SKU => product ID mapping in ascending ID order.
 * $save is a trusted synchronous operation which must throw if it fails.
 * Only use terms for edits confined to the class split or a flat-rate fee.
 * The caller must retain the original price timestamp and hard deadline.
 */
function offerwatch_switch_after_edit(array $approved, string $mode, callable $save): array {
    offerwatch_meter_check(in_array($mode, ['full','terms'], true));
    $ids = array_values($approved);
    offerwatch_meter_ids($ids);
    offerwatch_meter_store();
    $watched = [];
    foreach ($approved as $sku=>$id) {
        $key = strtolower((string)$sku);
        offerwatch_meter_check(preg_match('/^[a-z0-9][a-z0-9._-]{0,49}$/D', $key) && !isset($watched[$key]));
        $watched[$key] = true;
    }
    $keys = [];
    foreach (WC_Shipping_Zones::get_zones() as $zone) {
        foreach ($zone['shipping_methods'] as $m) {
            if (get_class($m) === 'WC_Shipping_Flat_Rate' && $m->enabled === 'yes') {
                $keys[$m->get_instance_option_key()] = true;
            }
        }
    }
    offerwatch_meter_check(count($keys) === 2);
    $events = [];
    $product = static function ($id) use (&$events, $ids) {
        if (in_array($id, $ids, true)) $events[] = 'woocommerce_update_product';
    };
    $option = static function ($name) use (&$events, $keys) {
        if (isset($keys[$name])) $events[] = 'updated_option';
    };
    add_action('woocommerce_update_product', $product, 10, 1);
    add_action('updated_option', $option, 10, 1);
    try {
        $save();
        $savedAt = (int)floor(microtime(true)*1000);
    } finally {
        remove_action('woocommerce_update_product', $product, 10);
        remove_action('updated_option', $option, 10);
    }
    // In particular, do not publish while the first of two products has
    // been saved. No notification carries no claim about the current store.
    if (!$events) return ['events'=>[], 'readMs'=>0, 'savedAt'=>$savedAt, 'data'=>null];
    $start = hrtime(true);
    try {
        $data = $mode === 'full' ? offerwatch_switch_read($ids) : offerwatch_switch_terms($approved);
        offerwatch_meter_check(array_column($data['items'], 0) === array_map('strval', array_keys($approved)));
    } catch (Throwable $error) {
        // A completed write and an unverified read are distinct outcomes.
        $data = null;
    }
    $readMs = (int)ceil((hrtime(true) - $start) / 1000000);
    $result = compact('events','readMs','savedAt','data');
    if ($data === null) $result['readFailed'] = true;
    return $result;
}
