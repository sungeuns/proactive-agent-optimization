<?php
// Read the local guest cart through Woo's Store API. Never render or log its token.
if (PHP_SAPI !== 'cli' || $role !== 'sprint_woo' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type() !== 'local' || get_option('active_plugins') !== ['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
if (($input['op'] ?? '') === 'invalidate') {
    $manager = get_user_by('login', 'lead-manager');
    if (!$manager || !user_can($manager, 'manage_woocommerce')) exit(1);
    WC_Cache_Helper::get_transient_version('shipping', true);
    ow_reply(['invalidated'=>true]);
}
if ($_SERVER['REQUEST_METHOD'] !== 'GET' || $_SERVER['REQUEST_URI'] !== '/wp-json/wc/store/v1/cart' ||
    !is_string($input['token']) || !$input['token'] || $_SERVER['HTTP_CART_TOKEN'] !== $input['token']) exit(1);
$request = new WP_REST_Request('GET', '/wc/store/v1/cart');
$request->set_header('Cart-Token', $input['token']);
$reply = rest_do_request($request);
if (get_current_user_id()) exit(1);
ow_reply([$reply->get_status(), $reply->get_headers()['Cart-Token'] ?? null,
          rest_get_server()->response_to_data($reply, false)]);
