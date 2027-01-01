<?php
namespace OfferWatch\Tag;

defined( 'ABSPATH' ) || exit;
$offerwatch_quote = quote( true );
if ( ! headers_sent() ) {
    header( 'X-Robots-Tag: noindex, nofollow' );
    header( 'Content-Type: text/html; charset=UTF-8' );
}
if ( ! $offerwatch_quote ) {
    status_header( 404 );
    return;
}
?><!doctype html><html lang="ko"><head><meta charset="utf-8"><title>배송비 확인</title></head><body>
<h1><?php echo esc_html( $offerwatch_quote['sku'] ); ?></h1>
<p>상품가 <span class="ow-unit" data-krw="<?php echo (int) $offerwatch_quote['unit']; ?>"><?php echo esc_html( number_format( $offerwatch_quote['unit'] ) ); ?>원</span></p>
<?php echo note( $offerwatch_quote ); ?>
<p>예상 합계 <?php echo esc_html( number_format( $offerwatch_quote['total'] ) ); ?>원 · 결제 전 다시 확인하세요.</p>
</body></html>
