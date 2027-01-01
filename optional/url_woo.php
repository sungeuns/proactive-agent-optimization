<?php
// Observe the anonymous public surface of a temporary, loopback-free WordPress installation.
if (PHP_SAPI!=='cli' || !defined('ABSPATH') || ABSPATH!==getenv('OW_LAB').'/wordpress/') exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
if (get_current_user_id() || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || wp_get_environment_type()!=='local') exit(1);

function uw_seed(array $seeds): array {
    update_option('woocommerce_coming_soon','no');
    update_option('woocommerce_currency','KRW');
    update_option('woocommerce_price_num_decimals','0');
    $parent=wp_insert_term('Interior','product_cat',['slug'=>'home']);
    $child=wp_insert_term('Lighting','product_cat',['slug'=>'lighting','parent'=>$parent['term_id']]);
    $other=wp_insert_term('Spare','product_cat',['slug'=>'spare']);
    if (is_wp_error($child) || is_wp_error($other)) exit(1);
    $ids=[];
    foreach($seeds as $key=>$row) {
        $p=new WC_Product_Simple();
        $p->set_status('publish');
        $p->set_name('Lab lamp '.$key);
        $p->set_slug($row['slug']==='@id'?(string)$ids['ascii']:$row['slug']);
        $p->set_sku($row['sku']);
        $p->set_category_ids([$key==='collision'?$other['term_id']:$child['term_id']]);
        $p->set_tax_status('none');
        $p->set_regular_price('97000');
        $p->set_price('97000');
        $ids[$key]=$p->save();
    }
    $ordinary=wp_insert_post(['post_type'=>'page','post_status'=>'publish',
                 'post_title'=>'Unrelated page','post_name'=>'lamp-42'],true);
    if (is_wp_error($ordinary)) exit(1);
    update_option('uw_ordinary_page',$ordinary);
    return $ids;
}

function uw_run(array $input): array {
    global $wp_rewrite;
    switch ($input['op']) {
    case 'seed': return uw_seed($input['seeds']);
    case 'style':
        $wp_rewrite->set_permalink_structure('/%postname%/');
        $base=match($input['style']) {'normal'=>'product','category'=>'shop/%product_cat%'};
        update_option('woocommerce_permalinks',['product_base'=>$base]);
        return compact('base');
    case 'index':
        flush_rewrite_rules(false);
        $rows=[];
        foreach ($input['ids'] as $key=>$id){
            $p=wc_get_product($id);
            if (!$p || !$p->is_type('simple') || $p->get_status()!=='publish') exit(1);
            $rows[$key]=['id'=>$id,'slug'=>$p->get_slug(),'sku'=>$p->get_sku(),'url'=>get_permalink($id)];
        }
        return ['rows'=>$rows,'api'=>rest_url('wc/store/v1/products'),'root'=>rest_url(),
                'theme'=>wp_get_theme()->get_stylesheet(),'wp'=>get_bloginfo('version'),'woo'=>WC_VERSION,
                'page'=>get_permalink((int)get_option('uw_ordinary_page'))];
    case 'rename':
        $first=wc_get_product(wc_get_product_id_by_sku('L-ASCII'));
        $first->set_slug('retired-lamp');
        $first->save();
        $next=wc_get_product(wc_get_product_id_by_sku('L-DASHES'));
        $next->set_slug('lamp-42');
        $next->save();
        return [$first->get_id(),$next->get_id()];
    case 'rest':
        $meta=[];
        add_filter('rest_pre_serve_request',static function($served,$res,$req) use (&$meta){
            $meta=['status'=>$res->get_status(),'slug'=>$req->get_param('slug'),
                'headers'=>array_intersect_key($res->get_headers(),array_flip(['X-WP-Total','X-WP-TotalPages']))];
            return $served;
        },PHP_INT_MAX,3);
        // Keep WP::parse_request and core rewrite behavior. The normal callback dies
        // after serving JSON, so invoke its serving step below and collect the body.
        remove_action('parse_request','rest_api_loaded');
        $GLOBALS['wp']->parse_request();
        $route=untrailingslashit($GLOBALS['wp']->query_vars['rest_route'] ?? '');
        if (!preg_match('~^/(?:wc/store/v1/products|wp/v2/product)(?:/[0-9a-z%가-힣-]+)?$~iuD',$route))
            throw new RuntimeException('Unexpected REST path '.$route);
        if (!defined('REST_REQUEST')) define('REST_REQUEST',true);
        ob_start();
        rest_get_server()->serve_request($route);
        $body=ob_get_clean();
        if (!$meta || get_current_user_id()) exit(1);
        return $meta+['route'=>$route,'bytes'=>strlen($body),'rows'=>json_decode($body,true,64,JSON_THROW_ON_ERROR)];
    }
    exit(1);
}

if ($input['op']==='page') {
    add_filter('wp_using_themes','__return_true');
    add_filter('wp_redirect',static function($url,$status){
        ob_end_clean();
        ow_reply(['status'=>$status,'redirect'=>$url]);
    },PHP_INT_MAX,2);
    wp();
    $uw_id=get_queried_object_id();
    $uw_status=is_404()?404:200;
    $uw_product=is_product();
    $uw_match=$GLOBALS['wp']->matched_query;
    ob_start();
    require ABSPATH.WPINC.'/template-loader.php';
    $uw_html=ob_get_clean();
    if (get_current_user_id() || !str_contains($uw_html,'</html>')) exit(1);
    ow_reply(['status'=>$uw_status,'id'=>$uw_id,'product'=>$uw_product,'query'=>$uw_match,'html'=>$uw_html]);
}
