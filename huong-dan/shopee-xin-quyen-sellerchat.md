# Xin quyền SellerChat của Shopee để Javis trả lời chat người mua

Muốn gói **Shopee: Chat với người mua** chạy, bạn cần một **app của riêng shop** trên Shopee Open
Platform, app đó đã **lên Live**, và được Shopee **mở quyền SellerChat** (quyền đọc và trả lời chat
của người mua). Khi xong, bạn có 2 thứ dán vào Javis:

- **Live Partner ID** (một dãy số)
- **Live Partner Key**

## Đọc trước: SellerChat rất khó xin

Nói thẳng để bạn khỏi mất công:

- Shopee **chỉ mở SellerChat cho app nằm trong danh sách Shopee tự duyệt** (whitelist). Không có nút
  tự bật trong Console.
- Theo tài liệu Shopee gửi đối tác (bản Brazil), Shopee **ngừng nhận đơn làm app chăm sóc khách của
  bên thứ ba từ 18/11/2024**, và đội Open Platform **không mở API lẻ cho từng app theo yêu cầu**.
  Đường còn lại là **nhờ Account Manager** (người quản lý tài khoản của shop, gọi tắt là AM) đề xuất.
- Chỉ **Shop Yêu Thích** hoặc **Shopee Mall** mới được Shopee Việt Nam cho kết nối API.

Vì vậy, **làm bước 0 trước**: hỏi AM xem shop có xin được SellerChat không. AM nói không được thì
dừng ở đó và dùng gói **Pancake hội thoại** (xem cuối bài): Pancake đã có sẵn quyền chat Shopee, nối
vào là chạy.

> Tên menu trong Shopee Open Platform là tiếng Anh, hướng dẫn giữ nguyên để bạn dễ tìm. Shopee có
> thể đổi giao diện, nên nếu một nút nằm chỗ khác, hãy tìm theo tên.

## Trước khi bắt đầu

1. **Shop là Shop Yêu Thích hoặc Shopee Mall**, đang bán bình thường.
2. **Shop có Account Manager.** Shop Mall và shop được quản lý thường đã có. Chưa có thì hỏi kênh hỗ
   trợ người bán.
3. **Tài khoản shop (không phải tài khoản chính nhiều shop)** để đăng nhập lúc cấp quyền.
4. **Một email** để tạo tài khoản nhà phát triển.
5. **Javis mở được bằng địa chỉ https**, ví dụ `https://javis.tenmien.vn` (tên miền riêng hoặc
   Cloudflare Tunnel). Địa chỉ `.ts.net` của Tailscale không dùng được.
6. **Một tài khoản dùng thử để Shopee kiểm tra** (Shopee Việt Nam ghi rõ có thể xin tài khoản và mật
   khẩu để xem hệ thống của bạn). Với Javis, chuẩn bị sẵn ảnh chụp và video, xem bước 4.

## Bước 0. Hỏi Account Manager trước

Nhắn AM của shop, nội dung đại ý:

```
Chào anh/chị, shop [tên shop] (Shop ID [mã shop]) muốn tự làm công cụ chăm sóc khách
nội bộ, nối chat người mua qua Shopee Open Platform (SellerChat API). App loại
Seller In-house System, chỉ dùng cho shop mình. Anh/chị cho em hỏi shop có đủ điều
kiện xin quyền SellerChat không, và cần gửi hồ sơ cho ai ạ?
```

- AM đồng ý đề xuất: làm tiếp bước 1.
- AM nói không xin được: dùng Pancake, khỏi làm các bước dưới.

## Bước 1. Tạo tài khoản nhà phát triển

1. Mở **open.shopee.com**, bấm **Get Access** (hoặc Sign up).
2. Đăng ký bằng email, nhập mã OTP gửi về email.
3. Khai thông tin theo yêu cầu: loại tài khoản (chọn loại dành cho **người bán tự làm**, ví dụ
   Registered Business Seller nếu là doanh nghiệp), thông tin doanh nghiệp, mục đích dùng API.
4. Gửi hồ sơ và chờ duyệt. Shopee Việt Nam ghi **tối đa 2 tuần**, kết quả gửi qua email.

## Bước 2. Tạo app

1. Vào **Console**, mục **App Management** (hoặc **App List**), bấm **Create App**.
2. **App Category:** chọn **Seller In House System** (app dùng nội bộ cho shop của bạn, không bán
   cho người khác).
3. **App Name:** ví dụ `Javis CSKH Shop ABC`. Điền mô tả ngắn: công cụ chăm sóc khách nội bộ.
4. Bấm **Submit**. Shopee cấp ngay cặp khoá **Test** (Test Partner ID, Test Key) để thử trên môi
   trường thử nghiệm (sandbox).

Lưu ý: **Javis chỉ dùng khoá Live**. Khoá Test chỉ chạy trên sandbox của Shopee, dán vào Javis sẽ báo
lỗi. Bạn không cần thử gì trên sandbox cho Javis.

## Bước 3. Đặt Redirect URL Domain

1. Mở app, bấm **Edit**.
2. Ô **Live Redirect URL Domain** (và **Test Redirect URL Domain** nếu bắt buộc điền): dán tên miền
   Javis của bạn. Cách lấy:
   - Trong Javis, mở **Chatbot**, tab **Tài khoản bot**, bấm **Thêm tài khoản**, chọn **Shopee**.
   - Form hiện dòng **Redirect URL Domain**, dạng `https://javis.tenmien.vn`. Chép nguyên dòng đó.
   - Mở Javis bằng đúng tên miền https rồi mới chép. Mở bằng IP hay `localhost` thì sai.
3. Nếu Console có ô **Push** (webhook): để trống. Javis tự hỏi Shopee vài giây một lần, không cần push.
4. Nếu Console đòi **IP whitelist** (danh sách IP được gọi API): điền IP công khai của máy chủ chạy
   Javis. Không biết IP thì hỏi nơi bạn thuê máy chủ, hoặc mở trang báo IP trên chính máy chủ đó.
5. Lưu.

## Bước 4. Đưa app lên Live và xin SellerChat

1. Trong trang app, bấm **Go Live**.
2. Điền thông tin Console yêu cầu, bấm **Submit**, chờ kết quả. Các bên tích hợp ở Việt Nam ghi việc
   duyệt Go Live thường mất khoảng 3 đến 5 ngày làm việc; Shopee không công bố con số chính thức.
3. Gửi yêu cầu mở **SellerChat** cho app, theo đường AM chỉ ở bước 0 (qua AM, hoặc mở yêu cầu hỗ trợ
   trong Console). Kèm:
   - **Partner ID** của app, **tên shop** và **Shop ID**.
   - **2 đến 4 ảnh chụp** Javis: trang **Chatbot**, tab **Hòm thư bot** có khung chat, và tab **Tạo
     chatbot** với cài đặt bot. Nếu được, một **video 1 đến 2 phút**: tin khách tới, bot trả lời,
     nhân viên vào trả lời tay.
   - **Số cuộc chat ước tính mỗi ngày**.

Mẫu mô tả (tiếng Anh, sửa phần trong ngoặc vuông):

```
Request: SellerChat API access for our Seller In-house System app
(Partner ID [partner id]) for our own shop [shop name], Shop ID [shop id],
Vietnam.

Purpose: an in-house customer service tool for our own shop only. Buyer
messages appear in our own support inbox. An AI assistant answers common
questions (product details, stock, sizes, order status, shipping time). Our
staff can read every conversation and take over at any time; when a staff
member replies, the assistant stops answering that chat.

Data: we only access our own shop's conversations. Data is stored on our own
server, access tokens are encrypted, and nothing is shared with or sold to
third parties.

Policy: we only reply to buyers who contact us first, we do not send
marketing spam, and we never ask buyers to move off Shopee.

Expected volume: about [number] conversations per day.
```

4. Khi app lên Live, mở app trong Console, chép **Live Partner ID** và **Live Partner Key**.

**Partner Key giống như mật khẩu.** Đừng gửi qua chat, đừng dán lên trang web lạ. Chỉ dán vào form của
Javis: Javis mã hoá rồi mới lưu, và chỉ gửi nó tới Shopee.

## Bước 5. Nối app vào Javis

Khi Shopee đã mở SellerChat:

1. Cài gói **Shopee: Chat với người mua** ở Javis Store (nếu chưa cài).
2. Mở **Chatbot**, tab **Tài khoản bot**, bấm **Thêm tài khoản**, chọn **Shopee**.
3. Dán **Live Partner ID** và **Live Partner Key**. Bấm **Tải shop** một lần để Javis lưu app (lần
   này Javis báo "chưa có shop nào cấp quyền" là bình thường).
4. Mở **Link cấp quyền** trên form, đăng nhập bằng **tài khoản shop**, chọn thời hạn cấp quyền (nên
   chọn dài nhất, tối đa 1 năm), bấm đồng ý. Trang báo "Đã cấp quyền" là xong.
5. Quay lại form, bấm **Tải shop**, chọn shop, lưu.
6. Sang tab **Tạo chatbot**, tạo bot mới hoặc gắn tài khoản này vào bot có sẵn.

Xem thêm các lưu ý khi chạy (luật sàn, nhân viên trả lời, ảnh, thẻ sản phẩm) ở
[hướng dẫn chung TikTok Shop và Shopee](tiktok-shop-shopee-chat.md).

## Hai mốc thời hạn cần nhớ

- **Cấp quyền shop:** tối đa **1 năm** (người bán chọn lúc cấp quyền). Xem ngày hết hạn trong Kênh
  Người Bán, phần quản lý ứng dụng đối tác đã cấp quyền. Gần hết hạn thì mở lại Link cấp quyền.
- **Javis tắt quá 30 ngày** liên tục: token làm mới hết hạn, phải mở lại Link cấp quyền. Javis chạy
  bình thường thì tự làm mới mỗi 4 giờ, bạn không phải làm gì.

## Gặp lỗi thì xem ở đây

- **Javis báo "App chưa được Shopee mở quyền SellerChat"** (kèm lỗi `error_permission`): Shopee chưa
  mở SellerChat cho app. Quay lại bước 4, hỏi AM.
- **Javis báo "Shop này chưa được cấp quyền cho app":** chưa mở Link cấp quyền, hoặc đăng nhập nhầm
  shop. Mở lại link bằng đúng tài khoản shop.
- **Javis báo "Shopee không trả mã shop":** bạn đã đăng nhập bằng **tài khoản chính quản lý nhiều
  shop** (main account). Mở lại Link cấp quyền, đăng nhập bằng tài khoản của từng shop.
- **Javis báo "Partner ID hoặc shop không hợp lệ (phải là dãy số)":** dán nhầm chỗ, hoặc có khoảng
  trắng thừa. Partner ID chỉ gồm chữ số.
- **Trang cấp quyền của Shopee báo lỗi tên miền chuyển hướng:** Live Redirect URL Domain của app khác
  tên miền Javis đang dùng. Chép lại đúng dòng trên form, dán vào app, lưu, thử lại.
- **Báo sai chữ ký (Wrong sign) hoặc sai Partner:** thường do dán khoá **Test** thay vì **Live**, hoặc
  dán Partner Key của app khác. Dán lại đúng cặp Live.
- **Trang "Link cấp quyền đã hết hạn":** link chỉ dùng được một lần và trong 30 phút. Mở lại link mới
  từ form.

## Không xin được quyền thì sao

- **Dùng gói Pancake hội thoại:** Pancake đã có sẵn quyền chat Shopee. Bạn nối shop vào Pancake, rồi
  dán token của page vào Javis là chạy, không cần xin quyền gì (xem
  [hướng dẫn Pancake](pancake-inbox.md)).
- Nếu sau này Shopee mở SellerChat cho app của bạn, chuyển sang đường thẳng thì nhớ **tắt tài khoản
  Pancake của shop đó** trong Javis, kẻo khách nhắn một lần bị trả lời hai lần.

## Nguồn

- [Shopee Việt Nam: Điều kiện sử dụng và quy trình xét duyệt Open API](https://banhang.shopee.vn/edu/article/8449)
- [Shopee Malaysia: Thời hạn cấp quyền Open API](https://seller.shopee.com.my/edu/article/3642)
- [Shopee Philippines: Open API cho người bán](https://seller.shopee.ph/edu/article/7510)
- [Hướng dẫn cho nhà phát triển mới của Shopee Brazil, trích trong EcomPHP/shopee-php](https://github.com/EcomPHP/shopee-php/issues/71)
- [HexaSync: Tạo Shopee App trên Shopee Open Platform Console](https://www.hexasync.vn/huong-dan/ket-noi/shopee/tao-shopee-app)
- [Qiscus: Shopee Chat](https://documentation.qiscus.com/app-center/shopee)
