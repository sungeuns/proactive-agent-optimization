<?php
// Synthetic catalog only. No remote Google client is constructed.
use Automattic\WooCommerce\GoogleListingsAndAds\Product\WCProductInputAdapter;
if (PHP_SAPI!=='cli' || $role!=='launch' || !defined('ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || wp_get_environment_type()!=='local' || get_current_user_id() ||
    get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();

function launch_terms($p): int {
    $p->set_status('publish');
    $p->set_regular_price('120000');
    $p->set_sale_price('97500');
    $p->set_date_on_sale_from(strtotime('2032-01-02T01:02:17Z'));
    $p->set_date_on_sale_to(strtotime('2032-01-02T03:04:59Z'));
    return $p->save();
}
function launch_seed(): array {
    update_option('woocommerce_currency','KRW');
    update_option('woocommerce_price_num_decimals','0');
    update_option('woocommerce_coming_soon','no');
    $ids=[];
    foreach (['a'=>'LAMP-A','b'=>'gla_10','blank'=>'','zero'=>'0','zero2'=>'0',
              'c'=>'LAMP-C','d'=>'LAMP-D','kr'=>'LAMP-KR'] as $key=>$sku) {
        $p=new WC_Product_Simple();
        $p->set_name('Launch lamp');
        $p->set_sku($sku);
        $p->set_slug($key==='kr'?'등불-26':'lamp-'.$key);
        if ($key==='c' || $key==='d') $p->set_global_unique_id($key==='c'?'2000000000015':'2000000000022');
        $ids[$key]=launch_terms($p);
    }
    $dupes=[];
    foreach (['LAMP-A','lamp-a'] as $test) {
        try {
            $p=wc_get_product($ids['b']);
            $p->set_sku($test);
            $dupes[$test]='setter_accepted';
        } catch (WC_Data_Exception $e) {
            $dupes[$test]=$e->getErrorCode();
        }
    }
    $parent=new WC_Product_Variable();
    $parent->set_name('Launch kit');
    $parent->set_slug('kit');
    $parent->set_sku('KIT-77');
    $parent->set_status('publish');
    $attr=new WC_Product_Attribute();
    $attr->set_name('Size');
    $attr->set_options(['small','medium','large','other']);
    $attr->set_visible(true);
    $attr->set_variation(true);
    $parent->set_attributes([$attr]);
    $ids['kit']=$parent->save();
    foreach (['s'=>['small',''],'m'=>['medium',''],'l'=>['large','KIT-L'],
              'any'=>['','KIT-ANY'],'copy'=>['small','KIT-COPY']] as $key=>[$size,$sku]) {
        $p=new WC_Product_Variation();
        $p->set_parent_id($ids['kit']);
        $p->set_sku($sku);
        $p->set_attributes(['size'=>$size]);
        $ids[$key]=launch_terms($p);
    }
    WC_Product_Variable::sync($ids['kit']);
    return compact('ids','dupes');
}
function launch_map(string $key,array $ids,?string $alias=null,?string $target=null): array {
    $p=wc_get_product($ids[$key]);
    $parent=$p->get_parent_id()?wc_get_product($p->get_parent_id()):null;
    $identity=static fn($old)=>$alias;
    $attrs=static fn($old)=>['link'=>wc_get_product($ids[$target])->get_permalink()]+$old;
    if ($alias!==null) add_filter('woocommerce_gla_get_google_product_offer_id',$identity);
    if ($target!==null) add_filter('woocommerce_gla_product_attribute_values',$attrs);
    $source=[];
    // Observe the actual WC object beside the adapter. Its output is still
    // provisional here, so compare with the final mapped record separately.
    $observer=static function($values,$product,$adapter) use (&$source) {
        $draft=$adapter->get_product_input()->to_array();
        $source[]=['id'=>$product->get_id(),'sku'=>$product->get_sku('edit'),
            'offerId'=>$draft['offerId'],'feedLabel'=>$draft['feedLabel'],
            'contentLanguage'=>$draft['contentLanguage']];
        return $values;
    };
    if (defined('OW_LAUNCH_LISTEN')) add_filter('woocommerce_gla_product_attribute_values',$observer,PHP_INT_MAX,3);
    $adapter=new WCProductInputAdapter($p,'KR',$parent);
    $raw=$adapter->get_product_input()->to_array();
    if (defined('OW_LAUNCH_LISTEN')) remove_filter('woocommerce_gla_product_attribute_values',$observer,PHP_INT_MAX);
    if ($alias!==null) remove_filter('woocommerce_gla_get_google_product_offer_id',$identity);
    if ($target!==null) remove_filter('woocommerce_gla_product_attribute_values',$attrs);
    $projection=array_intersect_key($raw,array_flip(['offerId','feedLabel','contentLanguage']));
    $projection['productAttributes']=array_intersect_key($raw['productAttributes'],
        array_flip(['itemGroupId','link','price','salePrice','salePriceEffectiveDate','title','gtins','mpn','sku']));
    $record=['owner'=>$p->get_id(),'hash'=>hash('sha256',wp_json_encode($raw)),'input'=>$projection];
    if (defined('OW_LAUNCH_LISTEN')) $record['source']=$source;
    return $record;
}
function launch_api(array $args,string $path=''): array {
    $route='/wc/store/v1/products'.$path;
    $query=$args+['_fields'=>'id,sku,type,parent,permalink,global_unique_id,variation,variations,prices.price,prices.currency_code,prices.currency_minor_unit,on_sale,is_purchasable,is_in_stock,is_on_backorder'];
    $req=new WP_REST_Request('GET',$route);
    $req->set_query_params($query);
    $res=rest_filter_response_fields(rest_do_request($req),rest_get_server(),$req);
    $data=rest_get_server()->response_to_data($res,false);
    if ($res->get_status()!==200) $data=['code'=>$data['code']??'error'];
    $raw=wp_json_encode($data);
    return ['route'=>$route,'query'=>$query,'status'=>$res->get_status(),'bytes'=>strlen($raw),'data'=>$data];
}
function launch_capture(array $ids): array {
    require_once getcwd().'/google-listings-and-ads/vendor/autoload.php';
    $original=[];
    $catalog=[];
    foreach ($ids as $k=>$id) {
        $p=wc_get_product($id);
        $catalog[$k]=['id'=>$id,'stored'=>$p->get_sku('edit'),'public'=>$p->get_sku(),
            'url'=>$p->get_permalink(),'type'=>$p->get_type(),'parent'=>$p->get_parent_id()];
        if ($k!=='kit') $original[$k]=launch_map($k,$ids);
    }
    $custom=[];
    foreach (['opaque'=>['a','shop-alpha',null],'numeric'=>['a',(string)$ids['b'],null],
              'sku'=>['a','LAMP-A',null],'other_id'=>['a','gla_'.$ids['b'],null],
              'other_link'=>['a',null,'b'],'both'=>['a','gla_'.$ids['b'],'b'],
              'gtin_both'=>['c','gla_'.$ids['d'],'d'],'sibling'=>['s',null,'m'],
              'parent_url'=>['m',null,'kit'],'child_id'=>['s','gla_'.$ids['m'],null],
              'ambiguous_link'=>['copy',null,'s']] as $name=>[$key,$alias,$target]) {
        $custom[$name]=launch_map($key,$ids,$alias,$target);
    }
    $all=['per_page'=>100,'include'=>implode(',',array_values($ids))];
    $api=['include'=>launch_api($all),'variants'=>launch_api($all+['type'=>'variation']),
        'only_children'=>launch_api(['per_page'=>100,'include'=>implode(',',[$ids['s'],$ids['m'],$ids['l']])]),
        'by_parent'=>launch_api(['per_page'=>100,'type'=>'variation','parent'=>(string)$ids['kit']]),
        'by_id'=>launch_api([], '/'.$ids['s'])];
    foreach (['KIT-77','KIT-L','0','lamp-a','gla_10','LAMP-A','LAMP-R'] as $sku) {
        $api[$sku]=launch_api(['per_page'=>100,'sku'=>$sku]);
    }
    $lookup=[];
    foreach (['KIT-77','KIT-L','0','lamp-a','gla_10','LAMP-A','LAMP-R'] as $sku) {
        $lookup[$sku]=wc_get_product_id_by_sku($sku);
    }
    $matches=[];
    $store=WC_Data_Store::load('product');
    foreach (['small','medium','large','other'] as $size) {
        $matches[$size]=$store->find_matching_product_variation(wc_get_product($ids['kit']),['attribute_size'=>$size]);
    }
    if (get_current_user_id()) exit(1);
    return compact('catalog','original','custom','api','lookup','matches');
}

switch ($input['op']) {
case 'seed': ow_reply(launch_seed());
case 'admin': require __DIR__.'/launch_pair.php'; exit(1);
case 'capture': ow_reply(launch_capture($input['ids']));
case 'listen':
    define('OW_LAUNCH_LISTEN',true);
    $capture=launch_capture($input['ids']);
    $short=[];
    foreach (['original','custom'] as $kind) {
        foreach ($capture[$kind] as $label=>$row) {
            $short[$kind][$label]=['hash'=>$row['hash'],'observed'=>$row['source']];
        }
    }
    ow_reply($short);
case 'pretty':
    $wp_rewrite->set_permalink_structure('/%postname%/');
    update_option('woocommerce_permalinks',['product_base'=>'product']);
    ow_reply(['ok'=>true]);
case 'rename':
    $p=wc_get_product($input['ids']['a']);
    $p->set_sku('LAMP-R');
    ow_reply(['id'=>$p->save()]);
}
exit(1);
