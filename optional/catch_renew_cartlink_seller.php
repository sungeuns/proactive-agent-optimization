<?php
// This fixture runs in an isolated CLI store only. A real WordPress install cannot call it.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || DB_HOST !== 'localhost:'.getenv('OW_LAB').'/store.sock' || get_current_user_id()
    || WP_HOME !== 'http://offerwatch.invalid' || !DISABLE_WP_CRON || !WP_HTTP_BLOCK_EXTERNAL
    || wp_get_environment_type() !== 'local' || WC_VERSION !== '11.4.1') exit(1);

function cl_need($ok) {
    if (!$ok) throw new RuntimeException('Unexpected local product state');
}
function cl_now(): int {
    return (int) floor(microtime(true) * 1000);
}
function cl_probe($route, $method='GET', $query=[]) {
    $at = cl_now();
    $request = new WP_REST_Request($method, $route);
    $request->set_query_params($query);
    $result = apply_filters('rest_post_dispatch', rest_do_request($request), rest_get_server(), $request);
    $body = $result->get_data();
    $encoded = wp_json_encode($body, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR);
    $headers = array_change_key_case($result->get_headers());
    $record = [
        'at'=>$at, 'done'=>cl_now(), 'status'=>$result->get_status(),
        'bytes'=>strlen($encoded), 'cache'=>$headers['cache-control'] ?? null,
        'method'=>$method, 'route'=>$route,
    ];
    if ($result->get_status() !== 200) return $record;
    if (array_is_list($body)) {
        $record['items']=count($body);
        foreach ($body as $item) cl_need(!isset(((array)$item['extensions'])['offerwatch-cartlink']));
        return $record;
    }
    $record['body'] = array_intersect_key($body, array_flip([
        'id','sku','type','has_options','on_sale','is_purchasable','is_in_stock','is_on_backorder',
        'is_password_protected','prices','extensions','low_stock_remaining','sold_individually'
    ]));
    $rest = (array) $body['extensions'];
    unset($rest['offerwatch-cartlink']);
    $body['extensions'] = (object) $rest;
    $plain = wp_json_encode($body, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR);
    $record['withoutBytes'] = strlen($plain);
    $record['withoutDigest'] = hash('sha256', $plain);
    return $record;
}
function cl_product($id) {
    $p = wc_get_product($id);
    cl_need($p && $p->is_type('simple'));
    return $p;
}

function ow_native_feed(array $input): array {
    $op = $input['op'];
    $name = 'offerwatch_renew_cartlink_woo.php';
    if ($op === 'seed') {
        foreach (['currency'=>'KRW','price_num_decimals'=>'0','price_decimal_sep'=>'.',
            'price_thousand_sep'=>',','default_country'=>'KR','hide_out_of_stock_items'=>'no',
            'calc_taxes'=>'no','manage_stock'=>'yes'] as $k=>$v) update_option('woocommerce_'.$k,$v);
        $ids=[];
        foreach (['CL-01','CL-02'] as $sku) {
            $p = new WC_Product_Simple();
            $p->set_sku($sku);
            $p->set_name('Example '.$sku);
            $p->set_status('publish');
            $p->set_virtual(false);
            $p->set_tax_status('none');
            $p->set_regular_price('120000');
            $p->set_price('120000');
            $p->set_manage_stock($input['managed'] ?? false);
        if ($p->get_manage_stock()) $p->set_stock_quantity(3);
        $p->set_stock_status('instock');
            $ids[]=$p->save();
        }
        return $ids;
    }
    if ($op === 'activate') {
        require_once ABSPATH.'wp-admin/includes/plugin.php';
        $r=activate_plugin($name);
        cl_need($r === null && is_plugin_active($name));
        return ['digest'=>hash_file('sha256', WP_PLUGIN_DIR.'/'.$name)];
    }
    $id = $input['id'];
    $path = '/wc/store/v1/products';
    if ($op === 'list') return cl_probe($path);
    if ($op === 'head') return cl_probe($path.'/'.$id,'HEAD');
    if ($op === 'cross') return cl_probe($path.'/'.$id,'GET',['id'=>$id-1]);
    if ($op === 'orders') {
        return ['orders'=>wc_get_orders(['limit'=>1, 'return'=>'ids']), 'user'=>get_current_user_id()];
    }
    if ($op === 'grid') {
        $cells=[];
        $origin=$input['origin'];
        for ($i=0;$i<10;$i++) {
            for ($j=1;$j<=10;$j++) {
                $start=$origin+60*$i;
                $end=$start+$j;
                $p=cl_product($id);
                $p->set_sale_price('95000');
                $p->set_date_on_sale_from($start);
                $p->set_date_on_sale_to($end);
                cl_need($p->save()===$id);
                $row=cl_probe($path.'/'.$id);
                $terms=((array)$row['body']['extensions'])['offerwatch-cartlink'] ?? [];
                $cells[]=[$start,$end,$row['at'],$row['done'],$row['status'],
                    $row['bytes'],$row['withoutBytes'],$row['withoutDigest'],$row['cache'],$terms];
            }
        }
        return ['origin'=>$origin,'cells'=>$cells];
    }
    if ($op === 'write') {
        $p=cl_product($id);
        $p->set_regular_price('120000');
        $p->set_sale_price($input['sale'] === null ? '' : (string)$input['sale']);
        $p->set_date_on_sale_from($input['start']);
        $p->set_date_on_sale_to($input['end']);
        $p->set_tax_status($input['tax'] ?? 'none');
        $p->set_virtual($input['virtual'] ?? false);
        $p->set_status($input['status'] ?? 'publish');
        $p->set_manage_stock($input['managed'] ?? false);
        if ($p->get_manage_stock()) $p->set_stock_quantity(3);
        $p->set_stock_status($input['stock'] ?? 'instock');
        $p->set_catalog_visibility($input['visibility'] ?? 'visible');
        $p->set_backorders($input['backorders'] ?? 'no');
        if ($input['protected'] ?? false) $p->set_post_password('example-only');
        else $p->set_post_password('');
        cl_need($p->save()===$id);
    }
    if ($op==='fire') {
        $action = $input['action'];
        cl_need(in_array($action,['start','end'],true));
        do_action("wc_product_{$action}_scheduled_sale", $id);
    }
    if ($op==='hide_stock') {
        add_filter('woocommerce_product_is_in_stock', '__return_false');
    }
    if ($op==='currency') {
        add_filter('woocommerce_currency',fn()=>'USD');
    }
    if ($op==='price') {
        add_filter('woocommerce_product_get_price',fn()=>'95001');
    }
    $snapshot=cl_probe($path.'/'.$id);
    $p=cl_product($id);
    $snapshot['recorded']=[
        'id'=>$id,'sku'=>$p->get_sku('edit'),'regular'=>$p->get_regular_price('edit'),
        'sale'=>$p->get_sale_price('edit'),'start'=>$p->get_date_on_sale_from('edit')?->getTimestamp(),
        'end'=>$p->get_date_on_sale_to('edit')?->getTimestamp(),'displayPrice'=>$p->get_price('edit'),
        'tax'=>$p->get_tax_status('edit'),'status'=>$p->get_status('edit'),
        'protected'=>$p->get_post_password('edit')!=='','visibility'=>$p->get_catalog_visibility('edit'),
        'stock'=>$p->get_stock_status('edit'),'backorders'=>$p->get_backorders('edit'),
        'managed'=>$p->get_manage_stock('edit'),'virtual'=>$p->get_virtual('edit'),
    ];
    return $snapshot;
}
