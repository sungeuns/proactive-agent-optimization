<?php
/** Deliberately offline. Expose only the synthetic item, delivery total and timing. */
require_once __DIR__.'/patch.php';
require_once __DIR__.'/fixture.php';
require_once __DIR__.'/rest.php';
offerwatch_patch_guard();

function ow_cart_window(array $input): array {
    if (!WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() !== 0) exit(1);
    $id = wc_get_product_id_by_sku('WINDOW-1');
    $p = wc_get_product($id);
    if (!$id || !$p || !$p->is_type('simple') || $p->get_regular_price() !== '150000') exit(1);
    $op = $input['op'] ?? '';
    if ($op === 'install') {
        require_once ABSPATH.'wp-admin/includes/plugin.php';
        update_option('woocommerce_coming_soon', 'no');
        $r = activate_plugin('offerwatch-window/offerwatch-window.php');
        if (is_wp_error($r)) throw new RuntimeException('Activation failed');
        return ['activated'=>true];
    }
    if (get_option('woocommerce_coming_soon') !== 'no' || !function_exists('OfferWatch\\Window\\window')) exit(1);
    if ($op === 'edit') {
        $from = $input['start'];
        $to = $input['stop'];
        if (!is_int($from) || abs(time()-$from)>1200 || !is_int($to) || abs(time()-$to)>1200) exit(1);
        $mode = $input['mode'] ?? '';
        $p->set_sale_price($mode === 'cancel' ? '' : ($mode === 'freight' ? '99000' : '100000'));
        $p->set_date_on_sale_from($mode === 'cancel' ? null : $from);
        $p->set_date_on_sale_to(in_array($mode, ['cancel','open'], true) ? null : $to);
        $p->set_stock_status($mode === 'empty' ? 'outofstock' : 'instock');
        $p->set_catalog_visibility($mode === 'hidden' ? 'hidden' : 'visible');
        $p->save();
        return ['id'=>$id];
    }
    if ($op !== 'read') exit(1);
    $doc = ow_page($id)['schema'];
    $offer = $doc['offers'][0] ?? [];
    $proof = [];
    $calls = [];
    if (isset($input['check'])) $_SERVER['HTTP_X_OFFERWATCH_CHECK'] = $input['check'];
    add_filter('rest_request_after_callbacks', static function ($result,$handler,$request) use (&$proof,&$calls) {
        $path = $request->get_route();
        if (!str_starts_with($path, '/wc/store/v1/')) throw new RuntimeException('Unexpected route');
        $calls[] = substr($path, strlen('/wc/store/v1/'));
        if ($path === '/wc/store/v1/cart/add-item' && !is_wp_error($result)) {
            $line = json_decode(wp_json_encode($result->get_data()['items'][0]), true, 32, JSON_THROW_ON_ERROR);
            $ext = $line['extensions']['offerwatch-window'] ?? null;
            $size = strlen(wp_json_encode($line));
            unset($line['extensions']['offerwatch-window']);
            $line['extensions'] = (object)$line['extensions'];
            $proof = ['line_id'=>$line['id'], 'unit'=>(int)$line['prices']['price'],
                      'window'=>$ext ?: null, 'added_bytes'=>$size-strlen(wp_json_encode($line))];
        }
        return $result;
    },500,3);
    $start = time();
    $quote = offerwatch_rest($id, []);
    return $proof + [
        'request'=>$start, 'arrival'=>time(), 'calls'=>$calls, 'quote'=>$quote,
        'public'=>[$offer['validFrom'] ?? null, $offer['validThrough'] ?? null],
    ];
}
