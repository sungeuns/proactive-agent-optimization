<?php
/** Read only the two public shipping settings of the disposable single-zone fixture. */
require_once __DIR__ . '/patch.php';
offerwatch_patch_guard();

function ow_terms_signal(): array {
    $ids = get_option('ow_methods');
    foreach (['free_shipping', 'flat_rate'] as $name) {
        if (!is_int($ids[$name] ?? null) || $ids[$name] < 1) {
            throw new RuntimeException('Missing lab method');
        }
    }
    $free = get_option('woocommerce_free_shipping_'.$ids['free_shipping'].'_settings');
    $flat = get_option('woocommerce_flat_rate_'.$ids['flat_rate'].'_settings');
    if (($free['requires'] ?? null) !== 'min_amount' || ($flat['tax_status'] ?? null) !== 'none'
        || ($flat['type'] ?? null) !== 'order'
        || !in_array($free['ignore_discounts'] ?? null, ['yes', 'no'], true)) {
        throw new RuntimeException('Unexpected lab shipping policy');
    }
    $amount = static function ($value): int {
        if (!is_string($value) || !preg_match('/^(0|[1-9][0-9]{0,8})(?:\.0+)?$/D', $value)) {
            throw new RuntimeException('Expected a whole KRW test amount');
        }
        return (int) $value;
    };
    return [
        'minimum' => $amount($free['min_amount'] ?? null),
        'before_coupon' => $free['ignore_discounts'] === 'yes',
        'fee' => $amount($flat['cost'] ?? null),
    ];
}
