<?php
// Test exactly the client-generated query strings, without accepting a remote origin.
function ow_watch(array $input): array {
    require_once __DIR__.'/patch.php';
    offerwatch_patch_guard();
    $ids=get_option('ow_batch_ids');
    if (($input['op']??'')==='ids') {
        if (!is_array($ids) || count($ids)!==240) throw new RuntimeException('Missing test store');
        return $ids;
    }
    $path=$input['path']??'';
    $route='/wc/store/v1/products';
    if (!is_string($path) || !str_starts_with($path,$route.'?') || strlen($path)>1600) {
        throw new RuntimeException('Invalid route');
    }
    parse_str(substr($path,strlen($route)+1),$params);
    if (array_keys($params)!==['per_page','_fields','include'] || $params['per_page']!=='100'
        || $params['_fields']!=='id,sku,type,prices,is_purchasable,is_in_stock,is_on_backorder'
        || !preg_match('/^[1-9][0-9]{0,12}(?:,[1-9][0-9]{0,12}){0,99}$/D',$params['include'])) {
        throw new RuntimeException('Unexpected query');
    }
    $request=new WP_REST_Request('GET',$route);
    $request->set_query_params($params);
    $response=rest_do_request($request);
    $server=rest_get_server();
    $response=apply_filters('rest_post_dispatch',$response,$server,$request);
    if ($response->get_status()!==200 || (int)($response->get_headers()['X-WP-TotalPages']??2)>1) {
        throw new RuntimeException('Incomplete GET');
    }
    $data=apply_filters('rest_pre_echo_response',$server->response_to_data($response,false),$server,$request);
    return $data;
}
