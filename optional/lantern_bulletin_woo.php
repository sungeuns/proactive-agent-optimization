<?php
// Local WC product round trip for reviewed static lab strings only.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || getcwd() !== getenv('OW_LAB') || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL
    || WP_HOME !== 'http://offerwatch.invalid' || DB_HOST !== 'localhost:'.getcwd().'/store.sock'
    || ($GLOBALS['role']??null)!=='versions' || !isset($GLOBALS['input']['roundtrip'])) return;

add_action('wp_loaded', static function () {
    global $wpdb;
    if (get_current_user_id()!==0) throw new RuntimeException('CLI guest only');
    $args=$GLOBALS['input']['roundtrip'];
    $cases=$args['templates'];
    $item=wc_get_product($args['id']);
    if (!$item || $item->get_sku()!=='BEAM-17' || count($cases)!==34)
        throw new RuntimeException('Wrong synthetic cases');
    $rows=[];
    foreach ($cases as $t) {
        $names=OfferWatch\Bulletin\render($t,'BEAM-17','TEST6532',
            strtotime('2028-02-29 21:30:00 +0900'),str_contains($t,'{other}')?'FAKE3198':null,true);
        $sample=[];
        foreach ($names as $name=>$html) {
            $item->set_short_description($html);
            $id=$item->save();
            $stored=$wpdb->get_var($wpdb->prepare("SELECT post_excerpt FROM {$wpdb->posts} WHERE ID = %d",$id));
            clean_post_cache($id);
            $item=wc_get_product($id);
            if ($item->get_short_description('edit')!==$stored) throw new RuntimeException('Read-back failure');
            $rendered=apply_filters('woocommerce_short_description',$stored);
            $sample[$name]=['raw'=>$html,'kses'=>wp_kses_post($html),'stored'=>$stored,'rendered'=>$rendered];
        }
        $rows[]=$sample;
    }
    $body=wp_json_encode(['filtered'=>has_filter('excerpt_save_pre','wp_filter_post_kses')!==false,
        'rows'=>$rows],JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);
    if (file_put_contents(getcwd().'/product-roundtrip.json',$body)!==strlen($body))
        throw new RuntimeException('Write failure');
});
