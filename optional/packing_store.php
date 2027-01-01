<?php
// Included in the disposable CLI fixture only. The trial plugin merely observes this fee.
if ( PHP_SAPI !== 'cli' || ! defined( 'ABSPATH' ) || ! WP_HTTP_BLOCK_EXTERNAL ||
    ! DISABLE_WP_CRON || get_current_user_id() || wp_get_environment_type() !== 'local' ||
    get_option('active_plugins') !== ['woocommerce/woocommerce.php'] ) exit(1);

if ( 'packing_edit' === $role ) {
    require_once __DIR__.'/woo/patch.php';
    offerwatch_patch_guard();
    $owner = get_user_by('login','lead-manager');
    if (!$owner || !user_can($owner,'manage_woocommerce')) exit(1);
    wp_set_current_user($owner->ID);
    $fees = $input['fees'];
    if (!is_array($fees) || !array_is_list($fees) || count($fees)!==3) exit(1);
    foreach ($fees as $value) if (!in_array($value,[0,1,2200],true)) exit(1);
    update_option('ow_lab_packing',$fees);
    ow_reply(get_option('ow_lab_packing'));
}
require __DIR__.'/select_fees.php';
