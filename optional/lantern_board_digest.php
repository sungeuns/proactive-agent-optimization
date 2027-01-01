<?php
// No public endpoint. Runs only inside the disconnected fixture.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || getcwd() !== getenv('OW_LAB') || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL
    || WP_HOME !== 'http://offerwatch.invalid' || DB_HOST !== 'localhost:'.getcwd().'/store.sock'
    || ($GLOBALS['role']??null)!=='versions' || !isset($GLOBALS['input']['digest'])) return;
add_action('wp_loaded', static function() {
    $r=$GLOBALS['input']['digest'];
    $state=get_option('ow_window');
    $page=(int)get_option('ow_board');
    $catalog=$state['ids'];
    $pid=$state['pid'];
    if (get_current_user_id()!==0 || count($catalog)!==442 || $catalog[220]!==$pid
        || wc_get_product($pid)->get_sku()!=='BEAM-17' || !$page || get_post_type($page)!=='page'
        || get_post_field('post_name',$page)!=='ow-public') throw new RuntimeException('Unexpected fixture');
    $clock=static fn()=>(int)floor(microtime(true)*1000);
    $start=$clock();
    if (isset($r['html'])) {
        $html=$r['html'];
        if (strlen($html)>65000 || !str_starts_with($html,'<h2>공개 쿠폰 ')
            || wp_update_post(['ID'=>$page,'post_content'=>$html],true)!==$page)
            throw new RuntimeException('Write failure');
        $out=['saved'=>$page];
    } else {
        if (!in_array(count($r['lists']),[1,150],true)) throw new RuntimeException('List size');
        $rows=[];
        foreach ($r['lists'] as $members) {
            if (!$members || count(array_unique($members))!==count($members)
                || array_diff($members,$catalog)) throw new RuntimeException('Wrong products');
            if (isset($r['prior'])) {
                $code=$r['prior'];
                $c=new WC_Coupon(wc_get_coupon_id_by_code($code));
                if (!$c->get_id() || $c->get_code()!==strtolower($code)) throw new RuntimeException('Missing coupon');
                $end=$c->get_date_expires()->getTimestamp();
            } else {
                $code='';
                for ($j=0;$j<4;$j++) $code.=chr(random_int(65,90));
                $code.=sprintf('%04d',random_int(0,9999));
                if (wc_get_coupon_id_by_code($code)) throw new RuntimeException('Repeated code');
                $c=new WC_Coupon();
                $c->set_code(strtolower($code));
                $c->set_amount(10000);
                $c->set_discount_type('fixed_cart');
                $c->set_individual_use(true);
                $end=time()+(count($r['lists'])===150?3600:12);
                $c->set_date_expires($end);
            }
            $c->set_minimum_amount($r['denied']?104201:0);
            $c->set_product_ids($members);
            $saved=new WC_Coupon($c->save());
            if (!$saved->get_id() || $saved->get_product_ids()!==$members
                || $saved->get_date_expires()->getTimestamp()!==$end || $saved->get_amount()!=10000
                || $saved->get_code()!==strtolower($code)) throw new RuntimeException('Scope mismatch');
            $rows[]=compact('members','end','code');
        }
        $out=compact('rows');
    }
    $out['start']=$start;
    $out['finish']=$clock();
    $body=json_encode($out,JSON_THROW_ON_ERROR);
    if (file_put_contents(getcwd().'/digest.json',$body)!==strlen($body)) throw new RuntimeException('No result');
},35);
