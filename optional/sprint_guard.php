<?php
if (PHP_SAPI !== 'cli' || $role !== 'sprint_woo' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type() !== 'local' || get_option('active_plugins') !== ['woocommerce/woocommerce.php'] ||
    $_SERVER['REQUEST_METHOD'] !== 'GET' || $_SERVER['REQUEST_URI'] !== '/wp-json/wc/store/v1/cart' ||
    !is_string($input['token']) || !$input['token'] || $_SERVER['HTTP_CART_TOKEN'] !== $input['token']) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
require_once __DIR__.'/../woocommerce/offerwatch-sprint/offerwatch-sprint.php';
$seen = 0;
add_filter('woocommerce_package_rates', static function($rates) use (&$seen) {
    ++$seen;
    return $rates;
});
$request = new WP_REST_Request('GET', '/wc/store/v1/cart');
$request->set_header('Cart-Token', $input['token']);
if ($input['challenge'] !== '') $request->set_header('X-OfferWatch-Check',$input['challenge']);
$res = rest_do_request($request);
if (get_current_user_id()) exit(1);
$headers=$res->get_headers();
ow_reply([$res->get_status(),$headers['Cart-Token']??null,
          rest_get_server()->response_to_data($res,false),$headers['X-OfferWatch-Rates']??null,$seen]);
