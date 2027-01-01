<?php
// CLI only. Two throwaway installations. Never resolve a URL supplied by a page.
if (PHP_SAPI !== 'cli' || $role !== 'signpost' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type() !== 'local') exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();

$op = $input['op'];
if ($op === 'enable') {
    require_once ABSPATH.'wp-admin/includes/plugin.php';
    wp_set_current_user(get_user_by('login','local-operator')->ID);
    $result = activate_plugin('offerwatch-signpost/offerwatch-signpost.php');
    if (is_wp_error($result)) throw new RuntimeException('Signpost activation failed');
    update_option('woocommerce_feature_ucp_enabled','yes');
    if (!empty($input['pretty'])) {
        $wp_rewrite->set_permalink_structure('/%postname%/');
        $wp_rewrite->flush_rules(false);
    }
    ow_reply(['enabled'=>true]);
}
if ($op === 'profile') {
    $_SERVER['REQUEST_URI'] = '/.well-known/ucp';
    do_action_ref_array('parse_request', [&$GLOBALS['wp']]);
    ow_reply(['absent'=>true]);
}
if (!empty($input['broad'])) define('OFFERWATCH_SIGNPOST_STORE', true);
if (!empty($input['cookie'])) $_COOKIE['trial'] = '1';
if (!empty($input['login'])) wp_set_current_user(get_user_by('login','local-operator')->ID);
if ($op === 'page') {
    $id = get_option('ow_batch_ids')[$input['index']];
    $url = get_permalink($id);
    if (!str_starts_with($url, WP_HOME.'/')) exit(1);
    $_SERVER['REQUEST_URI'] = substr($url,strlen(WP_HOME));
    $_SERVER['QUERY_STRING'] = wp_parse_url($url,PHP_URL_QUERY) ?? '';
    parse_str($_SERVER['QUERY_STRING'],$_GET);
    $_REQUEST = $_GET;
    add_filter('wp_using_themes','__return_true');
    wp();
    if (!is_product() || is_404() || get_queried_object_id() !== $id) exit(1);
    ob_start();
    require ABSPATH.WPINC.'/template-loader.php';
    $html = ob_get_clean();
    if (!str_contains($html,'</html>') || !did_action('wp_head')) exit(1);
    ow_reply(['html'=>$html, 'url'=>$url,'theme'=>wp_get_theme()->get_stylesheet()]);
}
if ($op === 'doc') {
    $req = new WP_REST_Request('GET', '/offerwatch/v1/signpost');
    $query = wp_parse_url(rest_url('offerwatch/v1/signpost'), PHP_URL_QUERY) ?? '';
    parse_str($query, $args);
    if (!empty($input['filter'])) $args['sku'] = 'OW-0';
    $req->set_query_params($args);
} elseif ($op === 'lookup') {
    $req = new WP_REST_Request('POST', '/wc/ucp/v1/catalog/lookup');
    $req->set_header('Content-Type', 'application/json');
    $req->set_header('UCP-Agent', 'version="2026-04-08"');
    $req->set_body(wp_json_encode(['ids'=>$input['ids']]));
} else exit(1);
$res = rest_do_request($req);
ow_reply(['status'=>$res->get_status(),'data'=>$res->get_data(),
    'cache'=>$res->get_headers()['Cache-Control'] ?? '', 'bytes'=>strlen(wp_json_encode($res->get_data()))]);
