<?php
/** Isolated read experiment. No changes outside the synthetic catalogue. */
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();
if (!WP_HTTP_BLOCK_EXTERNAL || get_current_user_id() !== 0) exit(1);

function ow_sf_route(string $path): array {
    $res = rest_do_request(new WP_REST_Request('GET', $path));
    return [$res->get_status(), json_decode(wp_json_encode($res->get_data()), true, 64, JSON_THROW_ON_ERROR)];
}

function ow_sf_snapshot(WC_Product $item): array {
    $out = [];
    foreach (['from', 'to'] as $side) {
        $d = $item->{'get_date_on_sale_'.$side}('edit');
        $out[] = $d ? gmdate('Y-m-d\TH:i:s\Z', $d->getTimestamp()) : null;
    }
    return $out;
}

function ow_start_fields(array $input): array {
    $items = [];
    foreach (['UTC'=>'simple', 'BED-QUEEN'=>'variation'] as $sku=>$type) {
        $item = wc_get_product(wc_get_product_id_by_sku($sku));
        if (!$item || !$item->is_type($type) || $sku !== $item->get_sku() ||
            ($type === 'simple' && !$item->is_visible())) {
            throw new RuntimeException('Missing test item');
        }
        $items[$sku] = $item;
    }
    $op = $input['op'] ?? '';
    if ($op === 'set') {
        $stage = $input['stage'] ?? '';
        if (!in_array($stage, ['planned','moved','removed','active'], true)) {
            throw new RuntimeException('Unknown local stage');
        }
        foreach ($items as $sku=>$item) {
            $start = strtotime($sku === 'UTC' ? '2032-11-07 05:07:13 UTC' : '2032-10-31 00:07:13 UTC');
            if ($stage === 'moved') $start += HOUR_IN_SECONDS;
            $end = $start + 1234;
            if ($stage === 'active') {
                $start = strtotime('2026-01-07 15:04:13 UTC');
                $end = strtotime('2033-03-01 14:35:29 UTC');
            }
            $item->set_sale_price($stage === 'removed' ? '' : ($sku === 'UTC' ? '100000' : '90000'));
            $item->set_date_on_sale_from($stage === 'removed' ? null : $start);
            $item->set_date_on_sale_to($stage === 'removed' ? null : $end);
            $item->save();
        }
        WC_Product_Variable::sync($items['BED-QUEEN']->get_parent_id());
        return ['saved'=>true];
    }
    if ($op !== 'guest' && $op !== 'owner') throw new RuntimeException('Unknown local measurement');
    $out = [];
    if ($op === 'owner') {
        $operator = get_user_by('login','local-operator');
        if (!$operator) throw new RuntimeException('No lab administrator');
        wp_set_current_user($operator->ID);
        if (!current_user_can('manage_woocommerce') || !current_user_can('export')) {
            throw new RuntimeException('Expected administrator of isolated store');
        }
        require_once WC_ABSPATH.'includes/export/class-wc-product-csv-exporter.php';
        $csv = new WC_Product_CSV_Exporter();
        $csv->set_filename('ow-schedule.csv');
        $csv->set_product_ids_to_export([$items['UTC']->get_id(), $items['BED-QUEEN']->get_parent_id()]);
        $csv->set_columns_to_export(['sku','date_on_sale_from','date_on_sale_to']);
        if (!$csv->generate_file()) throw new RuntimeException('Native export failed');
        $out['csv'] = $csv->get_headers_row_file().$csv->get_file();
    }
    foreach ($items as $sku=>$item) {
        $id = $item->get_id();
        $pid = $item->get_parent_id();
        $endpoint = '/wc/v3/products/'.($pid ? "$pid/variations/$id" : $id);
        [$code, $data] = ow_sf_route($endpoint);
        if ($op === 'owner') {
            if ($code !== 200 || $data['sku'] !== $sku) throw new RuntimeException('Local read failed');
            $out[$sku] = [
                'stored'=>ow_sf_snapshot($item),
                'local'=>[$data['date_on_sale_from'], $data['date_on_sale_to']],
                'gmt'=>[$data['date_on_sale_from_gmt'], $data['date_on_sale_to_gmt']],
            ];
        } else {
            if (!in_array($code, [401,403], true) || get_current_user_id() !== 0) {
                throw new RuntimeException('Incorrect guest role control');
            }
            require_once __DIR__.'/fixture.php';
            if ($pid) $_GET['attribute_size'] = 'queen';
            $page = ow_page($pid ?: $id);
            unset($_GET['attribute_size']);
            if ($pid) {
                $selected = wc_get_product($pid)->get_available_variation($item);
                if (!$selected || $selected['sku'] !== $sku) throw new RuntimeException('Unmatched variation');
                $page['html'] = $selected['price_html'];
            }
            [$status, $body] = ow_sf_route('/wc/store/v1/products/'.$id);
            if ($status !== 200 || $body['sku'] !== $sku) throw new RuntimeException('Bad product response');
            $out[$sku] = ['html'=>$page['html'], 'ld'=>$page['schema'], 'store'=>$body, 'owner_status'=>$code];
        }
    }
    return $out;
}
