<?php
// Exercise native WooCommerce persistence only in the private local CLI fixture.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || getcwd() !== getenv('OW_LAB') || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL
    || WP_HOME !== 'http://offerwatch.invalid' || DB_HOST !== 'localhost:'.getcwd().'/store.sock'
    || ($GLOBALS['role']??null)!=='versions' || !isset($GLOBALS['input']['channel'])) return;

add_action('wp_loaded', static function () {
    if (get_current_user_id()!==0) throw new RuntimeException('Guest only');
    $req=$GLOBALS['input']['channel'];
    $p=wc_get_product($req['id']);
    if (!$p || !in_array($p->get_sku(),['UTC','BEAM-17'],true)) throw new RuntimeException('Seed only');
    if (isset($req['zone'])) {
        if (!in_array($req['zone'],['Asia/Seoul','UTC','America/New_York'],true)) throw new RuntimeException('Zone');
        update_option('timezone_string',$req['zone']);
        $p->set_sku('BEAM-17');
        $ids=[$p->save()];
        for ($k=1;$k<=$req['extras'] && $k<=100;$k++) {
            $x=new WC_Product_Simple();
            $x->set_sku('TEA-'.$k);
            $x->set_name('Tea '.$k);
            $x->set_regular_price((string)(10000+$k));
            $x->set_short_description('<p>이번 달 찻잎 '.$k.'번입니다.</p>');
            $x->set_status('publish');
            $ids[]=$x->save();
        }
        $out=compact('ids');
    } else {
        $publication=json_decode(file_get_contents(getcwd().'/published.json'),true,16,JSON_THROW_ON_ERROR);
        $html=$publication['body'][$req['form']];
        $p->set_short_description($html);
        $id=$p->save();
        $saved=(int)floor(microtime(true)*1000);
        $post=get_post($id);
        $out=['saved'=>$saved,'local'=>$post->post_modified,'utc'=>$post->post_modified_gmt,
            'stored'=>$post->post_excerpt];
    }
    $json=json_encode($out,JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);
    if (file_put_contents(getcwd().'/channel.json',$json)!==strlen($json)) throw new RuntimeException('Write failed');
},25);
