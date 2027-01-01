<?php
// Run WordPress as a guest in the empty temporary CLI lab, no network listener.
$lab = getenv('OW_LAB');
if (PHP_SAPI !== 'cli' || !preg_match('~^/tmp/ow-wc-[A-Za-z0-9_-]+$~D',$lab)
    || realpath($lab)!==$lab || (fileperms($lab)&0777)!==0700
    || getcwd()!==$lab.'/wordpress' || !is_file('wp-config.php')
    || !in_array($argv[1]??'', ['page','page-meta','page-api','page-extra','api','api-extra','draft','cart-draft'],true)
    || $_COOKIE || $_POST || $_GET) exit(2);
$mode=$argv[1];
$_SERVER['REQUEST_METHOD']='GET';
$_SERVER['HTTP_HOST']=$_SERVER['SERVER_NAME']='offerwatch.invalid';
$_SERVER['SERVER_PORT']=80;
$_SERVER['SERVER_PROTOCOL']='HTTP/1.1';
$_SERVER['SCRIPT_NAME']=$_SERVER['PHP_SELF']='/index.php';
$_SERVER['REQUEST_URI']='/';
$_SERVER['REMOTE_ADDR']='127.0.0.1';
define('WP_USE_THEMES',true);
require getcwd().'/wp-load.php';
if (WP_HOME!=='http://offerwatch.invalid' || ABSPATH!==$lab.'/wordpress/'
    || DB_HOST!=='localhost:'.$lab.'/store.sock' || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
    || wp_get_environment_type()!=='local' || !defined('OFFERWATCH_CHANGES')
    || time()>=OFFERWATCH_CHANGES['until'] || get_current_user_id() || $_COOKIE || $_POST
    || get_woocommerce_currency()!=='KRW' || wc_get_price_decimals()!==0) exit(2);
define('OW_FIELD_LAB',true);
$id=array_search('SKU0000',OFFERWATCH_CHANGES['items'],true);
if (!is_int($id) || wc_get_product($id)->get_sku()!=='SKU0000') exit(2);
if ($mode==='draft') {
    $user = get_user_by('login','lead-manager');
    if (!$user || !user_can($user,'edit_post',$id)) exit(2);
    wp_set_current_user($user->ID);
    $p=wc_get_product($id);
    $p->set_status('draft');
    $p->save();
    echo json_encode(['status'=>get_post_status($id)]);
    exit;
}
if ($mode==='cart-draft') {
    if (get_post_status($id)!=='draft' || !WC()->cart->is_empty()) exit(2);
    $read=rest_do_request(new WP_REST_Request('GET','/wc/store/v1/cart'));
    $nonce=$read->get_headers()['Nonce'] ?? null;
    if ($read->get_status()!==200 || !$nonce) exit(2);
    $req=new WP_REST_Request('POST','/wc/store/v1/cart/add-item');
    $req->set_header('Nonce',$nonce);
    $req->set_header('Content-Type','application/json');
    $req->set_body(wp_json_encode(['id'=>$id,'quantity'=>1]));
    $reply=rest_do_request($req);
    $result=['status'=>$reply->get_status(),'empty'=>WC()->cart->is_empty(),
        'code'=>$reply->get_data()['code']??null];
    if (!get_current_user_id() && WC()->customer->get_id()===0) WC()->session->destroy_session();
    echo json_encode($result,JSON_THROW_ON_ERROR);
    exit;
}
define('OW_FIELD_META',in_array($mode,['page-meta','page-extra'],true));
define('OW_FIELD_API',in_array($mode,['page-api','page-extra','api-extra'],true));
if (OW_FIELD_META || OW_FIELD_API) require __DIR__.'/catch_field_woo_offer.php';
if (str_starts_with($mode,'api')) {
    $req=new WP_REST_Request('GET','/wc/store/v1/products/'.$id);
    $reply=rest_do_request($req);
    echo json_encode(['status'=>$reply->get_status(),'body'=>wp_json_encode($reply->get_data())],JSON_THROW_ON_ERROR);
    exit;
}
$slug=get_post_field('post_name',$id);
if (!is_string($slug) || !preg_match('/^[a-z0-9-]{1,96}$/D',$slug)) exit(2);
$_SERVER['QUERY_STRING']='product='.$slug;
$_SERVER['REQUEST_URI']='/?'.$_SERVER['QUERY_STRING'];
parse_str($_SERVER['QUERY_STRING'],$_GET);
$_REQUEST=$_GET;
$view=null;
add_action('wp_before_include_template',static function($file) use (&$view){$view=basename($file);});
wp();
ob_start();
require ABSPATH.WPINC.'/template-loader.php';
$html=ob_get_clean();
if (get_current_user_id() || !$view || !str_contains($html,'</html>')) exit(2);
echo json_encode(['status'=>is_404()?404:200,'theme'=>get_stylesheet(),'template'=>$view,
    'product'=>is_product() && get_queried_object_id()===$id, 'body'=>$html],JSON_THROW_ON_ERROR);
