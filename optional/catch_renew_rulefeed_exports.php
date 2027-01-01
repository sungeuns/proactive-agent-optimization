<?php
// Disposable fixture loaded by catch_renew_quotepulse_plugin.shop only.
if (PHP_SAPI !== 'cli' || !defined('WP_CLI') || !WP_CLI ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || !getenv('OW_LAB') ||
    DB_HOST !== 'localhost:'.getenv('OW_LAB').'/store.sock' ||
    WP_HOME !== 'http://offerwatch.invalid' || wp_get_environment_type() !== 'local') {
    exit(2);
}
if ($role === 'seed') {
    require __DIR__.'/catch_renew_quotepulse_plugin.php';
    return;
}
if (WDR_VERSION !== '2.6.18' || date_default_timezone_get() !== 'UTC' ||
    wp_timezone_string() !== 'Asia/Seoul' || get_current_user_id()) {
    exit(3);
}
wp_set_current_user(1);
require_once ABSPATH.'wp-admin/includes/admin.php';
set_current_screen('dashboard');
if (!is_admin() || !current_user_can('manage_woocommerce')) {
    exit(4);
}
$q = wc_get_product_id_by_sku('OW-Q');
$s = wc_get_product_id_by_sku('OW-S');
if (!$q || !$s || $q === $s) exit(5);
if ($role === 'context') {
    echo json_encode([
        'product' => $q,
        'other' => $s,
        'offset' => (int)get_option('gmt_offset') * 3600,
        'zone' => wp_timezone_string(),
        'versions' => [get_bloginfo('version'), WC_VERSION, WDR_VERSION, PHP_VERSION],
    ], JSON_THROW_ON_ERROR);
    return;
}
if ($role === 'export') {
    $_POST = ['wdr-export' => '1', 'security' => wp_create_nonce('awdr_export_rules')];
    // The exporter ends the inner buffer, writes its CSV and exits. The outer
    // buffer transports those exact bytes as a JSON string through the lab.
    ob_start(static fn($csv) => json_encode($csv, JSON_THROW_ON_ERROR));
    ob_start();
    (new \Wdr\App\Controllers\ManageDiscount())->awdrExportCsv();
    exit(6);
}
if ($role === 'save') {
    // String-valued form submitted directly to the installed AJAX dispatcher.
    $form = [
        'method' => 'save_rule',
        'awdr_nonce' => wp_create_nonce('wdr_ajax_save_rule'),
        'title' => '두 개, "오전" 할인',
        'enabled' => '1',
        'exclusive' => '0',
        'usage_limits' => '0',
        'discount_type' => 'wdr_bulk_discount',
        'filters' => [['type' => 'products', 'method' => 'in_list', 'value' => [(string)$q]]],
        'additional' => ['condition_relationship' => 'and'],
        'bulk_adjustments' => [
            'operator' => 'product',
            'ranges' => [[
                'from' => '2', 'to' => '2', 'type' => 'percentage',
                'value' => '10', 'label' => '',
            ]],
        ],
        'date_from' => wp_date('Y-m-d H:i', $params),
        'date_to' => wp_date('Y-m-d H:i', $params + 600),
    ];
    $_POST = $_REQUEST = wp_slash($form);
    (new \Wdr\App\Controllers\Admin\WDRAjax())->wdr_ajax_requests();
    exit(7);
}
if ($role === 'disable' || $role === 'delete') {
    $_POST = $_REQUEST = [
        'method' => 'bulk_action',
        'awdr_nonce' => wp_create_nonce('awdr_ajax_rule_bulk_actions'),
        'saved_rules' => [(string)$params],
        'wdr_bulk_action' => $role,
    ];
    (new \Wdr\App\Controllers\Admin\WDRAjax())->wdr_ajax_requests();
    exit(8);
}
if ($role !== 'batch') exit(9);
// Remaining synthetic inputs go through the same Rule helper used by the
// admin save handler. They are not separate submissions of the form.
$ids = [];
foreach ($params as [$id, $edit, $start, $other, $qty, $pct, $condition]) {
    $form = new \Wdr\App\Helpers\RuleForm();
    $form->title = 'Local window '.$id;
    $form->enabled = 1;
    $form->discount_type = 'wdr_bulk_discount';
    $form->edit_rule = $edit ? $id : 0;
    $form->setFilter('products', 'in_list', [$other ? $s : $q]);
    $form->setCumulativeOption('product');
    $form->setBulkRange($qty, $qty, $pct, 'percentage', '');
    if ($start !== null) {
        $form->date_from = wp_date('Y-m-d H:i', $start);
        $form->date_to = wp_date('Y-m-d H:i', $start + 600);
    }
    if ($condition) {
        $form->setConditions('cart_subtotal', [
            'operator' => 'greater_than_or_equal',
            'value' => 350000,
            'calculate_from' => 'from_cart',
        ]);
    }
    $number = (new \Wdr\App\Helpers\Rule())->save($form->getForm());
    if (!is_numeric($number) || (int)$number !== $id) exit(10);
    $ids[] = $id;
}
echo json_encode($ids, JSON_THROW_ON_ERROR);
