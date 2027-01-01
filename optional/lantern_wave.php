<?php
// Explicit publication of the second synthetic offer page in one local shop.
// The primary page and every guest cart retain their original policy.
(static function () {
    $dir = getenv('OW_LAB');
    if (!$dir || !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_\-]+$~D', $dir)
        || !defined('ABSPATH') || ABSPATH !== "$dir/wordpress/"
        || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL
        || WP_ENVIRONMENT_TYPE !== 'local' || WP_HOME !== 'http://offerwatch.invalid'
        || DB_HOST !== "localhost:$dir/store.sock") return;

    $option = 'ow_wave_publication';
    if (PHP_SAPI === 'cli') {
        if (getcwd() !== $dir || ($GLOBALS['role'] ?? null) !== 'versions'
            || !isset($GLOBALS['input']['wave'])) return;
        add_action('wp_loaded', static function () use ($option) {
            $request = $GLOBALS['input']['wave'];
            $now = static fn() => (int)floor(microtime(true) * 1000);
            $start = $now();
            if (get_current_user_id() !== 0 || !is_array($request)
                || array_keys($request) !== ['code','allowed']
                || !is_bool($request['allowed']) || !is_string($request['code']))
                throw new RuntimeException('Invalid lab decision');
            $grant = get_option('ow_blend_grant');
            $page = $grant['pages'][1] ?? null;
            if (!$page || get_post_field('post_name', $page) !== 'ow-copy'
                || $grant['identity']['code'] !== $request['code']
                || $grant['identity']['end'] <= time())
                throw new RuntimeException('Wrong coupon or page');
            $allowed = $request['allowed'];
            if ($allowed) update_option($option, $grant, false);
            else delete_option($option);
            if (get_option($option, false) !== ($allowed ? $grant : false))
                throw new RuntimeException('Bad approval readback');
            $finish = $now();
            $log = json_encode(compact('start','finish','page','allowed'), JSON_THROW_ON_ERROR);
            if (file_put_contents(getcwd().'/wave.json',$log) !== strlen($log))
                throw new RuntimeException('Missing receipt');
        }, 40);
        return;
    }
    if (PHP_SAPI !== 'cli-server' || ($_SERVER['REMOTE_ADDR'] ?? '') !== '127.0.0.1'
        || !getenv('OW_LAB_KEY') || !hash_equals(getenv('OW_LAB_KEY'), $_SERVER['HTTP_X_OW_LAB'] ?? '')) return;

    add_filter('rest_prepare_page', static function ($response, $post, $request) use ($option) {
        $permit = get_option($option, false);
        if (!$permit || $permit !== get_option('ow_blend_grant')
            || !($response instanceof WP_REST_Response) || !($post instanceof WP_Post)
            || $post->ID !== $permit['pages'][1] || $post->post_name !== 'ow-copy'
            || $response->get_status() !== 200 || $request->get_method() !== 'GET'
            || get_current_user_id() || !empty($_COOKIE) || isset($_SERVER['HTTP_ORIGIN'])
            || isset($_SERVER['HTTP_AUTHORIZATION']) || isset($_SERVER['HTTP_COOKIE'])
            || isset($_SERVER['HTTP_CART_TOKEN']) || isset($_SERVER['HTTP_NONCE'])
            || isset($_SERVER['HTTP_X_WP_NONCE'])) return $response;
        // Only the approved, live JSON rendered by the earlier fixture filter.
        // Its neutral failure paragraph does not satisfy this check.
        $data = $response->get_data();
        $html = $data['content']['rendered'] ?? '';
        $prefix = "<h2>공개 쿠폰 안내</h2>\n<pre>";
        if (!str_starts_with($html,$prefix) || !str_ends_with($html,"</pre>\n")) return $response;
        $obj = json_decode(substr($html,strlen($prefix),-7), true);
        if (!is_array($obj) || array_keys($obj) !== ['code','country','discount','end','items','limit','minimum','profile','scope','shipping']
            || $obj['code'] !== $permit['identity']['code'] || $obj['end'] !== $permit['identity']['end']
            || $obj['end'] <= time() || $obj['profile'] !== 'fixed-product-krw-v1'
            || $obj['country'] !== 'KR' || $obj['discount'] !== 5000 || $obj['shipping'] !== 0
            || $obj['minimum'] !== 2 || $obj['scope'] !== 'pool' || !in_array($obj['limit'],[0,2],true)
            || count($obj['items']) !== 20 || !array_is_list($obj['items'])) return $response;
        foreach ($obj['items'] as $n => $item) {
            if (!is_array($item) || !array_is_list($item) || count($item) !== 4
                || !is_bool($item[3]) || array_slice($item,0,3) !== $permit['identity']['items'][$n])
                return $response;
        }
        if (get_option($option, false) !== $permit) return $response;
        $response->header('X-OfferWatch-Public', 'wave-v1');
        $response->header('Cache-Control','public, max-age=5, must-revalidate');
        return $response;
    }, 21, 3);
})();
