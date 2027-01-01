<?php
/** Post fields in an isolated WordPress CLI lab. No web endpoint or live profile. */
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();

function ow_sale_card(array $input): array {
    if (!WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || wp_get_environment_type() !== 'local') exit(1);
    $op = $input['op'];
    $ids = get_option('ow_card_ids',[]);
    if ($op==='read') {
        $out=[];
        if (!count($ids) || get_current_user_id()!==0) exit(1);
        foreach ($ids as $key=>$id) {
            $post=get_post($id);
            if (!$post || $post->post_status!=='publish' || $post->post_title!=='Sale lab '.$key) exit(1);
            $body=apply_filters('the_content',$post->post_content);
            $out[$key]=['id'=>$id,'saved'=>$post->post_content,'body'=>$body];
        }
        return $out;
    }
    if (!in_array($op,['initial','amend'],true) || ($op==='initial')!==empty($ids)) exit(1);
    $author=get_user_by('login','ow-card-author');
    if (!$author) {
        $uid=wp_insert_user(['user_login'=>'ow-card-author','role'=>'author',
            'user_email'=>'fixture-author@example.invalid','user_pass'=>wp_generate_password(48)]);
        if (is_wp_error($uid)) exit(1);
        $author=get_user_by('id',$uid);
    }
    $roles=[];
    foreach (['admin'=>get_user_by('login','local-operator'),'author'=>$author] as $role=>$user) {
        wp_set_current_user($user->ID);
        if (!current_user_can('publish_posts') || current_user_can('unfiltered_html')!==($role==='admin')) exit(1);
        $roles[$role]=['unfiltered'=>current_user_can('unfiltered_html'),
                      'filter'=>has_filter('content_save_pre','wp_filter_post_kses')!==false];
        foreach ($input['cards'] as $name=>$content) {
            $key=$role.'-'.$name;
            if (!preg_match('/^[a-z-]+$/D',$name) || strlen($content)>4096 ||
                !str_starts_with($content,'<p') || !str_contains($content,'LAMP-1')) exit(1);
            $args=['post_type'=>'post','post_status'=>'publish','post_author'=>$user->ID,
                'post_content'=>$content,'post_title'=>'Sale lab '.$key];
            if ($op==='amend') {
                $id=$ids[$key] ?? 0;
                if (!$id || !current_user_can('edit_post',$id)) exit(1);
                $args['ID']=$id;
            }
            $result=wp_insert_post(wp_slash($args),true);
            if (is_wp_error($result) || !$result || ($op==='amend' && $result!==$id)) exit(1);
            $ids[$key]=$result;
        }
    }
    wp_set_current_user(0);
    update_option('ow_card_ids',$ids,false);
    return ['count'=>count($ids),'roles'=>$roles];
}
