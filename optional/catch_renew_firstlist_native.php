<?php
// Internal REST reads as a guest. All writes use the product API in an empty CLI store.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || !WP_HTTP_BLOCK_EXTERNAL || get_current_user_id() !== 0 || $role !== 'firstlist') exit(1);

const FL_FIELDS = 'id,prices.price,prices.currency_code,prices.currency_minor_unit,on_sale,is_in_stock,is_purchasable';
const FL_STOCK = ['stock_status'=>['instock']];

function fl_seed(): array {
    if (get_option('ow_fl_ids') || wp_count_posts('product')->publish) exit(1);
    update_option('woocommerce_currency', 'KRW');
    update_option('woocommerce_price_num_decimals', '0');
    update_option('woocommerce_hide_out_of_stock_items', 'no');
    $ids = [];
    foreach (range(1,120) as $i) {
        $p = new WC_Product_Simple();
        $p->set_name("Example $i");
        $p->set_status('publish');
        $p->set_tax_status('none');
        $p->set_regular_price('100000');
        $p->set_price('100000');
        $ids[] = $p->save();
    }
    if (!add_option('ow_fl_ids', $ids)) exit(1);
    return $ids;
}

function fl_write(int $n, string $kind): array {
    $id = get_option('ow_fl_ids')[$n - 1];
    $p = wc_get_product($id);
    if (!$p || $p->get_name() !== "Example $n") exit(1);
    switch ($kind) {
        case 'price':
            $p->set_sale_price((string)(80000 + $n));
            $p->set_price($p->get_sale_price());
            break;
        case 'restore':
            $p->set_sale_price('');
            $p->set_price('100000');
            break;
        case 'copy':
            $p->set_description("New description for example $n");
            break;
        case 'empty':
        case 'fill':
            $p->set_stock_status($kind === 'empty' ? 'outofstock' : 'instock');
            break;
        default: exit(1);
    }
    if ($p->save() !== $id) exit(1);
    return [$id, (int)$p->get_price(), $p->is_on_sale(), $p->is_in_stock(),
        strtotime(get_post($id)->post_modified_gmt.' UTC')];
}

function fl_read(array $filter, int $page, int $size, bool $full = false): array {
    $args = ['orderby'=>'id','order'=>'asc','per_page'=>$size,'page'=>$page] + $filter;
    if (!$full) $args['_fields'] ??= FL_FIELDS;
    $server = rest_get_server();
    $request = new WP_REST_Request('GET', '/wc/store/v1/products');
    $request->set_query_params($args);
    $response = apply_filters('rest_post_dispatch', rest_do_request($request), $server, $request);
    $status = $response->get_status();
    $headers = $response->get_headers();
    if ($status !== 200 || get_current_user_id()) throw new RuntimeException('Store query rejected');
    $data = apply_filters('rest_pre_echo_response', $server->response_to_data($response, false), $server, $request);
    $body = wp_json_encode($data, JSON_THROW_ON_ERROR);
    $rows = [];
    foreach (json_decode($body, true, 64, JSON_THROW_ON_ERROR) as $p) {
        if (($args['_fields'] ?? null) === 'id') {
            if (array_keys($p) !== ['id']) throw new RuntimeException('Unexpected id projection');
            $rows[] = $p['id'];
            continue;
        }
        if (isset($p['name']) !== $full || !ctype_digit($p['prices']['price'])
            || $p['prices']['currency_code'] !== 'KRW' || $p['prices']['currency_minor_unit'] !== 0
            || !$p['is_purchasable']) throw new RuntimeException('Unexpected projection');
        $rows[] = [$p['id'], (int)$p['prices']['price'], $p['on_sale'], $p['is_in_stock']];
    }
    return ['query'=>$args,'status'=>$status,'last'=>strtotime($headers['Last-Modified']),
        'total'=>(int)$headers['X-WP-Total'],'pages'=>(int)$headers['X-WP-TotalPages'],
        'bytes'=>strlen($body),'gzip'=>strlen(gzencode($body, 9)),'sha256'=>hash('sha256', $body),'rows'=>$rows];
}

function fl_scan(array $filter = [], int $size = 100, bool $full = false): array {
    $pages = [];
    for ($i = 1; $i <= 60; ++$i) {
        $pages[] = $page = fl_read($filter, $i, $size, $full);
        if ($i >= $page['pages']) return $pages;
    }
    throw new RuntimeException('Unexpected page count');
}

function fl_after(int $t, string $column = 'modified'): array {
    return ['date_column'=>$column,'after'=>gmdate('Y-m-d\TH:i:s\Z', $t)];
}

function fl_race(): array {
    $t = time() + 2;
    while (time() < $t) usleep(1000);
    $edits = [];
    foreach (range(2,7) as $n) $edits[] = fl_write($n,'price');
    $filter = fl_after($t - 1);
    $available = [fl_read($filter + FL_STOCK, 1, 2)];
    $plain = [fl_read($filter, 1, 2)];
    $edits[] = fl_write(1,'price');
    $edits[] = fl_write(2,'empty');
    $edits[] = fl_write(3,'restore');
    if (time() !== $t) throw new RuntimeException('Retry on a quieter CPU');
    foreach ([2,3] as $page) $available[] = fl_read($filter + FL_STOCK, $page, 2);
    foreach ([2,3,4] as $page) $plain[] = fl_read($filter, $page, 2);
    return compact('t','edits','available','plain');
}

function fl_noise(): array {
    while (time() <= get_option('ow_fl_fill')) usleep(1000);
    $edits = [];
    foreach (range(21,120) as $n) $edits[] = fl_write($n, 'copy');
    return $edits;
}

function fl_ids(array $delta, array $watch): array {
    $ids = fl_scan($delta + ['_fields'=>'id']);
    $found = array_merge(...array_column($ids,'rows'));
    $wanted = array_values(array_intersect($watch['include'], $found));
    $details = $wanted ? fl_scan(['include'=>$wanted]) : [];
    return compact('ids','details');
}

$op = $input['op'];
if ($op === 'seed') ow_reply(fl_seed());
if ($op === 'race') ow_reply(fl_race());
$t = $input['t'];
$delta = fl_after($t - 1);
$watch = ['include'=>array_slice(get_option('ow_fl_ids'),0,8)];
if ($op === 'empty' || $op === 'fill') {
    update_option('woocommerce_hide_out_of_stock_items','no');
    $start = time() + 1;
    while (time() < $start) usleep(1000);
    if (!add_option('ow_fl_'.$op, $start)) exit(1);
    ow_reply(fl_write(8,$op));
}
ow_reply(match ($op) {
    'fixed' => [
        ...fl_ids($delta, $watch), 'active'=>fl_scan(['on_sale'=>true] + FL_STOCK),
        'strict'=>fl_scan(fl_after($t)), 'gmt'=>fl_scan(fl_after($t,'modified_gmt')),
        'gmtOverlap'=>fl_scan(fl_after($t - 1,'modified_gmt')), 'delta'=>fl_scan($delta),
        'watch'=>fl_scan($watch), 'available'=>fl_scan($delta + FL_STOCK,2),
        'confirm'=>fl_scan($delta + FL_STOCK,2), 'plain'=>fl_scan($delta,2),
        'fields'=>fl_scan(), 'full'=>fl_scan([],100,true), 'sale'=>fl_scan(['on_sale'=>true]),
    ],
    'hide'=>[update_option('woocommerce_hide_out_of_stock_items','yes')],
    'hidden'=>['delta'=>fl_scan($delta),'watch'=>fl_scan($watch)],
    'sold', 'back'=>[
        'delta'=>fl_scan(fl_after(get_option('ow_fl_'.($op === 'sold' ? 'empty' : 'fill')) - 1)),
        'watch'=>fl_scan($watch),
    ],
    'noise'=>fl_noise(),
    'busy'=>[
        ...fl_ids($delta, $watch), 'active'=>fl_scan(['on_sale'=>true] + FL_STOCK),
        'delta'=>fl_scan($delta),'watch'=>fl_scan($watch),'watchDelta'=>fl_scan($watch + $delta),
        'fields'=>fl_scan(),'full'=>fl_scan([],100,true),'sale'=>fl_scan(['on_sale'=>true]),
    ],
    'editorial'=>[
        ...fl_ids(fl_after(get_option('ow_fl_fill')), $watch),
        'delta'=>fl_scan(fl_after(get_option('ow_fl_fill'))),
        'watchDelta'=>fl_scan($watch + fl_after(get_option('ow_fl_fill'))),
    ],
    default=>throw new RuntimeException('Unknown experiment'),
});
