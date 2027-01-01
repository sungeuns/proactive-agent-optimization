<?php
// Included by the one-use CLI bootstrap before wp-settings. No web route or public install.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/' ||
    $role !== 'cutoff_woo' || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON ||
    WP_ENVIRONMENT_TYPE !== 'local' || WP_HOME !== 'http://offerwatch.invalid') exit(1);

function cut_ms(): int { return (int) floor(microtime(true) * 1000); }
function cut_wait(callable $ready): void {
    $deadline = cut_ms() + 12000;
    while (!$ready()) {
        if (cut_ms() >= $deadline) throw new RuntimeException('Local barrier timed out');
        usleep(3000);
    }
}
function cut_table(): array {
    global $wpdb;
    $before = $wpdb->num_queries;
    $begin = hrtime(true);
    $rows = $wpdb->get_results("SELECT meta_key,meta_value FROM {$wpdb->postmeta} WHERE post_id=11 AND meta_key IN
        ('_sale_price','_sale_price_dates_from','_sale_price_dates_to','_offerwatch_window_instance')", ARRAY_A);
    $elapsed = hrtime(true) - $begin;
    $pairs = array_column($rows,'meta_value','meta_key');
    if (count($pairs) !== count($rows) || $wpdb->num_queries !== $before + 1) exit(1);
    return ['ms'=>cut_ms(),'us'=>(int)($elapsed/1000),'price'=>(int)($pairs['_sale_price'] ?? 0),
        'from'=>(int)($pairs['_sale_price_dates_from'] ?? 0),'until'=>(int)($pairs['_sale_price_dates_to'] ?? 0),
        'instance'=>$pairs['_offerwatch_window_instance'] ?? null];
}

define('OFFERWATCH_WINDOW', [11 => 'lamp']);
$cut = [];
$barrier = null;
$dir = getenv('OW_LAB');
if ($input['op'] === 'cart') {
    $route = $input['route'];
    if (!in_array($route, ['cart','cart/update-customer','cart/add-item'], true)) exit(1);
    $_SERVER['REQUEST_METHOD'] = $route === 'cart' ? 'GET' : 'POST';
    $_SERVER['REQUEST_URI'] = '/wp-json/wc/store/v1/'.$route;
    if (isset($input['key'])) $_SERVER['HTTP_CART_TOKEN'] = $input['key'];
    $_SERVER['HTTP_X_OFFERWATCH_CHECK'] = $input['nonce'];
}

$GLOBALS['wp_filter']['muplugins_loaded'][1][] = [
    'function'=>static function() use ($input,&$cut,&$barrier,$dir) {
        require __DIR__.'/../woocommerce/offerwatch-window/offerwatch-window.php';
        require __DIR__.'/../woocommerce/offerwatch-sprint/offerwatch-sprint.php';
        if ($input['op'] !== 'cart') return;
        $barrier = static function(string $stage) use ($input,&$cut,$dir) {
            if (($input['gate'] ?? '') !== $stage || isset($cut['hold'])) return;
            $cut['hold'] = cut_ms();
            if (!empty($input['wake'])) {
                $when = $input['wake'];
                cut_wait(static fn()=>cut_ms()>=$when);
            } else {
                if (!touch("$dir/quote-ready")) exit(1);
                cut_wait(static fn()=>is_file("$dir/quote-go"));
                unlink("$dir/quote-go");
                if (!empty($input['next_second'])) {
                    $next = (time()+1)*1000+110;
                    cut_wait(static fn()=>cut_ms()>=$next);
                }
            }
            $cut['released'] = cut_ms();
        };
        add_action('woocommerce_cart_loaded_from_session',static function($cart) use ($barrier,&$cut) {
            $lines = array_values($cart->get_cart_contents());
            if (count($lines) === 1 && $lines[0]['product_id'] === 11) {
                $cut['loaded'] = cut_ms();
                $barrier('loaded');
            }
        }, 100);
        add_filter('woocommerce_package_rates',static function($rates) use (&$cut,$barrier) {
            $cut['rates'] = cut_ms();
            $barrier('rated');
            return $rates;
        }, 99);
        add_filter('rest_request_after_callbacks', static function($reply) use ($barrier,&$cut) {
            $cut['built'] = cut_ms();
            $barrier('built');
            return $reply;
        }, 999);
    },
    'accepted_args'=>0
];

function cut_run(array $input): void {
    global $cut,$barrier;
    require_once __DIR__.'/woo/patch.php';
    offerwatch_patch_guard();
    if (get_current_user_id() || get_option('active_plugins') !== ['woocommerce/woocommerce.php']) exit(1);
    $dir = getenv('OW_LAB');
    if ($input['op'] === 'cart') {
        $req = new WP_REST_Request($_SERVER['REQUEST_METHOD'],'/wc/store/v1/'.$input['route']);
        if (isset($input['key'])) $req->set_header('Cart-Token',$input['key']);
        $req->set_header('X-OfferWatch-Check',$input['nonce']);
        if (isset($input['body'])) {
            $req->set_header('Content-Type','application/json');
            $req->set_body(wp_json_encode($input['body']));
        }
        $response = rest_do_request($req);
        $headers = $response->get_headers();
        $body = rest_get_server()->response_to_data($response,false);
        $final = cut_table();
        $barrier('read');
        // Tokens only cross the pipe back to the fixture, never into the saved observations.
        ow_reply([$response->get_status(), $headers['Cart-Token'] ?? null, $body, $cut,
            ($headers['X-OfferWatch-Rates'] ?? '') === $input['nonce'], $final]);
    }
    if ($input['op'] === 'edit') {
        require_once __DIR__.'/woo/store_return.php';
        $m = get_user_by('login','lead-manager');
        if (!$m || !user_can($m,'manage_woocommerce')) exit(1);
        wp_set_current_user($m->ID);
        $p = wc_get_product(11);
        if (!$p || $p->get_sku() !== 'LEAD-B' || !$p->is_type('simple')) exit(1);
        $gate = $input['gate'];
        if ($gate) {
            cut_wait(static fn()=>is_file("$dir/quote-ready"));
            unlink("$dir/quote-ready");
        }
        $out = [];
        foreach ($input['actions'] as $bounds) {
            if ($bounds) {
                [$from,$to] = $bounds;
                if (!is_int($from) || !is_int($to) || abs(time()-$from)>3600 || abs(time()-$to)>3600) exit(1);
            }
            $fields = ['sale_price'=>$bounds ? '97500':'',
                'date_on_sale_from_gmt'=>$bounds ? gmdate('Y-m-d\TH:i:s',$from) : '',
                'date_on_sale_to_gmt'=>$bounds ? gmdate('Y-m-d\TH:i:s',$to) : ''];
            $begin = cut_ms();
            $result = sr_write($p, $fields);
            if ($result['status'] !== 200 || !$result['can_edit']) exit(1);
            $out[] = ['begin'=>$begin,'saved'=>cut_ms(),'data'=>cut_table()];
        }
        if ($gate && !touch("$dir/quote-go")) exit(1);
        ow_reply($out);
    }
    exit(1);
}
