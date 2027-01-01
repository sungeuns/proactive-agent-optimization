<?php
/** Only loaded by the private CLI bootstrap. Every write targets a product created by seed(). */
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || !WP_HTTP_BLOCK_EXTERNAL || get_current_user_id() !== 0 || $role !== 'firstpage') exit(1);

const FIELDS = 'id,prices.price,prices.currency_code,prices.currency_minor_unit,on_sale,is_in_stock,is_purchasable';
const REGULAR = 100000;

function fp_seed(): array {
    if (get_option('ow_fp_ids') || wp_count_posts('product')->publish) exit(1);
    update_option('woocommerce_currency', 'KRW');
    update_option('woocommerce_price_num_decimals', '0');
    $ids = [];
    for ($i = 1; $i <= 120; ++$i) {
        $p = new WC_Product_Simple();
        $p->set_name(sprintf('Example %03d', $i));
        $p->set_status('publish');
        $p->set_tax_status('none');
        $p->set_regular_price((string)REGULAR);
        $p->set_price((string)REGULAR);
        $ids[] = $p->save();
    }
    if (!add_option('ow_fp_ids', $ids)) exit(1);
    return $ids;
}

function fp_edit(int $number, int $price, bool $withdraw = false): array {
    $id = get_option('ow_fp_ids')[$number - 1];
    $p = wc_get_product($id);
    if (!$p || $p->get_name() !== sprintf('Example %03d', $number)) exit(1);
    $p->set_sale_price($price < REGULAR ? (string)$price : '');
    $p->set_price((string)$price);
    if ($withdraw) $p->set_status('draft');
    $p->save();
    $post = get_post($id);
    return [$id, $price, $post->post_modified_gmt, $post->post_modified, $post->post_status];
}

function fp_read(array $filter = [], int $page = 1, int $limit = 100, bool $full = false): array {
    $args = ['orderby'=>'id','order'=>'asc','per_page'=>$limit,'page'=>$page] + $filter;
    if (!$full) $args['_fields'] = FIELDS;
    $server = rest_get_server();
    $request = new WP_REST_Request('GET', '/wc/store/v1/products');
    $request->set_query_params($args);
    $response = apply_filters('rest_post_dispatch', rest_do_request($request), $server, $request);
    $status = $response->get_status();
    $headers = $response->get_headers();
    if ($status !== 200) throw new RuntimeException('Store query rejected '.(int)$status);
    $data = apply_filters('rest_pre_echo_response', $server->response_to_data($response, false), $server, $request);
    $body = wp_json_encode($data, JSON_THROW_ON_ERROR);
    $rows = [];
    foreach (json_decode($body, true, 64, JSON_THROW_ON_ERROR) as $p) {
        if (isset($p['name']) !== $full || !ctype_digit($p['prices']['price'])
            || $p['prices']['currency_code'] !== 'KRW' || $p['prices']['currency_minor_unit'] !== 0
            || !$p['is_in_stock'] || !$p['is_purchasable']) throw new RuntimeException('Unexpected projection');
        $rows[] = [$p['id'], (int)$p['prices']['price'], $p['on_sale']];
    }
    return ['query'=>$args,'status'=>$status,'last'=>$headers['Last-Modified'],
        'total'=>(int)$headers['X-WP-Total'],'pages'=>(int)$headers['X-WP-TotalPages'],
        'bytes'=>strlen($body),'gzip'=>strlen(gzencode($body, 9)),'sha256'=>hash('sha256', $body),'rows'=>$rows];
}

function fp_scan(array $filter = [], int $limit = 100, bool $full = false): array {
    $pages = [];
    for ($i = 1; $i <= 60; ++$i) {
        $pages[] = $page = fp_read($filter, $i, $limit, $full);
        if ($i >= $page['pages']) return $pages;
    }
    throw new RuntimeException('Unexpected page count');
}

function fp_filter(int $t, string $column = 'modified', bool $utc = true): array {
    return ['date_column'=>$column,'after'=>gmdate('Y-m-d\TH:i:s', $t).($utc ? 'Z' : '')];
}

function fp_race(): array {
    // Wait for a real second with no prior saves. No clock injection or post-table updates.
    $start = time() + 2;
    while (time() < $start) usleep(1000);
    $edits = [fp_edit(2, 90000)];
    $first = fp_read([], 1, 2);
    $t = strtotime($first['last']);
    $edits[] = fp_edit(2, 70000);
    $edits[] = fp_edit(3, 65000);
    $edits[] = fp_edit(4, 60000);
    $edits[] = fp_edit(5, 50000);
    $flash = fp_read(['include'=>[get_option('ow_fp_ids')[4]]]);
    $edits[] = fp_edit(5, REGULAR);
    if ($t !== $start || time() !== $start) throw new RuntimeException('Same-second control failed');
    $overlap = fp_filter($t - 1);
    $shift = [fp_read($overlap, 1, 2)];
    while (time() === $t) usleep(1000);
    $edits[] = fp_edit(1, 80000);
    $shift[] = fp_read($overlap, 2, 2);
    $shift[] = fp_read($overlap, 3, 2);
    return compact('edits', 'first', 'flash', 'shift', 't');
}

function fp_final(int $t): array {
    $overlap = fp_filter($t - 1);
    return [
        'full'=>fp_scan([], 100, true), 'fields'=>fp_scan(),
        'strict'=>fp_scan(fp_filter($t)), 'overlap'=>fp_scan($overlap), 'confirm'=>fp_scan($overlap),
        'restart'=>fp_scan($overlap, 2), 'gmt_strict'=>fp_scan(fp_filter($t,'modified_gmt')),
        'gmt_overlap'=>fp_scan(fp_filter($t - 1,'modified_gmt')),
        'gmt_wall'=>fp_scan(fp_filter($t - 1,'modified_gmt',false)),
        'active'=>fp_scan(['on_sale'=>true]),
    ];
}

ow_reply(match ($input['op']) {
    'seed' => fp_seed(),
    'before' => fp_scan(),
    'race' => fp_race(),
    'final' => fp_final($input['t']),
    'withdraw' => fp_edit(1, 80000, true),
    'check' => ['delta'=>fp_scan(fp_filter($input['t'] - 1)), 'fields'=>fp_scan()],
    default => throw new RuntimeException('Unsupported lab operation'),
});
