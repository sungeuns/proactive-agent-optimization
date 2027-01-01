<?php
// Only the disposable CLI bootstrap loads this, after tray_store's exact helpers.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || !function_exists('tray_read')) exit(1);
offerwatch_patch_guard();
global $wpdb;
if ($role === 'tray_warm_audit' && !$input) {
    $rows = $wpdb->get_var("SELECT COUNT(*) FROM {$wpdb->prefix}woocommerce_sessions");
    tray_check(is_numeric($rows));
    ow_reply(['sessions'=>(int)$rows]);
}
tray_check($role === 'tray_warm' && array_keys($input) === ['reverse'] && is_bool($input['reverse']));
$skus = tray_catalog();
if ($input['reverse']) $skus = array_reverse($skus);
$seen = [];
add_action('woocommerce_add_to_cart', static function() use (&$seen) {
    $session = WC()->session->get_customer_id();
    tray_check(!get_current_user_id() && $session && !isset($seen[$session]));
    $seen[$session] = true;
}, PHP_INT_MAX, 0);

function warm_measure(array $skus, int $width, ?array $baseline): array {
    global $wpdb, $seen;
    $groups = array_chunk($skus, $width);
    $before = count($seen);
    $count = $wpdb->num_queries;
    $start = hrtime(true);
    $answers = [];
    foreach ($groups as $batch) $answers[] = tray_read($batch);
    $elapsed = hrtime(true) - $start;
    $queries = $wpdb->num_queries - $count;
    $rows = array_merge(...array_column($answers, 'rows'));
    tray_check($queries === array_sum(array_column($answers,'queries')));
    tray_check(array_sum(array_column($answers,'guests')) === 25 && count($seen) === $before + 25);
    tray_check(count($rows) === 25 && ($baseline === null || $rows === $baseline));
    tray_check(!WC()->cart->get_cart() && !WC()->session->get('cart')
        && !WC()->cart->get_fees() && !WC()->shipping()->get_packages());
    $result = ['width'=>$width, 'calls'=>count($groups), 'ns'=>$elapsed, 'sql'=>$queries];
    if ($baseline === null) $result['rows'] = $rows;
    return $result;
}

$preload = warm_measure($skus,25,null);
$trials = [];
foreach ([[1,5,25],[25,5,1],[5,25,1],[1,25,5],[25,1,5],[5,1,25]] as $permutation) {
    $group = [];
    foreach ($permutation as $width) $group[] = warm_measure($skus,$width,$preload['rows']);
    $trials[] = $group;
}
ow_reply(['preload'=>$preload,'trials'=>$trials,'uniqueGuests'=>count($seen)]);
