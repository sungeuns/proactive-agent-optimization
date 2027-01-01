<?php
// Temporary WP frontend and real guest Store API. No outside data or accounts.
if (PHP_SAPI!=='cli' || $role!=='badge' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type()!=='local') exit(1);
function first_ok($value){
    if(!$value)throw new RuntimeException("bad badge fixture at ".debug_backtrace(DEBUG_BACKTRACE_IGNORE_ARGS,1)[0]['line']);
}
function first_user(){
    wp_set_current_user(get_user_by('login','local-operator')->ID);
    first_ok(current_user_can('manage_woocommerce'));
}
$op=$input['op'];
if ($op==='seed') {
    first_user();
    foreach(['currency'=>'KRW','price_num_decimals'=>'0','price_thousand_sep'=>',','coming_soon'=>'no',
        'enable_coupons'=>'no','ship_to_countries'=>'disabled','calc_taxes'=>'no'] as $name=>$v)update_option('woocommerce_'.$name,$v);
    $p=new WC_Product_Simple();
    $p->set_sku('OW-D');
    $p->set_name('모닝 캔버스 가방');
    $p->set_status('publish');
    $p->set_regular_price('105000');
    $p->set_price('105000');
    $p->set_tax_status('none');
    $p->set_virtual(true);
    $p->set_stock_status('instock');
    $p->set_short_description('<p>매일 들기 좋은 가벼운 면 가방입니다.</p>');
    $p->set_description('<p>작은 소지품을 넣을 수 있는 안주머니와 폭이 넓은 손잡이가 있습니다. 색상은 모래색입니다.</p>');
    $id=$p->save();
    first_ok($id>0);
    ow_reply(['id'=>$id,'theme'=>get_stylesheet(),'price'=>(int)$p->get_price()]);
}
$id=wc_get_product_id_by_sku('OW-D');
$p=wc_get_product($id);
first_ok($p && $p->get_sku()==='OW-D');
if ($op==='write') {
    first_user();
    $p->set_regular_price((string)$input['price']);
    $p->set_price((string)$input['price']);
    $mode=$input['mode'];
    $markup=$input['markup'];
    if($mode==='filtered')$markup=wp_kses_post($markup);
    if($mode!=='keep'){
        $p->set_short_description('<p>매일 들기 좋은 가벼운 면 가방입니다.</p>'.($mode==='body'?'':$markup));
        $p->set_description('<p>작은 소지품을 넣을 수 있는 안주머니와 폭이 넓은 손잡이가 있습니다. 색상은 모래색입니다.</p>'.($mode==='body'?$markup:''));
    }
    first_ok($p->save()===$id);
    ow_reply(['id'=>$id,'price'=>(int)wc_get_product($id)->get_price()]);
}
if ($op==='auto') require __DIR__.'/trial.php';
if ($op==='read'){
    $res=rest_do_request(new WP_REST_Request('GET','/wc/store/v1/products/'.$id));
    $doc=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
    first_ok($res->get_status()===200 && $doc['sku']==='OW-D');
    $api=['description'=>$doc['description'],'short'=>$doc['short_description'],
        'price'=>(int)$doc['prices']['price'],'currency'=>$doc['prices']['currency_code'],
        'stock'=>$doc['is_in_stock'],'extension'=>$doc['extensions']['offerwatch-firstbadge']??null];
    ow_reply(['api'=>$api,'savedShort'=>$p->get_short_description('edit'),'savedLong'=>$p->get_description('edit')]);
}
if ($op!=='page')exit(1);
$url=get_permalink($id);
first_ok(str_starts_with($url,WP_HOME.'/?'));
$_SERVER['REQUEST_URI']=substr($url,strlen(WP_HOME));
$_SERVER['QUERY_STRING']=wp_parse_url($url,PHP_URL_QUERY);
parse_str($_SERVER['QUERY_STRING'],$_GET);
$_REQUEST=$_GET;
add_filter('wp_using_themes','__return_true');
$tpl=null;
add_action('wp_before_include_template',static function($file) use (&$tpl){$tpl=basename($file);});
wp();
first_ok(is_product() && !is_404() && get_queried_object_id()===$id);
ob_start();
require ABSPATH.WPINC.'/template-loader.php';
$html=ob_get_clean();
first_ok($tpl && str_contains($html,'</html>') && !get_current_user_id());
ow_reply(['theme'=>get_stylesheet(),'template'=>$tpl,'price'=>(int)wc_get_product($id)->get_price(),'bytes'=>strlen($html),'html'=>$html]);
