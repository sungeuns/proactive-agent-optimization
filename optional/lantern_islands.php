<?php
// Installer for a fresh private fixture. No request selects a policy or command.
$base=getenv('OW_LAB');
if (!$base || !defined('ABSPATH') || ABSPATH !== $base.'/wordpress/'
    || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL || WP_ENVIRONMENT_TYPE!=='local'
    || WP_HOME !== 'http://offerwatch.invalid' || DB_HOST !== 'localhost:'.$base.'/store.sock') return;
if (is_file($base.'/return-policy.json')) {
    $profile=json_decode(file_get_contents($base.'/return-policy.json'),true,12,JSON_THROW_ON_ERROR);
    if ($profile) {
        $profile['page']=(int)get_option('ow_return_pages')[1]['page'];
        $profile['slug']='ow-copy';
        define('OFFERWATCH_ISLANDS',$profile);
        if (is_file($base.'/verify-islands')) define('OFFERWATCH_ISLANDS_RECHECK',true);
    }
}
if (PHP_SAPI!=='cli' || getcwd()!==$base || ($GLOBALS['role']??null)!=='versions'
    || !isset($GLOBALS['input']['islands'])) return;

add_action('wp_loaded',static function() {
    $r=$GLOBALS['input']['islands'];
    $clock=static fn()=>(int)floor(microtime(true)*1000);
    $start=$clock();
    $state=get_option('ow_window');
    $ids=$state['ids'];
    $pid=$state['pid'];
    if (get_current_user_id()!==0 || count($ids)!==442 || $ids[220]!==$pid || !get_option('ow_return_pages')
        || wc_get_product($pid)->get_sku()!=='BEAM-17') throw new RuntimeException('Wrong shop');
    $op=$r['op'];
    $out=['action'=>$op];
    if ($op==='install') {
        require_once ABSPATH.'wp-admin/includes/plugin.php';
        $plugin='offerwatch-islands/offerwatch-islands.php';
        if (activate_plugin($plugin)!==null || !is_plugin_active($plugin)) throw new RuntimeException('Activation failed');
    } elseif ($op==='build') {
        \OfferWatch\Islands\build(OFFERWATCH_ISLANDS);
        $opt=get_option(\OfferWatch\Islands\INDEX);
        $out['bytes']=strlen(serialize($opt));
        $out['rows']=count($opt['hashes']);
    } elseif ($op==='static') {
        $page=(int)get_option('ow_board');
        $html=$r['html'];
        if (!$page || get_post_field('post_name',$page)!=='ow-public' || strlen($html)>65000
            || ($html!=='' && !str_starts_with($html,'<h2>공개 쿠폰 ') && !str_starts_with($html,\OfferWatch\Islands\WARNING))
            || wp_update_post(['ID'=>$page,'post_content'=>$html],true)!==$page)
            throw new RuntimeException('Static publication failed');
        $out['page']=$page;
    } elseif ($op==='oversize') {
        update_post_meta($ids[0],'ow_oversize',str_repeat('A',4421));
    } elseif ($op==='restore') {
        delete_post_meta($ids[0],'ow_oversize');
    } elseif ($op==='clear') {
        delete_option(\OfferWatch\Islands\INDEX);
    } else throw new RuntimeException('Unknown action');
    $out['start']=$start;
    $out['finish']=$clock();
    $body=json_encode($out,JSON_THROW_ON_ERROR);
    if (file_put_contents(getcwd().'/islands-log.json',$body)!==strlen($body)) throw new RuntimeException('No trace');
},35);
