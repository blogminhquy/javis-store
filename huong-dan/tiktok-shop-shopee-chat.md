# TikTok Shop và Shopee: nối thẳng chat người mua vào Hộp thư của Javis

Hai gói **TikTok Shop: Chat với người mua** và **Shopee: Chat với người mua** đưa chat của người mua
vào thẳng **Hộp thư của Javis**, qua API chính chủ của từng sàn, không qua Pancake hay bên trung gian
nào. Bot Javis trả lời khách, bạn trả lời tay ngay trong Javis khi cần, nhân viên vẫn chat trên sàn
như cũ. Cần Javis 0.675.1 trở lên.

## Nên chọn đường nào

Hai sàn chỉ mở API chat cho **app đã được sàn duyệt**. Đây là chỗ khó nhất, không phải phần Javis:

- **TikTok Shop:** tạo app trên TikTok Shop Partner Center rồi xin quyền **Customer Service**. App
  dùng riêng cho shop của bạn thường được duyệt.
- **Shopee:** Shopee chỉ mở **SellerChat API** cho một số app, theo danh sách Shopee tự duyệt. Phải
  gửi yêu cầu cho Shopee Open Platform, và nhiều app bị từ chối.

Chưa có app được duyệt thì dùng gói **Pancake hội thoại**: Pancake đã có sẵn quyền chat của cả hai
sàn, bạn chỉ dán token của page là chạy (xem [hướng dẫn Pancake](pancake-inbox.md)).

## Javis cần gì

- **Javis mở được bằng địa chỉ https** (tên miền riêng hoặc Cloudflare Tunnel). Chỉ bước cấp quyền
  cần điều này: sàn đưa chủ shop quay về Javis sau khi đồng ý. Địa chỉ `.ts.net` của Tailscale không
  dùng được vì sàn ở ngoài tailnet.
- Sau khi cấp quyền, Javis **tự hỏi sàn vài giây một lần** (mặc định 15 giây), nên không cần đăng ký
  webhook. Token được mã hoá bằng khoá của Javis và tự làm mới.

## TikTok Shop

1. Trên **TikTok Shop Partner Center**, tạo app, xin quyền **Customer Service** và chờ duyệt. Làm
   từng bước theo [hướng dẫn xin quyền app TikTok Shop](tiktok-shop-xin-quyen-app.md).
2. Cài gói **TikTok Shop: Chat với người mua** ở Javis Store.
3. Trong Javis, mở **Chatbot**, tab **Tài khoản bot**, bấm **Thêm tài khoản**, chọn **TikTok Shop**.
4. Dán **App key**, **App secret** và **Service ID** (trang app trên Partner Center). Bấm **Tải shop**
   một lần để Javis lưu app.
5. Form hiện **địa chỉ chuyển hướng**: dán nó vào ô Redirect URL của app trên Partner Center.
6. Mở **Link cấp quyền** trên form, đăng nhập tài khoản chủ shop, bấm đồng ý. Trang báo "Đã cấp quyền".
7. Quay lại form, bấm **Tải shop**, chọn shop, lưu. Rồi tạo bot (hoặc gắn vào bot có sẵn) ở tab
   **Tạo chatbot**.

## Shopee

1. Trên **Shopee Open Platform**, tạo app, chờ app lên Live, rồi **xin quyền SellerChat** và chờ
   Shopee mở. Làm từng bước theo [hướng dẫn xin quyền SellerChat](shopee-xin-quyen-sellerchat.md),
   và hỏi Account Manager của shop trước khi bắt đầu.
2. Cài gói **Shopee: Chat với người mua** ở Javis Store.
3. Trong Javis, mở **Chatbot**, tab **Tài khoản bot**, bấm **Thêm tài khoản**, chọn **Shopee**.
4. Dán **Live Partner ID** và **Live Partner Key**. Bấm **Tải shop** một lần để Javis lưu app.
5. Form hiện **Redirect URL Domain**: đặt địa chỉ đó cho app trên Shopee Open Platform.
6. Mở **Link cấp quyền** trên form, đăng nhập **tài khoản shop** (không phải tài khoản chính), bấm
   đồng ý. Trang báo "Đã cấp quyền".
7. Quay lại form, bấm **Tải shop**, chọn shop, lưu, rồi tạo bot ở tab **Tạo chatbot**.

App chưa được mở SellerChat thì bước lưu tài khoản báo rõ "App chưa được Shopee mở quyền SellerChat".

## Những điều nên biết trước

- **Luật sàn:** cả hai sàn phạt shop khi chat kéo khách ra ngoài sàn (xin số điện thoại, mời qua
  Zalo, gửi link ngoài). Hãy dặn rõ điều này trong file Agent của bot.
- **Nhân viên trả lời trên sàn** thì tin đó hiện trong Hộp thư của Javis và bot tự nhường.
- **Tin tự động của sàn** (lời chào, trả lời tự động, thông báo) không làm bot nhường và không được
  bot trả lời lại.
- Khách gửi **thẻ sản phẩm** hay **thẻ đơn hàng** thì bot nhận được mã sản phẩm hay mã đơn để trả lời
  đúng món. Ảnh khách gửi được tải về cho bot xem.
- Bot gửi được **chữ và ảnh**. File tài liệu (PDF, Word...) thì sàn không nhận.
- Mỗi shop là một tài khoản kênh. Một app nối được nhiều shop: mỗi shop cấp quyền một lần.
- Shopee: token tự làm mới 4 giờ một lần. Javis tắt quá 30 ngày thì phải cấp quyền lại.
- Nếu shop đã nối qua Pancake, đừng nối thêm đường thẳng cho cùng shop, kẻo khách nhắn một lần bị
  trả lời hai lần.
