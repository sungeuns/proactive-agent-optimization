<?php
// Fixed synthetic products on the temporary WordPress instance, without external HTTP.
if (PHP_SAPI !== 'cli' || $role !== 'doorway' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type() !== 'local') exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();

$op = $input['op'];
if ($op === 'enable') {
    require_once ABSPATH.'wp-admin/includes/plugin.php';
    wp_set_current_user(get_user_by('login','local-operator')->ID);
    foreach (['signpost','doorway'] as $tag) {
        $result = activate_plugin("offerwatch-$tag/offerwatch-$tag.php");
        if (is_wp_error($result)) throw new RuntimeException('Activation failed');
    }
    if (!empty($input['pretty'])) {
        $wp_rewrite->set_permalink_structure('/%postname%/');
        $wp_rewrite->flush_rules(false);
    }
    ow_reply(['enabled'=>true]);
}
if ($op === 'refresh') {
    // Rebuild after WooCommerce has registered products with the new structure.
    $wp_rewrite->flush_rules(false);
    ow_reply(['refreshed'=>true]);
}
$mode = $input['mode'] ?? 'base';
if ($mode === 'inline' || $mode === 'link') {
    define('OFFERWATCH_DOORWAY', $mode === 'inline' ? true : 'link');
}
if (!empty($input['cookie'])) $_COOKIE['test']='1';
if (!empty($input['login'])) wp_set_current_user(get_user_by('login','local-operator')->ID);
if ($op === 'doc') {
    $req = new WP_REST_Request('GET', '/offerwatch/v1/doorway');
    $query = wp_parse_url(rest_url('offerwatch/v1/doorway'), PHP_URL_QUERY) ?? '';
    parse_str($query, $args);
    if (!empty($input['filter'])) $args['sku']='DP01';
    $req->set_query_params($args);
    $res = rest_do_request($req);
    ow_reply(['status'=>$res->get_status(),'data'=>$res->get_data(),
        'cache'=>$res->get_headers()['Cache-Control'] ?? '', 'bytes'=>strlen(wp_json_encode($res->get_data()))]);
}
$idx = $input['index'] ?? null;
if (!is_int($idx) || $idx<0 || $idx>11) exit(1);
$sku = sprintf('DP%02d', $idx+1);
$id = wc_get_product_id_by_sku($sku);
$p = wc_get_product($id);
if (!$p || $p->get_sku() !== $sku) exit(1);
if ($op === 'change') {
    $price = $input['price'];
    if (!in_array($price,[99999,100000,150000],true)) exit(1);
    $p->set_sale_price($price===150000 ? '' : (string)$price);
    $p->set_price((string)$price);
    $p->set_stock_status(!empty($input['missing']) ? 'outofstock' : 'instock');
    $p->save();
    ow_reply(['sku'=>$sku,'unit'=>(int)$p->get_price(),'stock'=>$p->is_in_stock()]);
}
if ($op !== 'page') exit(1);
$url = get_permalink($id);
if (!str_starts_with($url, WP_HOME.'/')) exit(1);
$_SERVER['REQUEST_URI'] = substr($url,strlen(WP_HOME));
$_SERVER['QUERY_STRING'] = wp_parse_url($url,PHP_URL_QUERY) ?? '';
parse_str($_SERVER['QUERY_STRING'],$_GET);
$_REQUEST = $_GET;
add_filter('wp_using_themes','__return_true');
wp();
if (!is_product() || is_404() || get_queried_object_id() !== $id) {
    throw new RuntimeException('Unexpected synthetic query for '.$url);
}
ob_start();
require ABSPATH.WPINC.'/template-loader.php';
$html = ob_get_clean();
if (!str_contains($html,'</html>') || !did_action('wp_head')) exit(1);
ow_reply(['html'=>$html, 'url'=>$url,'bytes'=>strlen($html)]);
