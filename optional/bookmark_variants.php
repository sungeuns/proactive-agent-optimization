<?php
/** Never called by a web request. Only the isolated BED fixture is accepted. */
if (PHP_SAPI !== 'cli' || $role !== 'bookmark_variants' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() || $_COOKIE ||
    wp_get_environment_type() !== 'local') exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();

function bm_check($ok) {
    if (!$ok) throw new RuntimeException('Unexpected BED fixture');
}
function bm_public(string $suffix, array $params=[]): array {
    $r = new WP_REST_Request('GET','/wc/store/v1/products'.$suffix);
    $r->set_query_params($params);
    $reply=rest_do_request($r);
    $raw=json_decode(wp_json_encode($reply->get_data()),true,64,JSON_THROW_ON_ERROR);
    bm_check($reply->get_status()===200);
    $out=[];
    foreach ($suffix===''?$raw:[$raw] as $row) {
        $v=array_intersect_key($row,array_flip(['id','parent','sku','type','permalink','attributes',
            'variations','variation','prices','is_in_stock','is_purchasable','is_on_backorder']));
        $v['prices']=array_intersect_key($v['prices'],array_flip(['price','currency_code','currency_minor_unit','price_range']));
        $out[]=$v;
    }
    return $out;
}
bm_check(get_option('active_plugins')===['woocommerce/woocommerce.php']);
$parent=wc_get_product_id_by_sku('BED');
$p=wc_get_product($parent);
bm_check($p && $p->is_type('variable'));
$kids=$p->get_children();
sort($kids);
bm_check(count($kids)===3);
[$s,$q,$k]=$kids;
if ($input['op']==='update') {
    $stage=$input['stage'];
    bm_check(in_array($stage,['shipping','eligible','empty','changed','moved','pretty'],true));
    $queen=wc_get_product($q);
    $single=wc_get_product($s);
    $queen->set_price($stage==='shipping'?'90000':'85000');
    $queen->set_regular_price($stage==='shipping'?'90000':'85000');
    $queen->set_stock_status($stage==='empty'?'outofstock':'instock');
    $single->set_attributes(['size'=>$stage==='changed'?'queen':'single']);
    $queen->set_attributes(['size'=>$stage==='changed'?'single':'queen']);
    if ($stage==='moved' || $stage==='pretty') {
        // Move the original SKU to a sibling, then restore it for the pretty-link test.
        $single->set_sku('BED-STAGING');
        $single->save();
        $queen->set_sku($stage==='moved'?'BED-SINGLE':'BED-QUEEN');
        $queen->save();
        $single->set_sku($stage==='moved'?'BED-QUEEN':'BED-SINGLE');
    }
    $queen->save();
    $single->save();
    WC_Product_Variable::sync($parent);
    wc_delete_product_transients($parent);
    if ($stage==='pretty') {
        $wp_rewrite->set_permalink_structure('/%postname%/');
        $wp_rewrite->flush_rules(false);
    }
    ow_reply(['updated'=>true]);
}
if ($input['op']==='read') {
    $query=['include'=>$kids,'per_page'=>3,'orderby'=>'include'];
    $rows=bm_public('',$query+['type'=>'variation']);
    $permalinks=array_map(fn($id)=>wc_get_product($id)->get_permalink(),$kids);
    $bySku=bm_public('',['type'=>'variation','sku'=>'BED-QUEEN']);
    // Render WooCommerce's native selector for the original size, then read
    // only the selected term and identity fields from the form's JSON.
    global $product;
    $product=$p;
    $_REQUEST=$_GET=['attribute_size'=>'queen'];
    ob_start();
    woocommerce_variable_add_to_cart();
    $html=ob_get_clean();
    $dom=new DOMDocument();
    bm_check($dom->loadHTML($html,LIBXML_NOERROR|LIBXML_NOWARNING|LIBXML_NONET));
    $selector=new DOMXPath($dom);
    $opt=$selector->query('//select[@name="attribute_size"]/option[@selected]');
    $form=$selector->query('//form[@data-product_variations]');
    bm_check($opt->length===1 && $form->length===1);
    $choices=json_decode($form->item(0)->getAttribute('data-product_variations'),true,64,JSON_THROW_ON_ERROR);
    $matches=[];
    foreach ($choices as $choice) {
        if ($choice['attributes']===['attribute_size'=>'queen']) $matches[]=$choice['variation_id'];
    }
    ow_reply(['parent'=>bm_public('/'.$parent)[0],'links'=>$permalinks,'children'=>$rows,
        'plain'=>bm_public('',$query),'direct'=>bm_public('/'.$q)[0], 'bySku'=>$bySku,
        'form'=>['selected'=>$opt->item(0)->getAttribute('value'),'ids'=>$matches]]);
}
exit(1);
