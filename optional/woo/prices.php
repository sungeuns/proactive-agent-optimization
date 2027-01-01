<?php
/** Synthetic requests only. WordPress CLI harness, never included in the ZIP. */
namespace OfferWatch\Prices {
    function time(): int {
        return \time() + ($GLOBALS['ow_clock_offset'] ?? 0);
    }
}

namespace {
use OfferWatch\Prices as P;
require_once __DIR__ . '/patch.php';
offerwatch_patch_guard();
const OW_PRICE_PLUGIN = 'offerwatch-prices/offerwatch-prices.php';

function ow_prices_activate(): array {
    require_once ABSPATH . 'wp-admin/includes/plugin.php';
    wp_set_current_user(get_user_by('login', 'local-operator')->ID);
    $result = activate_plugin(OW_PRICE_PLUGIN);
    if (is_wp_error($result) || !is_plugin_active(OW_PRICE_PLUGIN)) {
        throw new RuntimeException('Could not activate trial plugin');
    }
    update_option('woocommerce_coming_soon', 'no');
    update_option('woocommerce_calc_taxes', 'no');
    foreach (['shop_manager', 'subscriber'] as $role) {
        if (is_wp_error(wp_insert_user([
            'user_login' => 'ow-' . $role, 'user_pass' => bin2hex(random_bytes(32)), 'role' => $role,
        ]))) {
            throw new RuntimeException('Could not seed test role');
        }
    }
    return ['activated' => true];
}

final class OW_Prices_Denied extends RuntimeException {}

function ow_prices_admin(array $input): array {
    global $menu, $submenu, $plugin_page;
    require_once ABSPATH . 'wp-admin/includes/admin.php';
    $subscriber = !empty($input['subscriber']);
    wp_set_current_user(get_user_by('login', $subscriber ? 'ow-subscriber' : 'ow-shop_manager')->ID);
    $menu = $submenu = [];
    $plugin_page = 'offerwatch-prices';
    if (!empty($input['ko'])) add_filter('determine_locale', static fn() => 'ko_KR');
    if (!empty($input['deny'])) {
        add_filter('map_meta_cap', static fn($caps, $cap) =>
            $cap === 'edit_post' ? ['do_not_allow'] : $caps, PHP_INT_MAX, 2);
    }
    if (isset($input['token'])) {
        $_SERVER['REQUEST_METHOD'] = 'POST';
        $_POST = ['ow_skus' => wp_slash($input['skus'] ?? ''), 'ow_token' => $input['token']];
        $_REQUEST = array_merge($_GET, $_POST);
    }
    do_action('admin_menu', '');
    $hook = get_plugin_page_hook($plugin_page, 'woocommerce');
    $shown = in_array($plugin_page, array_column($submenu['woocommerce'] ?? [], 2), true);
    if ($shown !== (bool) $hook) throw new RuntimeException('Inconsistent prices menu');
    add_filter('wp_die_handler', static fn() => static function () {
        throw new OW_Prices_Denied();
    });
    $denied = false;
    ob_start();
    try {
        if ($shown) do_action($hook);
        else P\page();
    } catch (OW_Prices_Denied $e) {
        $denied = true;
    }
    $html = ob_get_clean();
    preg_match('/name="ow_token" value="([a-zA-Z0-9]+)"/', $html, $token);
    return ['menu' => $shown, 'denied' => $denied, 'html' => $html, 'token' => $token[1] ?? null];
}

function ow_prices_read(array $input): array {
    global $wpdb;
    $native = $input['op'] === 'native';
    $path = $native ? '/wc/store/v1/products' : '/offerwatch/v1/prices' . (!empty($input['plain']) ? '.txt' : '');
    $request = new WP_REST_Request('GET', $path);
    if ($native) {
        $ids = $input['ids'];
        if (!$ids || count($ids)>100 || count(array_filter($ids,'is_int')) !== count($ids)) {
            throw new RuntimeException('Unexpected native IDs');
        }
        $request->set_query_params(['include'=>implode(',', $ids), 'per_page'=>'100','orderby'=>'id','order'=>'asc',
            '_fields'=>'id,sku,type,prices,is_purchasable,is_in_stock,is_on_backorder']);
    }
    $case = $input['case'] ?? '';
    switch ($case) {
        case 'login': wp_set_current_user(get_user_by('login', 'local-operator')->ID); break;
        case 'session': $_COOKIE['wp_woocommerce_session_fake'] = 'synthetic'; break;
        case 'cart-token': case 'authorization': case 'cookie': case 'x-wp-nonce':
            $request->set_header($case, 'synthetic'); break;
        case 'filter': $request->set_query_params(['include'=>'1']); break;
        case 'plain': $request->set_query_params(['rest_route'=>$path]); break;
        case 'body': $request->set_body('0'); break;
        case 'tax': add_filter('pre_option_woocommerce_calc_taxes', static fn()=>'yes'); break;
        case 'closed': add_filter('pre_option_woocommerce_coming_soon', static fn()=>'yes'); break;
        case 'currency': add_filter('woocommerce_currency', static fn()=>'USD'); break;
        case 'last': case 'expiry':
            $state = json_decode(P\current_record(), true);
            $GLOBALS['ow_clock_offset'] = $state['end'] - time() - ($case === 'last' ? 5 : 0);
            break;
    }
    $inner = 0;
    add_filter('rest_request_after_callbacks', static function ($response, $handler, $req) use ($case, &$inner) {
        if ($req->get_route() === '/wc/store/v1/products') {
            ++$inner;
            if ($case === 'slow') $GLOBALS['ow_clock_offset'] = 30;
            if ($case === 'replace') {
                $old = P\current_record();
                if (!P\replace_record($old, []) || !P\replace_record(P\current_record(), json_decode($old, true)['products'])) {
                    throw new RuntimeException('Mid-read change failed');
                }
            }
            if (in_array($case, ['missing','duplicate','zero','wrong_sku','wrong_flag'], true)) {
                $data = $response->get_data();
                if ($case === 'missing') array_pop($data);
                if ($case === 'duplicate') $data[0] = $data[1];
                if ($case === 'zero') {
                    $data[0]['prices'] = (array) $data[0]['prices'];
                    $data[0]['prices']['price'] = '0';
                }
                if ($case === 'wrong_sku') $data[0]['sku'] = 'OTHER';
                if ($case === 'wrong_flag') $data[0]['is_purchasable'] = 'yes';
                $response->set_data($data);
            }
        }
        return $response;
    }, 100, 3);
    $server = rest_get_server();
    $first = $wpdb->num_queries;
    $reply = rest_do_request($request);
    $reply = apply_filters('rest_post_dispatch', $reply, $server, $request);
    $data = apply_filters('rest_pre_echo_response', $server->response_to_data($reply, false), $server, $request);
    $json = wp_json_encode($data, JSON_THROW_ON_ERROR);
    return ['queries'=>$wpdb->num_queries-$first,'batches'=>$inner,'status'=>$reply->get_status(),
        'cache'=>$reply->get_headers()['Cache-Control'] ?? '', 'data'=>$data,'bytes'=>strlen($json),
        'media'=>$reply->get_headers()['Content-Type'] ?? null];
}

function ow_prices(array $input): array {
    $op = $input['op'];
    if ($op === 'activate') return ow_prices_activate();
    if ($op === 'admin') return ow_prices_admin($input);
    if ($op === 'native' || $op === 'read') return ow_prices_read($input);
    if ($op === 'serve') {
        $path = '/offerwatch/v1/prices' . (!empty($input['plain']) ? '.txt' : '');
        $_GET = ['rest_route'=>$path];
        ob_start();
        rest_get_server()->serve_request($path);
        return json_decode(ob_get_clean(),true,32,JSON_THROW_ON_ERROR);
    }
    if ($op === 'race') {
        wp_set_current_user(get_user_by("login", "ow-shop_manager")->ID);
        $old = P\current_record();
        $products = P\selection('OW-0');
        $other = P\selection('OW-1');
        $one = P\replace_record($old, $products);
        $two = P\replace_record($old, $other);
        return ['first'=>$one, 'second'=>$two, 'kept'=>json_decode(P\current_record(), true)['products'] === $products];
    }
    if ($op === 'mutate') {
        $ids = get_option('ow_batch_ids');
        if (count($ids) !== 240) throw new RuntimeException('Expected batch');
        foreach (array_slice($ids, 0, 100) as $i=>$id) {
            $p = wc_get_product($id);
            if ($i%4 < 2) {
                $p->set_sale_price('');
                $p->set_regular_price($i%4 === 0 ? '79000' : '90000');
                $p->set_stock_status('instock');
            } else {
                $p->set_stock_status($i%4 === 2 ? 'outofstock' : 'onbackorder');
            }
            $p->save();
        }
        return ['changed'=>100];
    }
    if ($op === 'visibility') {
        $first = get_option('ow_batch_ids')[0];
        $p = wc_get_product($first);
        $mode = $input['mode'];
        $p->set_sku($mode === 'renamed' ? 'REPLACEMENT' : 'OW-0');
        $p->set_status(in_array($mode, ['private','draft'],true) ? $mode : 'publish');
        $p->set_catalog_visibility(in_array($mode,['hidden','search','catalog'],true) ? $mode : 'visible');
        $p->save();
        wp_update_post(['ID'=>$first, 'post_password'=>$mode === 'password' ? 'synthetic' : '']);
        return ['id'=>$first];
    }
    if ($op === 'deactivate') {
        require_once ABSPATH . 'wp-admin/includes/plugin.php';
        deactivate_plugins(OW_PRICE_PLUGIN);
        return ['removed'=>P\current_record() === null && !is_plugin_active(OW_PRICE_PLUGIN)];
    }
    throw new RuntimeException('Unknown price operation');
}
}
