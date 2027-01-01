<?php
/** Exercise the real Woo manager write and anonymous guest routes in a private fixture. */
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();
if (!WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || wp_get_environment_type()!=='local'
    || get_current_user_id()!==0 || PHP_SAPI!=='cli') exit(1);

function sr_product(string $sku): WC_Product {
    if (!in_array($sku,['P-BOTH','P-PLAIN','P-MICRO','P-LABELS','P-JSONLD'],true)) exit(1);
    $p=wc_get_product(wc_get_product_id_by_sku($sku));
    if (!$p || $p->get_sku()!==$sku || !$p->is_type('simple') ||
        $p->get_status()!=='publish' || $p->get_regular_price()!=='150000') exit(1);
    return $p;
}

function sr_select(string $role): array {
    if (!in_array($role,['manager','admin','contributor'],true)) exit(1);
    $user=get_user_by('login',$role==='admin'?'local-operator':'sr-'.$role);
    if (!$user) {
        $id=wp_insert_user([
            'user_login'=>'sr-'.$role, 'user_email'=>'sr-'.$role.'@example.invalid',
            'user_pass'=>wp_generate_password(48),'role'=>$role==='contributor'?'contributor':'shop_manager',
        ]);
        if (is_wp_error($id)) throw new RuntimeException('Failed to create role');
        $user=get_user_by('id',$id);
    }
    wp_set_current_user($user->ID);
    return ['roles'=>wp_get_current_user()->roles,
        'unfiltered'=>current_user_can('unfiltered_html'),
        'filter'=>has_filter('content_save_pre','wp_filter_post_kses')!==false];
}

function sr_write(WC_Product $p, array $params): array {
    $id=$p->get_id();
    $req=new WP_REST_Request('PUT','/wc/v3/products/'.$id);
    $req->set_header('Content-Type','application/json');
    $req->set_body(wp_json_encode($params));
    $res=rest_do_request($req);
    $data=$res->get_data();
    if ($res->get_status()!==200) {
        return ['status'=>$res->get_status(),'code'=>$data['code'] ?? 'unknown'];
    }
    if ($data['id']!==$id || $data['sku']!==$p->get_sku()) exit(1);
    return ['status'=>200,'sale'=>$data['sale_price'],'end_gmt'=>$data['date_on_sale_to_gmt'],
            'can_edit'=>current_user_can('edit_post',$id)];
}

function ow_store_return(array $input): array {
    $op=$input['op'];
    if ($op==='setup') {
        update_option('woocommerce_coming_soon','no');
        $who=sr_select('contributor');
        $out=sr_write(sr_product('P-BOTH'),['description'=>'Control, should be denied']);
        return ['contributor'=>$who,'control'=>$out,'theme'=>wp_get_theme()->get_stylesheet()];
    }
    if ($op==='edit') {
        $identity=sr_select($input['editor']);
        $out=[];
        foreach ($input['cards'] as $sku=>$html) {
            $p=sr_product($sku);
            if (!is_string($html) || strlen($html)>2048 || !str_starts_with($html,'<p')
                || !str_contains($html,$sku) || preg_match('/<(?!\/?(?:p|span|time|script)\b)/i',$html)) exit(1);
            $params=match($input['stage']) {
                'initial'=>['description'=>$html,'sale_price'=>'100000',
                            'date_on_sale_from_gmt'=>'2026-01-01T07:08:09',
                            'date_on_sale_to_gmt'=>'2030-08-31T12:53:09'],
                'price'=>['sale_price'=>'97000'],
                'end'=>['date_on_sale_to_gmt'=>'2030-08-31T13:25:39'],
                'repair'=>['description'=>$html],
                'deadline'=>['date_on_sale_to_gmt'=>'2030-08-31T13:44:39'],
                'raise'=>['sale_price'=>'101000'],
                'joint'=>['description'=>$html,'sale_price'=>'96000',
                          'date_on_sale_to_gmt'=>'2030-08-31T13:55:39'],
                default=>throw new RuntimeException('Unexpected edit'),
            };
            $out[$sku]=sr_write($p,$params);
        }
        return ['identity'=>$identity,'products'=>$out];
    }
    if ($op==='read') {
        $p=sr_product($input['sku']);
        $id=$p->get_id();
        $res=rest_do_request(new WP_REST_Request('GET','/wc/store/v1/products/'.$id));
        $data=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
        if ($res->get_status()!==200 || $data['id']!==$id || $data['sku']!==$input['sku']) exit(1);
        return ['status'=>200,'id'=>$id,'saved'=>get_post($id)->post_content,
                'api'=>$data['description'],'price'=>$data['prices']['price'],
                'sample'=>['id'=>$data['id'],'sku'=>$data['sku'],'on_sale'=>$data['on_sale'],
                  'prices'=>array_intersect_key($data['prices'],array_flip([
                      'currency_code','currency_minor_unit','price','sale_price'])),
                  'description'=>$data['description']],
                'currency'=>$data['prices']['currency_code'],'sale'=>$data['on_sale'],
                'from'=>$p->get_date_on_sale_from()?->getTimestamp(),
                'end'=>$p->get_date_on_sale_to()?->getTimestamp()];
    }
    exit(1);
}

// Run the front controller at global scope, as in wp-blog-header.php.
if ($input['op']==='page') {
    $product_id=sr_product($input['sku'])->get_id();
    $url=get_permalink($product_id);
    if (!str_starts_with($url,WP_HOME.'/?')) exit(1);
    $_SERVER['REQUEST_URI']=substr($url,strlen(WP_HOME));
    $_SERVER['QUERY_STRING']=wp_parse_url($url,PHP_URL_QUERY);
    parse_str($_SERVER['QUERY_STRING'],$_GET);
    $_REQUEST=$_GET;
    add_filter('wp_using_themes','__return_true');
    $sr_headers=[];
    add_filter('wp_headers',static function($all) use (&$sr_headers) {
        $sr_headers=array_intersect_key($all,array_flip(['ETag','Last-Modified','Cache-Control']));
        return $all;
    },PHP_INT_MAX);
    $sr_template=null;
    add_action('wp_before_include_template',static function($name) use (&$sr_template) {
        $sr_template=basename($name);
    });
    wp();
    if (!is_product() || is_404() || get_queried_object_id()!==$product_id) exit(1);
    ob_start();
    require ABSPATH.WPINC.'/template-loader.php';
    $sr_html=ob_get_clean();
    if (!$sr_template || !str_contains($sr_html,'</html>') || get_current_user_id()!==0) exit(1);
    ow_reply(['template'=>$sr_template,'headers'=>(object)$sr_headers,'html'=>$sr_html,'url'=>$url]);
}
