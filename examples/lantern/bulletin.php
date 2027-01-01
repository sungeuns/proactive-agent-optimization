<?php
declare(strict_types=1);
namespace OfferWatch\Bulletin;

// Render a trusted local template only, after explicit public release approval.
// No network, product discovery, shopwide coupon enumeration or logging.
function render(string $template, string $sku, string $code, int $expires,
                ?string $other, bool $publish): array {
    if (!$publish) return [];
    if (!preg_match('/^[A-Z][A-Z0-9]{1,14}-[0-9]{1,8}$/D',$sku)
        || !preg_match('/^[A-Z]{4}[0-9]{4}$/D',$code)
        || ($other !== null && (!preg_match('/^[A-Z]{4}[0-9]{4}$/D',$other) || $code===$other))
        || $expires < 1000000000 || $expires>9999999999
        || strlen($template)>4096 || str_contains($template,'&')
        || preg_match('/[<>]/',preg_replace('~</?(?:article|section|div|h3|h4|p|b|strong|em|span|s|small|aside|table|caption|thead|tbody|tr|td|th|ul|ol|li|dl|dd|dt|br)>~','',$template))
        || substr_count($template,'{sku}')!==1 || substr_count($template,'{end}')!==1
        || substr_count($template,'{code}')!==1 || substr_count($template,'{other}')!==(int)($other!==null))
        throw new \InvalidArgumentException('Expected a reviewed public notice');
    $end=gmdate('Y-m-d H:i:s',$expires+32400).' KST';
    $fields=['{sku}'=>$sku,'{code}'=>$code,'{other}'=>$other??'','{end}'=>$end];
    $plain=strtr($template,$fields);
    $tag=preg_replace('~<(td|dd|b|strong|em|span)>\{code\}</\1>~',
        '<$1 data-ow-code>{code}</$1>',$template,-1,$n);
    if ($n!==1 || preg_match('/[{}]/',$plain)) throw new \InvalidArgumentException('Missing code leaf');
    $data=json_encode(compact('sku','code','end'),JSON_THROW_ON_ERROR | JSON_HEX_TAG);
    return ['plain'=>$plain,'marker'=>strtr($tag,$fields),
        'json'=>$plain.'<script type="application/json" data-ow-offer>'.$data.'</script>'];
}
