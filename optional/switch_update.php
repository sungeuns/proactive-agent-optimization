<?php
// Hard-coded synthetic edits in a private CLI fixture only.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || !isset($role,$input)
    || !function_exists('sparse_ids') || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
    || !in_array($role, ['switch_inline','switch_missed'], true)) exit(1);
offerwatch_patch_guard();
require_once dirname(__DIR__).'/tools/switch_update.php';
offerwatch_meter_check(array_keys($input) === ['edit','mode'] && in_array($input['edit'],
    ['move','other','rate','none'], true));
$edit = $input['edit'];
$silent = $role === 'switch_missed';
offerwatch_meter_check(!$silent || $edit === 'move');
$approved = sparse_ids();
$term = get_term_by('slug', 'ow-exempt', 'product_shipping_class');
offerwatch_meter_check($term && count(WC()->shipping()->get_shipping_classes()) === 1);
$class = $term->term_id;
$key = zone_methods('63122')['flat_rate']->get_instance_option_key();
$extra = 'class_cost_'.$class;
$flat = get_option($key);
offerwatch_meter_check($flat['no_class_cost'] === '301' && $flat[$extra] === ($edit === 'rate' ? '301' : '0'));
$members = wp_get_object_terms(array_values($approved), 'product_shipping_class', ['fields'=>'all_with_object_id']);
$initial = $edit === 'none' ? [$approved['X37'],$approved['X38']] : [$approved[$edit === 'rate' ? 'X38' : 'X37']];
offerwatch_meter_check(is_array($members) && count($members) === 1 && $members[0]->term_id === $class
    && in_array((int)$members[0]->object_id, $initial, true));
$save = static function() use ($approved,$edit,$silent,$class,$key,$extra,$flat) {
    if ($edit === 'none') return;
    if ($edit === 'rate') {
        $flat[$extra] = '0';
        offerwatch_meter_check(update_option($key, $flat) && get_option($key) === $flat);
    } else {
        $to = $edit === 'move' ? 'X38' : 'X39';
        foreach (['X37'=>0, $to=>$class] as $sku=>$target) {
            $id = $approved[$sku];
            $p = wc_get_product($id);
            offerwatch_meter_check($p && get_class($p) === 'WC_Product_Simple' && $p->get_sku() === $sku);
            if ($silent) {
                // Deliberately use WordPress taxonomy edits: these need not
                // invoke WooCommerce's product-save action.
                $saved = wp_set_object_terms($id, $target ? [$target] : [], 'product_shipping_class');
                offerwatch_meter_check(!is_wp_error($saved));
            } else {
                $p->set_shipping_class_id($target);
                offerwatch_meter_check($p->save() === $id);
            }
            offerwatch_meter_check(wp_get_object_terms($id, 'product_shipping_class', ['fields'=>'ids'])
                === ($target ? [$target] : []));
        }
    }
    WC_Cache_Helper::get_transient_version('shipping', true);
};
ow_reply(offerwatch_switch_after_edit($approved, $input['mode'], $save));
