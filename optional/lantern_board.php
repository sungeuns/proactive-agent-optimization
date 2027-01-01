<?php
// Offline, disposable, CLI-only store. No production hooks.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || getcwd() !== getenv('OW_LAB') || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL
    || WP_HOME !== 'http://offerwatch.invalid' || DB_HOST !== 'localhost:'.getcwd().'/store.sock'
    || ($GLOBALS['role']??null)!=='versions' || !isset($GLOBALS['input']['board'])) return;

add_action('wp_loaded', static function () {
    global $wpdb;
    $r=$GLOBALS['input']['board'];
    $role=$r['role'];
    $state=get_option('ow_window');
    $ids=$state['ids'];
    $pid=$state['pid'];
    $clock=static fn()=>(int)floor(microtime(true)*1000);
    if (get_current_user_id()!==0 || count($ids)!==442 || $ids[220]!==$pid
        || wc_get_product($pid)->get_sku()!=='BEAM-17') throw new RuntimeException('Unexpected fixture');
    $page=(int)get_option('ow_board');
    if (!$page) {
        if ($role!=='clear') throw new RuntimeException('No page');
        $page=wp_insert_post(['post_type'=>'page','post_status'=>'publish','post_title'=>'쿠폰 안내',
            'post_name'=>'ow-public','post_content'=>''],true);
        if (is_wp_error($page) || !$page) throw new RuntimeException('No page');
        add_option('ow_board',$page);
    }
    if (get_post_type($page)!=='page' || get_post_status($page)!=='publish' || get_post_field('post_name',$page)!=='ow-public')
        throw new RuntimeException('Page mismatch');

    if ($role==='clear') {
        if (wp_update_post(['ID'=>$page,'post_content'=>''],true)!==$page)
            throw new RuntimeException('Clear failed');
        $item=wc_get_product($pid);
        $item->set_short_description('');
        $item->save();
        $out=['page'=>$page,'link'=>get_permalink($page)];
    } elseif ($role==='issue') {
        if (!in_array($r['n'],[1,10,100,442],true) || !in_array($r['life'],[4,12],true)) throw new RuntimeException('Bad arm');
        $targets=array_slice(array_values(array_diff($ids,[$pid])),0,$r['n']-1);
        $targets[]=$pid;
        sort($targets,SORT_NUMERIC);
        $code='';
        for ($j=0;$j<4;$j++) $code.=chr(random_int(65,90));
        $code.=sprintf('%04d',random_int(0,9999));
        if (wc_get_coupon_id_by_code($code)) throw new RuntimeException('Collision');
        $c=new WC_Coupon();
        $c->set_code(strtolower($code));
        $c->set_discount_type('fixed_cart');
        $c->set_amount(10000);
        $c->set_individual_use(true);
        $c->set_minimum_amount($r['denied']?104201:0);
        $c->set_product_ids($targets);
        $start=$clock();
        $end=intdiv($start,1000)+$r['life'];
        $c->set_date_expires($end);
        $saved=new WC_Coupon($c->save());
        if (!$saved->get_id() || $saved->get_product_ids()!==$targets
            || $saved->get_date_expires()->getTimestamp()!==$end || $saved->get_amount()!=10000
            || $saved->get_code()!==strtolower($code)) throw new RuntimeException('Coupon not saved');
        $issued=$clock();
        $out=compact('start','end','targets','code','issued');
    } elseif (in_array($role,['items','page','alternate'],true)) {
        $data=json_decode(file_get_contents(getcwd().'/board-issue.json'),true,16,JSON_THROW_ON_ERROR);
        $targets=$data['targets'];
        $code=$data['code'];
        $end=$data['end'];
        $isPage=$role!=='items';
        $marked=$role==='alternate'?!$r['marked']:$r['marked'];
        $order=array_values(array_diff($targets,[$pid]));
        $pos=$r['pos'];
        if ($pos<0 || $pos>count($order)) throw new RuntimeException('Position');
        array_splice($order,$pos,0,[$pid]);
        // Both writers use the same synthetic in-memory merchant catalog.
        $lookup=[];
        foreach ($ids as $i=>$id) $lookup[$id]=$id===$pid?'BEAM-17':'TEA-'.($i+1);
        $render=static function ($items) use ($lookup,$code,$marked,$end) {
            $mark=$marked?' data-ow-code':'';
            $stamp=gmdate('Y-m-d H:i:s',$end+32400).' KST';
            $html="<h3>공개 쿠폰</h3>\n<p>할인 코드 <strong$mark>$code</strong></p>\n<p>사용 기한 $stamp</p>\n";
            $html.='<p>대상 상품 '.count($items)."개</p>\n<ul>\n";
            foreach ($items as $id) $html.="<li>$id ".$lookup[$id]."</li>\n";
            return $html.'</ul>';
        };
        $ready=$clock();
        $delay=$r['when']-$ready;
        if ($delay>2000) throw new RuntimeException('Schedule');
        if ($delay>0) usleep($delay*1000);
        $start=$clock();
        $q=$wpdb->num_queries;
        $t=hrtime(true);
        $commits=[];
        if ($isPage) {
            $all=$r['omit']?array_values(array_diff($targets,[$pid])):$targets;
            $html=$render($all);
            if (wp_update_post(['ID'=>$page,'post_content'=>$html],true)!==$page)
                throw new RuntimeException('Page write');
            $commits[]=$clock();
        } else {
            foreach ($order as $id) {
                $html=$render([$id]);
                if ($r['writer']==='woo') {
                    $item=wc_get_product($id);
                    $item->set_short_description($html);
                    $saved=$item->save();
                } elseif ($r['writer']==='post') {
                    $saved=wp_update_post(['ID'=>$id,'post_excerpt'=>$html],true);
                } else throw new RuntimeException('Writer');
                if ($saved!==$id) throw new RuntimeException('Item write');
                $commits[]=$clock();
            }
        }
        $us=intdiv(hrtime(true)-$t,1000);
        $sql=$wpdb->num_queries-$q;
        $out=compact('ready','start','commits','sql','us');
    } else throw new RuntimeException('Unexpected role');
    $body=json_encode($out,JSON_THROW_ON_ERROR);
    if (file_put_contents(getcwd()."/board-$role.json",$body)!==strlen($body))
        throw new RuntimeException('No result');
},35);
