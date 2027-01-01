<?php
// Invoked only by the disposable CLI fixture, no Google or network dispatch.
use Automattic\WooCommerce\GoogleListingsAndAds\Product\WCProductInputAdapter;
if (PHP_SAPI !== 'cli' || $role !== 'launch' || !defined('ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || wp_get_environment_type() !== 'local' || get_current_user_id() ||
    get_option('active_plugins') !== ['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();

function mixed_seed(): array {
    update_option('woocommerce_currency','KRW');
    update_option('woocommerce_price_num_decimals','0');
    update_option('woocommerce_coming_soon','no');
    $anchor=time();
    $ids=[];
    foreach ([
        'regular'=>[null,null],
        'active'=>[-3600,3600],
        'always'=>[null,null],
        'open'=>[1800,null],
        'flash'=>[9,17],
        'late'=>[3600,7200],
        'other'=>[7200,86400],
        'sold'=>[3600,7200],
        'hidden'=>[3600,7200],
        'blank'=>[3600,7200],
        'wide'=>[3600,65*86400],
        'remote'=>[33*86400,34*86400],
    ] as $key=>[$from,$to]) {
        $item=new WC_Product_Simple();
        $item->set_status('publish');
        $item->set_name('Mixed '.$key);
        $item->set_sku($key==='blank'?'':'MIX-'.strtoupper($key));
        $item->set_regular_price('120000');
        if ($key!=='regular') $item->set_sale_price('97500');
        if ($from!==null) $item->set_date_on_sale_from($anchor+$from);
        if ($to!==null) $item->set_date_on_sale_to($anchor+$to);
        if ($key==='sold') $item->set_stock_status('outofstock');
        if ($key==='hidden') $item->set_catalog_visibility('hidden');
        $ids[$key]=$item->save();
    }
    $parent=new WC_Product_Variable();
    $parent->set_status('publish');
    $parent->set_name('Mixed kit');
    $parent->set_sku('MIX-KIT');
    $option=new WC_Product_Attribute();
    $option->set_name('Size');
    $option->set_options(['small','large']);
    $option->set_visible(true);
    $option->set_variation(true);
    $parent->set_attributes([$option]);
    $kit=$parent->save();
    foreach (['small','large'] as $key) {
        $child=new WC_Product_Variation();
        $child->set_parent_id($kit);
        $child->set_status('publish');
        $child->set_attributes(['size'=>$key]);
        $child->set_sku('MIX-'.strtoupper($key));
        $child->set_regular_price('120000');
        $child->set_sale_price('97500');
        $child->set_date_on_sale_from($anchor+3600);
        $child->set_date_on_sale_to($anchor+7200);
        $ids[$key]=$child->save();
    }
    WC_Product_Variable::sync($kit);
    return compact('anchor','ids','kit');
}
function mixed_snapshot(array $ids): array {
    require_once getcwd().'/google-listings-and-ads/vendor/autoload.php';
    wc_scheduled_sales();
    $at=time();
    $products=[];
    $live=[];
    $include=[];
    foreach ($ids as $key=>$id) {
        $p=wc_get_product($id);
        if (!$p || $p->get_status()!=='publish') exit(1);
        $parent=$p->get_parent_id()?wc_get_product($p->get_parent_id()):null;
        $raw=(new WCProductInputAdapter($p,'KR',$parent))->get_product_input()->to_array();
        $products[]=$raw;
        $live[$key]=[
            'id'=>$p->get_id(),'sku'=>$p->get_sku('edit'),'price'=>$p->get_price(),
            'stock'=>$p->get_stock_status(),'active'=>$p->is_on_sale(),
            'visibility'=>$p->get_catalog_visibility(),'parent'=>$p->get_parent_id(),
            'start'=>$p->get_date_on_sale_from()?->getTimestamp(),
            'end'=>$p->get_date_on_sale_to()?->getTimestamp(),
        ];
        $include[]=$p->get_parent_id()?:$id;
    }
    $fields='id,permalink,sku,type,status,parent_id,catalog_visibility,regular_price,sale_price,date_on_sale_from_gmt,date_on_sale_to_gmt,stock_status,global_unique_id';
    $req=new WP_REST_Request('GET','/wc/v3/products');
    $req->set_query_params(['include'=>implode(',',array_unique($include)),'per_page'=>100,'_fields'=>$fields]);
    $guest=rest_do_request(clone $req)->get_status();
    wp_set_current_user(1);
    if (!current_user_can('manage_woocommerce') || !current_user_can('edit_products')) exit(1);
    $res=rest_filter_response_fields(rest_do_request($req),rest_get_server(),$req);
    $status=$res->get_status();
    if ($status!==200) exit(1);
    $data=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
    $admin=array_map(static fn($row)=>array_intersect_key($row,array_flip(explode(',',$fields))),$data);
    wp_set_current_user(0);
    $done=time();
    $orders=count(wc_get_orders(['limit'=>1,'return'=>'ids']));
    return compact('at','done','products','live','admin','guest','status','orders');
}
if ($input['op']==='mixSeed') ow_reply(mixed_seed());
if ($input['op']==='mixRead') ow_reply(mixed_snapshot($input['ids']));
exit(1);
