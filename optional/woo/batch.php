<?php
// Public, read-only Store API requests after seeding a disposable CLI lab.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL || get_current_user_id() !== 0) exit(1);

function offerwatch_batch_seed(array $products): array {
    if (count($products) !== 240 || get_option('ow_batch_ids')) {
        throw new RuntimeException('Expected a fresh lab and a full panel');
    }
    foreach (['currency'=>'KRW', 'price_num_decimals'=>'0', 'default_country'=>'KR',
              'hide_out_of_stock_items'=>'no', 'calc_taxes'=>'no'] as $key=>$value) {
        update_option('woocommerce_'.$key, $value);
    }
    $ids = [];
    foreach ($products as $i => [$price, $sale, $stock]) {
        if (!in_array($price, [79000,80000,80001,90000], true) || !is_bool($sale)
            || !in_array($stock, ['instock','outofstock','onbackorder'], true)) {
            throw new RuntimeException('Unknown product condition');
        }
        $item = new WC_Product_Simple();
        $item->set_name('Synthetic '.$i);
        $item->set_sku('OW-'.$i);
        $item->set_status('publish');
        $item->set_tax_status('none');
        $item->set_regular_price($sale ? '100000' : (string)$price);
        if ($sale) $item->set_sale_price((string)$price);
        $item->set_price((string)$price);
        $item->set_stock_status($stock);
        $ids[] = $item->save();
    }
    if (count(array_unique($ids)) !== count($products) || min($ids) < 1) {
        throw new RuntimeException('Incomplete seed');
    }
    add_option('ow_batch_ids', $ids);
    return ['seeded'=>count($ids)];
}

function offerwatch_batch(array $input): array {
    if (isset($input['seed'])) return offerwatch_batch_seed($input['seed']);
    $mode = $input['mode'];
    $watch = $input['watch'];
    $ids = get_option('ow_batch_ids');
    if (!is_array($ids) || !$watch || array_diff($watch,array_keys($ids))
        || count($watch) !== count(array_unique($watch))
        || !in_array($mode, ['single','include','sale','sale_include','ceiling','ceiling_include',
                             'full_include','lean_include','arrays_include'], true)) {
        throw new RuntimeException('Unexpected benchmark condition');
    }
    $single = $mode === 'single';
    $limited = str_ends_with($mode,'include');
    $groups = $single || $limited
        ? array_chunk(array_map(static fn($i) => $ids[$i], $watch), $single ? 1 : 100)
        : [[]];
    $query = ['_fields'=>'id,sku,prices,is_purchasable,is_in_stock,is_on_backorder,on_sale'];
    $projection = in_array($mode, ['full_include','lean_include','arrays_include'], true);
    if ($projection) {
        $prices = $mode === 'full_include' ? 'prices'
            : 'prices.price,prices.currency_code,prices.currency_minor_unit,prices.price_range';
        $query['_fields'] = 'id,sku,type,'.$prices.',is_purchasable,is_in_stock,is_on_backorder';
        $pageHashes = [];
        $objects = 0;
    }
    if (!$single) $query += ['per_page'=>'100','orderby'=>'id','order'=>'asc'];
    if (str_starts_with($mode,'sale')) $query['on_sale'] = 'true';
    if (str_starts_with($mode,'ceiling')) $query += ['max_price'=>'80000','stock_status'=>'instock'];
    $records = [];
    $counts = [];
    $bytes = 0;
    $started = hrtime(true);
    foreach ($groups as $group) {
        $path = '/wc/store/v1/products'.($single ? '/'.$group[0] : '');
        if ($limited) $query['include'] = implode(',', $group);
        $total = 0;
        $page = 1;
        do {
            if (!$single) $query['page'] = (string)$page;
            $request = new WP_REST_Request('GET',$path);
            $request->set_query_params($query);
            $response = rest_do_request($request);
            if ($response->get_status() !== 200) throw new RuntimeException('Product GET failed: '.$mode);
            // Dispatch stops before the WordPress _fields filter and JSON serialization.
            $server = rest_get_server();
            if ($projection) {
                // WP recursively projects arrays. This counterfactual changes only
                // the prices container, immediately before the normal field filter.
                $raw = $response->get_data();
                foreach ($raw as $i => $row) {
                    if (is_object($row['prices'])) ++$objects;
                    if ($mode === 'arrays_include') $raw[$i]['prices'] = (array)$row['prices'];
                }
                if ($mode === 'arrays_include') $response->set_data($raw);
            }
            $response = apply_filters('rest_post_dispatch', $response, $server, $request);
            $data = apply_filters('rest_pre_echo_response', $server->response_to_data($response, false), $server, $request);
            $body = wp_json_encode($data, JSON_THROW_ON_ERROR);
            if ($projection) $pageHashes[] = hash('sha256', $body);
            $bytes += strlen($body);
            $data = json_decode($body, true, 32, JSON_THROW_ON_ERROR);
            $items = $single ? [$data] : $data;
            $counts[] = count($items);
            array_push($records, ...$items);
            $total += count($items);
            if ($single) break;
            $headers = $response->get_headers();
            $pages = (int)($headers['X-WP-TotalPages'] ?? -1);
            $rows = (int)($headers['X-WP-Total'] ?? -1);
            if ($rows < 0 || $rows > count($ids) || $pages !== (int)ceil($rows/100)
                || ($page >= $pages && $total !== $rows)) {
                throw new RuntimeException('Unexpected pagination');
            }
        } while (++$page <= $pages);
    }
    if ($projection) return ['fields'=>$query['_fields'], 'body_bytes'=>$bytes, 'page_hashes'=>$pageHashes,
            'price_objects'=>$objects,
            'page_rows'=>$counts, 'records'=>$records, 'ids'=>$ids];
    return ['elapsed_us'=>intdiv(hrtime(true)-$started,1000), 'body_bytes'=>$bytes,
            'page_rows'=>$counts, 'records'=>$records, 'ids'=>$ids];
}
