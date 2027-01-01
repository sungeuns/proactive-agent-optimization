<?php
// GPL-2.0-or-later. A second anonymous read inside one disposable CLI request.
// The host must recheck permission before calling and again before displaying.
namespace OfferWatch\Lantern\Trial;

function reread(string $previous, string $next): ?array {
    static $done = false;
    if ($done || PHP_SAPI !== 'cli' || !defined('ABSPATH') || !defined('DB_HOST')
        || ABSPATH !== getenv('OW_LAB').'/wordpress/' || DB_HOST !== 'localhost:'.getenv('OW_LAB').'/store.sock'
        || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
        || !function_exists('OfferWatch\\Lantern\\enabled') || !\OfferWatch\Lantern\enabled()
        || !defined('OFFERWATCH_TIMING') || (OFFERWATCH_TIMING['last'] ?? null) !== true
        || !did_action('rest_api_init') || !empty($_COOKIE) || get_current_user_id()
        || $_GET !== ['offerwatch_check' => $previous] || $next === $previous
        || !preg_match('/^[a-f0-9]{32}$/D', $next) || !preg_match('/^[a-f0-9]{32}$/D', $previous)
        || wp_using_ext_object_cache() || !wp_cache_supports('flush_runtime')) {
        return null;
    }
    $done = true;
    if (!wp_cache_flush_runtime()) return null;
    $old = [$_GET, $_REQUEST, $_SERVER['QUERY_STRING'], $_SERVER['REQUEST_URI']];
    try {
        $_REQUEST = $_GET = ['offerwatch_check' => $next];
        $_SERVER['QUERY_STRING'] = 'offerwatch_check='.$next;
        $_SERVER['REQUEST_URI'] = '/wp-json'.\OfferWatch\Lantern\ROUTE.'?'.$_SERVER['QUERY_STRING'];
        $request = new \WP_REST_Request('GET', \OfferWatch\Lantern\ROUTE);
        $request->set_query_params($_GET);
        $r = rest_do_request($request);
        $headers = $r->get_headers();
        if ($r->get_status() !== 200 || ($headers['Cache-Control'] ?? null) !== 'private, no-store'
            || ($r->get_data()['check'] ?? null) !== $next || empty($headers['X-OfferWatch-Timing'])) return null;
        return ['body' => $r->get_data(), 'header' => $headers['X-OfferWatch-Timing']];
    } finally {
        [$_GET, $_REQUEST, $_SERVER['QUERY_STRING'], $_SERVER['REQUEST_URI']] = $old;
    }
}
