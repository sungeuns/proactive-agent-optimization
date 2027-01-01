<?php
// Appended to the local CLI fixture in the disposable directory only.
function ow_native_feed(array $input): array {
    if ($input['op']==='seed') return bu_seed();
    if ($input['op']==='activate') {
        require_once ABSPATH.'wp-admin/includes/plugin.php';
        $plugins = [];
        foreach (['watchlist','bulletin'] as $key) {
            $name = "offerwatch_renew_{$key}_woo.php";
            bu_need(activate_plugin($name) === null && is_plugin_active($name));
            $plugins[$key] = hash_file('sha256', WP_PLUGIN_DIR.'/'.$name);
        }
        return $plugins;
    }
    if ($input['op']==='schedule') {
        $rows = [];
        foreach ($input['rows'] as [$id,$sale,$start,$end]) {
            $p = wc_get_product($id);
            $p->set_sale_price((string)$sale);
            $p->set_date_on_sale_from($start);
            $p->set_date_on_sale_to($end);
            bu_need($p->save()===$id);
            $rows[] = [$id,(int)$p->get_sale_price('edit'),$p->get_date_on_sale_from('edit')->getTimestamp(),
                $p->get_date_on_sale_to('edit')->getTimestamp()];
        }
        return $rows;
    }
    $read = [];
    foreach (['watchlist','bulletin','catalog'] as $path) {
        $read[$path] = bu_probe($path, []);
    }
    $r = new WP_REST_Request('GET','/wc/store/v1/products');
    $r->set_query_params(['include'=>$input['ids'],'per_page'=>100,'orderby'=>'id','order'=>'asc']);
    $t = (int)floor(microtime(true)*1000);
    $response = rest_do_request($r);
    $store=[];
    bu_need($response->get_status()===200);
    foreach ($response->get_data() as $obj) {
        $obj = (array)$obj;
        $prices=(array)$obj['prices'];
        $store[] = [$obj['id'],$obj['sku'],$obj['on_sale'],$prices['price'],$prices['sale_price']];
    }
    $read['store']=['at'=>$t,'done'=>(int)floor(microtime(true)*1000),'rows'=>$store];
    return $read;
}
