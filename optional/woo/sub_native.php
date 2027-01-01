<?php
/** Local-only publisher observation. All HTTP and mail is blocked by the lab bootstrap. */
require_once __DIR__.'/patch.php';
require_once __DIR__.'/fixture.php';
offerwatch_patch_guard();

function sn_check($test) {
    if (!$test) throw new RuntimeException('Unexpected isolated publisher state');
}

function sn_read($where,$kind,$lamp) {
    $url=match ($where) {
        'product'=>get_permalink($lamp),
        'article'=>get_permalink(1),
        'site'=>get_feed_link($kind),
        'catalog'=>get_post_type_archive_feed_link('product',$kind),
        'comments'=>get_feed_link('comments_'.$kind),
        'reviews'=>get_post_comments_feed_link($lamp,$kind),
        default=>throw new RuntimeException('Unsupported route'),
    };
    $url=html_entity_decode($url,ENT_QUOTES|ENT_HTML5,'UTF-8');
    sn_check(str_starts_with($url,WP_HOME.'/'));
    $path=substr($url,strlen(WP_HOME));
    $_SERVER['QUERY_STRING']=wp_parse_url($url,PHP_URL_QUERY)??'';
    parse_str($_SERVER['QUERY_STRING'],$_GET);
    $_REQUEST=$_GET;
    $_SERVER['REQUEST_URI']=$path;
    wp();
    sn_check(!is_404() && is_feed()===($kind!=='html'));
    $show=null;
    if (defined('PUBSUBHUBBUB_VERSION')) {
        $show=Pubsubhubbub\show_discovery();
        sn_check(has_action('template_redirect',[Pubsubhubbub\Discovery::class,'template_redirect'])!==false);
    }
    ob_start();
    if (is_feed()) do_feed(); else wp_head();
    $body=ob_get_clean();
    return ['path'=>$path,'feed'=>is_feed(),'archive'=>is_post_type_archive(),
            'comments'=>is_comment_feed(),'singular'=>is_singular(),'show'=>$show,'body'=>$body];
}

function sn_change($op,$lamp) {
    $hubs=Pubsubhubbub\get_hubs();
    sn_check($hubs===Pubsubhubbub\Pubsubhubbub::DEFAULT_HUBS && count($hubs)===3);
    $actions=$requests=[];
    $blocked=0;
    // Observe exactly the hub requests rejected by the outer CLI transport guard.
    add_filter('pre_http_request',static function($result,$args,$url) use ($hubs,&$requests) {
        if (in_array($url,$hubs,true)) {
            sn_check($args['method']==='POST' && str_starts_with($args['body'],'hub.mode=publish&hub.url='));
            $requests[]=['hub'=>array_search($url,$hubs,true),'form'=>$args['body']];
        }
        return $result;
    },5,3);
    add_action('websub_publish_update_response',static function($result) use (&$blocked) {
        sn_check(is_wp_error($result) && $result->get_error_code()==='offline');
        $blocked++;
    });
    $method=get_option('ow_methods')['free_shipping'];
    foreach (['publish_post','publish_product','publish_shop_coupon','comment_post','woocommerce_update_product',
              'woocommerce_new_product','woocommerce_new_coupon','woocommerce_update_coupon',
              "update_option_woocommerce_free_shipping_{$method}_settings"] as $action) {
        add_action($action,static function() use (&$actions,$action) {
            $actions[]=str_starts_with($action,'update_option_')?'shipping':$action;
        },1,0);
    }
    $p=wc_get_product($lamp);
    switch ($op) {
        case 'initial': break;
        case 'new_item': ow_item(new WC_Product_Simple(),['sku'=>'OTHER','price'=>130000]); break;
        case 'price': case 'restore':
            $p->set_regular_price($op==='price'?'120000':'110000');
            $p->set_price($p->get_regular_price()); $p->save(); break;
        case 'out': case 'back': $p->set_stock_status($op==='out'?'outofstock':'instock'); $p->save(); break;
        case 'description': $p->set_description('Example revised detail'); $p->save(); break;
        case 'new_coupon':
            $c=new WC_Coupon(); $c->set_code('demoonly'); $c->set_amount(8000); $c->save(); break;
        case 'coupon': case 'coupon_restore':
            $c=new WC_Coupon('save10'); $c->set_amount($op==='coupon'?15000:10000); $c->save(); break;
        case 'delivery': case 'delivery_restore':
            ow_terms(['threshold'=>$op==='delivery'?90000:100000]); break;
        case 'article': case 'notice':
            $id=wp_insert_post(['post_type'=>'post','post_author'=>1,'post_title'=>'Example '.$op,
                'post_status'=>'publish','post_content'=>$op==='article'?'Local editorial update':'Synthetic offer updated.'],true);
            sn_check(is_int($id) && $id>0);
            update_option('sn_post',$id);
            break;
        case 'edit': case 'correct':
            $id=(int)get_option('sn_post');
            sn_check($id>0 && wp_update_post(['ID'=>$id,'post_content'=>'Revised synthetic '.$op])===$id); break;
        case 'comment': case 'review':
            update_option('comment_previously_approved',0);
            update_option('woocommerce_review_rating_required','no');
            $id=wp_new_comment(['comment_post_ID'=>$op==='comment'?1:$lamp,
                'comment_author'=>'Example','comment_author_email'=>$op.'@example.invalid','comment_author_url'=>'',
                'comment_content'=>'Synthetic '.$op,'comment_approved'=>1,'comment_type'=>'comment',
                'comment_author_IP'=>$op==='comment'?'192.0.2.17':'192.0.2.18','user_id'=>0],true);
            if (is_wp_error($id)) throw new RuntimeException('Synthetic comment failed: '.$id->get_error_code());
            sn_check(is_int($id) && $id>0 && wp_get_comment_status($id)==='approved'); break;
        default: throw new RuntimeException('Unknown fixture operation');
    }
    sn_check(count($requests)===$blocked);
    return compact('actions','requests','blocked');
}

function sn_run($input) {
    sn_check(WP_HTTP_BLOCK_EXTERNAL && get_current_user_id()===0 && DISABLE_WP_CRON);
    $lamp=wc_get_product_id_by_sku('LAMP');
    sn_check($lamp>0);
    $op=$input['op'];
    if ($op==='read') return sn_read($input['scope'],$input['format'],$lamp);
    if ($op==='enable') {
        require_once ABSPATH.'wp-admin/includes/plugin.php';
        sn_check(!defined('PUBSUBHUBBUB_VERSION'));
        sn_check(activate_plugin('pubsubhubbub/pubsubhubbub.php')===null);
        return ['version'=>PUBSUBHUBBUB_VERSION,'hubs'=>Pubsubhubbub\get_hubs()];
    }
    sn_check(defined('PUBSUBHUBBUB_VERSION') && PUBSUBHUBBUB_VERSION==='4.1.1');
    if ($op==='found') return sn_found($input['pages']);
    if ($op==='relay') return sn_relay($input['step'],$lamp);
    if ($op==='ping') return sn_ping($input['revision']);
    return sn_change($op,$lamp);
}

const SN_TOPIC='https://merchant.example.invalid/offers/lamp';
const SN_HUB='https://hub.example.invalid/updates';

function sn_found($pages) {
    // Substitute an in-memory fixture only for a GET already blocked by the
    // bootstrap. Never subscribe. All other requests retain the offline error.
    $response=null;
    $calls=0;
    add_filter('pre_http_request',static function($result,$args,$url) use (&$response,&$calls) {
        if ($url!==SN_TOPIC || $args['method']!=='GET') return $result;
        sn_check(is_wp_error($result) && $result->get_error_code()==='offline' && $response);
        ++$calls;
        return $response;
    },PHP_INT_MAX,3);
    $found=[];
    foreach (['header','embedded','neither'] as $mode) {
        $page=$pages[$mode];
        sn_check(strlen($page['body'])<4096 && strlen($page['header'])<512);
        $response=['headers'=>['link'=>$page['header']],'body'=>$page['body'],
                   'response'=>['code'=>200,'message'=>'OK']];
        $self=null;
        $hub=Pubsubhubbub\Subscriber::discover_hub(SN_TOPIC,$self);
        $found[$mode]=is_wp_error($hub)?$hub->get_error_code():compact('self','hub');
    }
    sn_check($calls===3);
    return $found;
}

function sn_relay($op,$lamp) {
    $state=get_option('sn_scope',['revision'=>0,'last'=>null,'coupon'=>null,'item'=>null]);
    $c=new WC_Coupon('save10');
    $key='woocommerce_free_shipping_'.get_option('ow_methods')['free_shipping'].'_settings';
    $free=get_option($key);
    $flat=get_option('woocommerce_flat_rate_'.get_option('ow_methods')['flat_rate'].'_settings');
    $p=wc_get_product($lamp);
    switch ($op) {
        case 'allow':
            sn_check(!$state['coupon']);
            $state['item']=$lamp;
            $state['coupon']=$c->get_id();
            $free['requires']='either';
            $c->set_product_ids([$lamp]);
            $c->set_individual_use(true);
            $c->set_date_expires(strtotime('2030-02-01 UTC'));
            $c->save();
            break;
        case 'coupon': case 'coupon_restore':
            $c->set_amount($op==='coupon'?15000:10000); $c->save(); break;
        case 'delivery': case 'delivery_restore':
            $free['min_amount']=$op==='delivery'?'90000':'100000'; break;
        case 'shipping_coupon': $c->set_free_shipping(true); $c->save(); break;
        case 'note': $c->set_description('Synthetic internal note'); $c->save(); break;
        case 'other': $other=new WC_Coupon('private'); $other->set_amount(4000); $other->save(); break;
        case 'bounce': $c->set_amount(5000); $c->save(); $c->set_amount(15000); $c->save(); break;
        default: throw new RuntimeException('Unknown relay case');
    }
    if (update_option($key,$free)) WC_Cache_Helper::get_transient_version('shipping',true);
    $free=get_option($key);
    $c=new WC_Coupon('save10');
    sn_check($lamp===$state['item'] && $c->get_id()===$state['coupon'] && $c->get_status()==='publish'
        && $c->get_code()==='save10' && $c->get_product_ids()===[$lamp] && $c->get_individual_use()
        && !$c->get_excluded_product_ids() && !$c->get_email_restrictions() && !$c->get_usage_limit()
        && !$c->get_usage_limit_per_user() && !$c->get_minimum_amount() && !$c->get_maximum_amount()
        && $c->get_discount_type()==='fixed_cart' && $c->get_date_expires()->getTimestamp()===strtotime('2030-02-01 UTC')
        && $p->get_price()==='110000' && $p->get_sku()==='LAMP' && $free['requires']==='either'
        && $free['ignore_discounts']==='no' && $flat['cost']==='15000');
    $current=['public_approved'=>true,'sku'=>'LAMP','price'=>(int)$p->get_price(),'shipping'=>(int)$flat['cost'],
        'threshold'=>(int)$free['min_amount'],'until'=>'2030-02-01T00:00:00Z',
        'coupons'=>[['code'=>'save10','sku'=>'LAMP','kind'=>'fixed_cart','minimum'=>0,
                     'amount'=>(int)$c->get_amount(),'free'=>$c->get_free_shipping()]]];
    $doc=null;
    if ($state['last']!==$current) {
        $doc=$state['last']=$current;
        ++$state['revision'];
    }
    update_option('sn_scope',$state,false);
    return ['doc'=>$doc,'revision'=>$state['revision']];
}

function sn_ping($revision) {
    $state=get_option('sn_scope');
    sn_check($state['revision']===$revision && $revision===(int)get_option('sn_last',0)+1);
    $forms=[];
    $blocked=0;
    add_filter('websub_hub_urls',static fn()=>[SN_HUB]);
    add_filter('pre_http_request',static function($result,$args,$url) use (&$forms) {
        sn_check($url===SN_HUB && $args['method']==='POST');
        $forms[]=$args['body'];
        return $result;
    },5,3);
    add_action('websub_publish_update_response',static function($result) use (&$blocked) {
        sn_check(is_wp_error($result) && $result->get_error_code()==='offline');
        ++$blocked;
    });
    Pubsubhubbub\publish_to_hub([SN_TOPIC]);
    sn_check($blocked===1 && count($forms)===1);
    update_option('sn_last',$revision,false);
    return compact('forms','blocked');
}
