<?php
// A private, network-isolated WooCommerce CLI. No external transport or commerce account.
use Automattic\WooCommerce\GoogleListingsAndAds\Product\WCProductInputAdapter;

if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || DB_HOST !== 'localhost:'.getenv('OW_LAB').'/store.sock' || get_current_user_id()
    || WP_HOME !== 'http://offerwatch.invalid' || !DISABLE_WP_CRON || !WP_HTTP_BLOCK_EXTERNAL
    || wp_get_environment_type() !== 'local') exit(1);

function connect_need($ok) {
    if (!$ok) throw new RuntimeException('Unexpected local merchant state');
}

function connect_product($sku) {
    $p = wc_get_product(wc_get_product_id_by_sku($sku));
    connect_need($p && $p->get_sku() === $sku && $p->is_type('simple') && $p->is_virtual());
    return $p;
}

function connect_stamp() { return (int)floor(microtime(true) * 1000); }

function ow_native_feed(array $input): array {
    $op = $input['op'];
    $names = array_map(fn($c) => 'OW-'.$c, range('A','J'));
    if ($op === 'seed') {
        foreach (['currency'=>'KRW','price_num_decimals'=>'0','price_decimal_sep'=>'.',
            'price_thousand_sep'=>',','default_country'=>'KR','hide_out_of_stock_items'=>'no',
            'calc_taxes'=>'no','manage_stock'=>'yes'] as $k=>$v) update_option('woocommerce_'.$k,$v);
        $ids=[];
        foreach ($names as $i=>$sku) {
            $p = new WC_Product_Simple();
            $p->set_sku($sku);
            $p->set_name('Example '.$sku);
            $p->set_date_created(strtotime('2020-01-12T09:17:23Z'));
            $p->set_status('publish');
            $p->set_virtual(true);
            $p->set_tax_status('none');
            $p->set_regular_price('120000');
            $p->set_price('120000');
            $p->set_stock_status('instock');
            $ids[]=$p->save();
        }
        return $ids;
    }
    connect_need(get_woocommerce_currency()==='KRW' && wc_get_price_decimals()===0);
    if ($op === 'write') {
        foreach ($names as $k=>$sku) {
            $p=connect_product($sku);
            [$sale,$start,$stop,$stock]=$input['rows'][$k];
            $p->set_sale_price($sale === null ? '' : (string)$sale);
            $p->set_date_on_sale_from($start);
            $p->set_date_on_sale_to($stop);
            $p->set_stock_status($stock ? 'instock' : 'outofstock');
            connect_need($p->save()===$p->get_id());
        }
        return [connect_stamp()];
    }
    if ($op === 'read') {
        require_once getenv('OW_LAB').'/google-listings-and-ads/vendor/autoload.php';
        require_once WC_ABSPATH.'includes/export/class-wc-product-csv-exporter.php';
        $user=get_user_by('login','local-operator');
        wp_set_current_user($user->ID);
        connect_need(current_user_can('manage_woocommerce') && current_user_can('export'));
        $start=connect_stamp();
        $export = new WC_Product_CSV_Exporter();
        $export->set_filename('connect-lab.csv');
        connect_need($export->generate_file());
        $csv=$export->get_headers_row_file().$export->get_file();
        $gla=[];$source=[];
        foreach ($names as $sku) {
            $p=connect_product($sku);
            $gla[]=(new WCProductInputAdapter($p,'KR'))->get_product_input()->to_array();
            $source[]=[
                $p->get_id(),$p->get_sku(),$p->get_regular_price('edit'),$p->get_sale_price('edit'),
                $p->get_date_on_sale_from('edit')?->getTimestamp(),$p->get_date_on_sale_to('edit')?->getTimestamp(),
                $p->is_in_stock(), $p->get_price('edit')
            ];
        }
        wp_set_current_user(0);
        return compact('start','csv','gla','source')+['end'=>connect_stamp()];
    }
    connect_need($op==='probe');
    $start=connect_stamp();
    $actions=[];
    foreach ($input['fire'] as $i) {
        $p=connect_product($names[$i]);
        $actions[]=[$p->get_id(),connect_stamp()];
        do_action('wc_product_start_scheduled_sale', $p->get_id());
    }
    $request=new WP_REST_Request('GET','/wc/store/v1/products');
    $request->set_query_params(['orderby'=>'id','order'=>'asc','per_page'=>100]);
    $res=rest_do_request($request);
    connect_need($res->get_status()===200);
    $entries=[];
    foreach (json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR) as $r) {
        $entries[]=[$r['id'],$r['sku'],$r['prices']['currency_code'],$r['prices']['price'],
            $r['prices']['regular_price'],$r['prices']['sale_price'],$r['on_sale'],
            $r['is_in_stock'],$r['is_purchasable']];
    }
    $end=connect_stamp();
    connect_need(!get_current_user_id() && !wc_get_orders(['limit'=>1,'return'=>'ids']));
    return compact('start','actions','entries','end');
}
