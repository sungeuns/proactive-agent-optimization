<?php
// Additional synthetic merchandise. CLI-only and scoped to this disposable store.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || getcwd() !== getenv('OW_LAB') || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL
    || WP_HOME !== 'http://offerwatch.invalid' || DB_HOST !== 'localhost:'.getcwd().'/store.sock'
    || ($GLOBALS['role']??null)!=='versions' || !isset($GLOBALS['input']['window'])) return;
add_action('wp_loaded',static function(){
    global $wpdb;
    if (get_current_user_id()!==0) throw new RuntimeException('Synthetic guest only');
    $req=$GLOBALS['input']['window'];
    $op=$req['op'];
    $start=(int)floor(microtime(true)*1000);
    $state=get_option('ow_window');
    if ($op==='setup') {
        if ($state || $req['n']<2 || $req['n']>500 || $req['rank']<1 || $req['rank']>$req['n'])
            throw new RuntimeException('Expected new catalog');
        $term=wp_insert_term('공개 쿠폰 안내','product_tag',['slug'=>'ow-coupons']);
        if (is_wp_error($term)) throw new RuntimeException('Term failed');
        $tag=(int)$term['term_id'];
        $first=wc_get_product($req['id']);
        if ($first->get_sku()!=='BEAM-17') throw new RuntimeException('Fixture mismatch');
        $first->set_sku('TEA-1');
        $first->save();
        $ids=[];
        for ($i=1;$i<=$req['n'];$i++) {
            $item=$i===1?$first:new WC_Product_Simple();
            $item->set_name('Item '.$i);
            $item->set_sku($i===$req['rank']?'BEAM-17':'TEA-'.$i);
            $item->set_regular_price('104200');
            $item->set_tax_status('none');
            $item->set_status('publish');
            $ids[]=$item->save();
        }
        $pid=$ids[$req['rank']-1];
        $state=compact('pid','ids','tag');
        add_option('ow_window',$state);
        $out=$state;
    } else {
        if (!$state || $req['id']!==$state['pid']) throw new RuntimeException('Missing catalog');
        ['pid'=>$pid,'ids'=>$ids,'tag'=>$tag]=$state;
        $target=wc_get_product($pid);
        if ($target->get_sku()!=='BEAM-17') throw new RuntimeException('Target');
        if ($op==='reset') {
            $target->set_short_description('');
            $target->set_tag_ids($req['listed']?[$tag]:[]);
            $target->save();
            $out=['listed'=>has_term($tag,'product_tag',$pid)];
        } elseif ($op==='noise') {
            $neighbors=array_values(array_diff($ids,[$pid]));
            $number=$req['tagged'];
            if ($number<0 || $number>count($neighbors)) throw new RuntimeException('Bad cohort');
            $seq=(int)$req['seq'];
            foreach ($neighbors as $i=>$id) {
                $other=wc_get_product($id);
                $other->set_tag_ids($i<$number?[$tag]:[]);
                $other->set_short_description('<p>상품 정보 '.$seq.'회 갱신 · '.($i+1).'번 입고 안내입니다.</p>');
                $other->save();
            }
            $out=['updated'=>count($neighbors),'tagged'=>$number];
        } elseif ($op==='unlist') {
            $target->set_tag_ids([]);
            $target->save();
            $out=['listed'=>has_term($tag,'product_tag',$pid)];
        } else throw new RuntimeException('Unknown action');
    }
    $out['start']=$start;
    $out['finish']=(int)floor(microtime(true)*1000);
    $json=json_encode($out,JSON_THROW_ON_ERROR);
    if (file_put_contents(getcwd().'/window.json',$json)!==strlen($json)) throw new RuntimeException('Store output');
},30);
