<?php
// This controller is never copied to the plugin.
if (PHP_SAPI !== 'cli' || $role !== 'tag' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type() !== 'local') exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
if ($input['op']==='activate') {
    require_once ABSPATH.'wp-admin/includes/plugin.php';
    wp_set_current_user(get_user_by('login','local-operator')->ID);
    $result=activate_plugin('offerwatch-tag/offerwatch-tag.php');
    if (is_wp_error($result)) throw new RuntimeException('Activation failed');
    ow_reply(['enabled'=>true,'theme'=>get_stylesheet()]);
}
$id=$input['id'];
if (!is_int($id) || $id<10 || $id>36) exit(1);
$p=wc_get_product($id);
if (!$p || ($id<36 && sprintf('LOC%02d',$id-9)!==$p->get_sku())) exit(1);
if ($input['op']==='price') {
    if (!in_array($id,[34,35],true)) exit(1);
    wp_set_current_user(get_user_by('login','lead-manager')->ID);
    $p->set_sale_price($input['on']?'97000':'');
    $p->save();
    ow_reply(['price'=>(int)wc_get_product($id)->get_price()]);
}
if ($input['op']!=='page') exit(1);
$url=get_permalink($id);
if (!str_starts_with($url,WP_HOME.'/')) exit(1);
$test=$input['test']??'';
if ($test!=='off') {
    $approval=['items'=>[$id=>$test==='mismatch'?'X':$p->get_sku()],
        'profile'=>$test==='wrong'?'X':'KR-single-no-extras-v1','until'=>$input['until']];
    define('OFFERWATCH_TAG',$approval);
}
if ($test==='cookie') $_COOKIE['sample']='1';
if ($test==='logged') wp_set_current_user(get_user_by('login','local-operator')->ID);
if ($test==='auth') $_SERVER['HTTP_AUTHORIZATION']='test';
if ($test==='extra') add_filter('woocommerce_package_rates',static fn($r)=>$r);
if ($input['card']) $url=add_query_arg('ow_card','1',$url);
if ($test==='param') $url=add_query_arg('extra','1',$url);
$_SERVER['REQUEST_URI']=substr($url,strlen(WP_HOME));
$_SERVER['QUERY_STRING']=wp_parse_url($url,PHP_URL_QUERY)??'';
parse_str($_SERVER['QUERY_STRING'],$_GET);
$_REQUEST=$_GET;
add_filter('wp_using_themes','__return_true');
wp();
if (!is_product() || is_404() || get_queried_object_id()!==$id) exit(1);
ob_start();
require ABSPATH.WPINC.'/template-loader.php';
$html=ob_get_clean();
ow_reply(['html'=>$html,'path'=>$_SERVER['REQUEST_URI'],'header'=>did_action('wp_head')]);
