<?php
// Private CLI controls. The restricted loopback server only reads a private grant.
$ow_root = getenv('OW_LAB');
if (!$ow_root || !defined('ABSPATH') || ABSPATH !== $ow_root.'/wordpress/'
    || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL || WP_ENVIRONMENT_TYPE!=='local'
    || WP_HOME !== 'http://offerwatch.invalid' || DB_HOST !== 'localhost:'.$ow_root.'/store.sock') return;
if (PHP_SAPI==='cli-server') {
    if (is_file($ow_root.'/return-policy.json')) {
        $policy=json_decode(file_get_contents($ow_root.'/return-policy.json'),true,12,JSON_THROW_ON_ERROR);
        if ($policy) define('OFFERWATCH_RETURN',$policy);
    }
    return;
}
if (PHP_SAPI!=='cli' || getcwd()!==$ow_root || ($GLOBALS['role']??null)!=='versions'
    || !isset($GLOBALS['input']['trial_return'])) return;

add_action('wp_loaded',static function() {
    $r=$GLOBALS['input']['trial_return'];
    $op=$r['op'];
    $clock=static fn()=>(int)floor(microtime(true)*1000);
    $start=$clock();
    $state=get_option('ow_window');
    $ids=$state['ids'];
    $pid=$state['pid'];
    $file=getcwd().'/return-policy.json';
    if (get_current_user_id()!==0 || count($ids)!==442 || $ids[220]!==$pid
        || wc_get_product($pid)->get_sku()!=='BEAM-17') throw new RuntimeException('Wrong shop');
    $pages=get_option('ow_return_pages');
    if ($op==='setup') {
        if ($pages || is_file($file)) throw new RuntimeException('Already configured');
        require_once ABSPATH.'wp-admin/includes/plugin.php';
        $plugin='offerwatch-return/offerwatch-return.php';
        if (activate_plugin($plugin)!==null || !is_plugin_active($plugin)) throw new RuntimeException('Activation failed');
        $pages=[];
        foreach (['ow-return','ow-copy'] as $slug) {
            $page=wp_insert_post(['post_type'=>'page','post_status'=>'publish','post_title'=>'공개 대상',
                'post_name'=>$slug,'post_content'=>\OfferWatch\ReturnPage\MARKER],true);
            if (!is_int($page) || !$page) throw new RuntimeException('Page setup failed');
            $pages[]=['merchant'=>'local','page'=>$page,'slug'=>$slug,'link'=>get_permalink($page)];
        }
        add_option('ow_return_pages',$pages);
        $out=compact('pages');
    } elseif ($op==='approve') {
        $products=$coupons=[];
        foreach ($ids as $i=>$id) $products[$id]=$id===$pid?'BEAM-17':'TEA-'.($i+1);
        foreach ($r['codes'] as $code) {
            $cid=(int)wc_get_coupon_id_by_code($code);
            $c=new WC_Coupon($cid);
            if (!$cid || $c->get_code()!==strtolower($code) || isset($coupons[$cid]))
                throw new RuntimeException('Missing code');
            $coupons[$cid]=[$code,10000,$c->get_date_expires()->getTimestamp()];
        }
        $policy=['home'=>WP_HOME,'page'=>$pages[0]['page'],'slug'=>'ow-return','issued'=>time(),
            'until'=>time()+1800,'publish_all_pairs'=>true,'products'=>$products,'coupons'=>$coupons];
        $body=json_encode($policy,JSON_THROW_ON_ERROR);
        if (file_put_contents($file,$body)!==strlen($body)) throw new RuntimeException('No policy');
        $out=['approved'=>count($coupons),'page'=>$policy['page'],'until'=>$policy['until']];
    } elseif ($op==='probe') {
        $policy=json_decode(file_get_contents($file),true,12,JSON_THROW_ON_ERROR);
        $cid=array_key_first($policy['coupons']);
        $c=new WC_Coupon($cid);
        $id=$ids[0];
        $p=wc_get_product($id);
        $case=$r['case'];
        switch ($case) {
            case 'withdraw': $policy['publish_all_pairs']=false; break;
            case 'expired': $policy['issued']=time()-70; $policy['until']=time()-1; break;
            case 'wrong-sku': $policy['products'][$id]='ZZ-91'; break;
            case 'wrong-end': $policy['coupons'][$cid][2]++; break;
            case 'missing': unset($policy['products'][$id]); break;
            case 'hidden': $p->set_catalog_visibility('hidden'); $p->save(); break;
            case 'visible': $p->set_catalog_visibility('visible'); $p->save(); break;
            case 'email': $c->set_email_restrictions(['test@example.invalid']); $c->save(); break;
            case 'clear-email': $c->set_email_restrictions([]); $c->save(); break;
            case 'amount': $c->set_amount(9000); $c->save(); break;
            case 'reset-amount': $c->set_amount(10000); $c->save(); break;
            case 'private': wp_update_post(['ID'=>$cid,'post_status'=>'private']); break;
            case 'published': wp_update_post(['ID'=>$cid,'post_status'=>'publish']); break;
            case 'mixed': update_post_meta($cid,'product_ids',"$id,0"); break;
            case 'repeat': update_post_meta($cid,'product_ids',"$id,$id"); break;
            case 'malformed': update_post_meta($cid,'product_ids',"$id,abc"); break;
            case 'empty': update_post_meta($cid,'product_ids',''); break;
            case 'valid': update_post_meta($cid,'product_ids',(string)$id); break;
            case 'collision':
                $dup=wp_insert_post(['post_type'=>'shop_coupon','post_title'=>$c->get_code(),'post_status'=>'publish'],true);
                if (!is_int($dup) || !$dup || $dup===$cid) throw new RuntimeException('Missing collision');
                add_option('ow_return_collision',$dup);
                break;
            case 'unique':
                $dup=(int)get_option('ow_return_collision');
                if (!$dup || $dup===$cid || get_post_type($dup)!=='shop_coupon') throw new RuntimeException('Wrong collision');
                wp_update_post(['ID'=>$dup,'post_status'=>'draft']);
                break;
            case 'off': $policy=[]; break;
            default: throw new RuntimeException('Unknown test');
        }
        $body=json_encode($policy,JSON_THROW_ON_ERROR);
        if (file_put_contents($file,$body)!==strlen($body)) throw new RuntimeException('Policy probe failed');
        $out=compact('case');
    } else throw new RuntimeException('Unknown control');
    $out['start']=$start;
    $out['finish']=$clock();
    $body=json_encode($out,JSON_THROW_ON_ERROR);
    if (file_put_contents(getcwd().'/return-log.json',$body)!==strlen($body)) throw new RuntimeException('No trace');
},35);
