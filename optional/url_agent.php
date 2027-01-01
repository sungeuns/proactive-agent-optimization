<?php
// Only loaded by the CLI fixture on a disposable store.
require_once __DIR__ . '/woo/patch.php';
offerwatch_patch_guard();
if (get_current_user_id() || !WP_HTTP_BLOCK_EXTERNAL) exit(1);
if ($input['op'] === 'seed') {
    foreach (['currency'=>'KRW','price_num_decimals'=>'0','default_country'=>'KR',
              'hide_out_of_stock_items'=>'no','calc_taxes'=>'no','coming_soon'=>'no'] as $k=>$v)
        update_option('woocommerce_'.$k,$v);
    $wp_rewrite->set_permalink_structure('/%postname%/');
    update_option('woocommerce_permalinks',['product_base'=>'/product']);
    $ids=[];
    for ($n=1;$n<=100;$n++) {
        $p=new WC_Product_Simple();
        $p->set_name(($n<=50?'reading-light-':'무선-독서등-탁상용-').sprintf('%03d',$n));
        $p->set_sku(sprintf('BOOK-%03d',$n));
        $p->set_status('publish');
        $p->set_tax_status('none');
        $p->set_regular_price('150000');
        $p->set_price('150000');
        $p->set_stock_status('instock');
        $ids[]=$p->save();
    }
    if (count(array_unique($ids))!==100 || !add_option('url_agent_ids',$ids)) exit(1);
    ow_reply($ids);
}
$ids=get_option('url_agent_ids');
if (count($ids)!==100) exit(1);
if ($input['op'] === 'change') {
    foreach ([0=>120000,1=>90000,99=>95000] as $offset=>$price) {
        $p=wc_get_product($ids[$offset]);
        if ($p->get_price()!=='150000') exit(1);
        $p->set_sale_price((string)$price);
        $p->set_price((string)$price);
        if ($offset===1) $p->set_stock_status('outofstock');
        $p->save();
    }
    ow_reply(['changed'=>3]);
}
if ($input['op']==='dense') {
    foreach (array_slice($ids,2,97) as $id) {
        $p=wc_get_product($id);
        if ($p->get_price()!=='150000') exit(1);
        $p->set_sale_price('120000');
        $p->set_price('120000');
        $p->save();
    }
    ow_reply(['changed'=>97]);
}
if ($input['op']!=='read') exit(1);
function ua_page($args) {
    $wp=$args['_fields']==='id,link';
    $request = new WP_REST_Request('GET',$wp?'/wp/v2/product':'/wc/store/v1/products');
    $request->set_query_params($args);
    $response = rest_do_request($request);
    $server = rest_get_server();
    $response = apply_filters('rest_post_dispatch',$response,$server,$request);
    $data = apply_filters('rest_pre_echo_response',$server->response_to_data($response,false),$server,$request);
    if ($response->get_status()!==200 || get_current_user_id()) exit(1);
    $body = wp_json_encode($data,JSON_THROW_ON_ERROR);
    return ['data'=>json_decode($body,true,32,JSON_THROW_ON_ERROR),'hash'=>hash('sha256',$body),
        'total'=>(int)$response->get_headers()['X-WP-Total']];
}
$public=['per_page'=>100,'orderby'=>'id','order'=>'asc'];
if (isset($input['fields'])) $public['_fields']=$input['fields'];
if (isset($input['slug'])) $public['slug']=$input['slug'];
if ($input['sales']??false) $public['on_sale']='true';
if (isset($input['limit'])) $public['max_price']=$input['limit'];
if ($input['stock']??false) $public['stock_status']='instock';
$result=ua_page($public);
$checks=[];
foreach ($input['sizes']??[] as $n) {
    $hashes=[];
    for ($page=1;$page<=ceil(100/$n);$page++) {
        $p=ua_page(array_merge($public,['per_page'=>$n,'page'=>$page]));
        if ($p['total']!==100) exit(1);
        $hashes[]=$p['hash'];
    }
    $checks['n'.$n]=$hashes;
}
ow_reply($result+['checks'=>$checks]);
