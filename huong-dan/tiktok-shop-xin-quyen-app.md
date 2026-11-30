# Xin quyền app TikTok Shop để Javis trả lời chat người mua

Muốn gói **TikTok Shop: Chat với người mua** chạy, bạn cần một **app của riêng shop** trên TikTok Shop
Partner Center, và app đó phải được TikTok Shop **duyệt quyền Customer Service** (quyền đọc và trả lời
chat của người mua). Hướng dẫn này đi từng bước, từ lúc chưa có gì tới lúc có đủ 3 thứ dán vào Javis:

- **App key**
- **App secret**
- **Service ID**

Phần khó nhất là chờ TikTok Shop duyệt quyền Customer Service. TikTok Shop không công bố thời gian
duyệt, nên hãy làm sớm và tính theo ngày đến vài tuần.

> Tên menu trong Partner Center là tiếng Anh, hướng dẫn giữ nguyên tên đó để bạn dễ tìm. TikTok Shop
> có thể đổi giao diện, nên nếu một nút nằm chỗ khác, hãy tìm theo tên.

## Trước khi bắt đầu

Kiểm đủ 6 điều này trước, thiếu một cái là dễ bị kẹt giữa chừng:

1. **Shop TikTok Shop Việt Nam đang bán và đã xác minh xong** (xác minh doanh nghiệp hoặc cá nhân
   trong Seller Center).
2. **Đăng nhập bằng tài khoản chính của shop** (main account), không dùng tài khoản phụ của nhân viên.
   TikTok Shop yêu cầu tài khoản chính có cả vai trò chăm sóc khách hàng.
3. **Shop đã có Account Manager** (người quản lý tài khoản, hay gọi tắt là AM). TikTok Shop bắt
   buộc có AM mới cho đăng ký nhà phát triển. Chưa có thì nhắn bộ phận hỗ trợ trong Seller Center
   xin gán AM trước.
4. **Giấy tờ khớp nhau:** nếu là doanh nghiệp, giấy phép kinh doanh phải đăng ký ở Việt Nam, và tên
   người đại diện trên giấy phép phải trùng với tài khoản shop.
5. **Một email** để làm tài khoản nhà phát triển (nên là email của công ty hoặc của chủ shop).
6. **Javis mở được bằng địa chỉ https**, ví dụ `https://javis.tenmien.vn` (tên miền riêng hoặc
   Cloudflare Tunnel). Địa chỉ `.ts.net` của Tailscale không dùng được, vì TikTok Shop ở ngoài mạng
   của bạn.

## Bước 1. Đăng ký nhà phát triển trên Partner Center

1. Mở **partner.tiktokshop.com**.
   (Shop ở Mỹ dùng trang riêng là partner.us.tiktokshop.com. Gói Javis mới thử cho shop ngoài Mỹ.)
2. Bấm đăng ký, tạo tài khoản Partner bằng email ở trên.
3. Chọn **khu vực kinh doanh là Việt Nam**. Chọn kỹ: khu vực này **không đổi được** về sau, và phải
   khớp với giấy phép kinh doanh.
4. Ở bước chọn loại đối tác, chọn **Seller in-house developer** (nhà phát triển của chính người bán),
   danh mục **TikTok Shop Seller**. Đây là loại dành cho shop tự làm công cụ cho shop mình.
5. Nếu Partner Center cho chọn thêm danh mục **Customer Service**, hãy chọn luôn. Theo tài liệu của
   TikTok Shop, API Customer Service hiện ra cho đối tác có chọn danh mục này.
6. Bước tiếp theo, **liên kết tài khoản TikTok Shop**: đăng nhập bằng tài khoản chính của shop.
   Partner Center tự kiểm tra shop.
7. Chờ duyệt đăng ký. Xong sẽ có thông báo trong Partner Center và qua email.

Nếu gặp thông báo **"not eligible for seller developer registration"** (hoặc mã lỗi `36010071`):
thường là shop chưa có AM hoặc chưa đủ điều kiện. Nhắn AM hoặc bộ phận hỗ trợ, hỏi họ mở đăng ký
nhà phát triển cho shop.

## Bước 2. Tạo app (Custom app)

1. Trên thanh menu, vào **App & Service**, bấm **Create app & service** (góc trên bên phải).
2. Chọn loại **Custom app**. Đây là app dùng riêng cho shop của bạn: chia sẻ bằng link cấp quyền,
   không lên chợ ứng dụng của TikTok Shop, và **không cần duyệt app** khi dùng cho ít hơn 25 shop.
3. Điền thông tin:
   - **Tên app:** ví dụ `Javis CSKH Shop ABC`.
   - **Danh mục dịch vụ:** chọn **Customer Service** nếu có, không có thì chọn danh mục gần nhất.
   - **Thị trường:** Việt Nam. **Loại người bán:** người bán trong nước (local seller).
4. Bật **Enable API** (cho phép app gọi API của TikTok Shop).
5. Ô **Redirect URL**: dán địa chỉ chuyển hướng mà Javis hiện ra. Cách lấy:
   - Trong Javis, mở **Chatbot**, tab **Tài khoản bot**, bấm **Thêm tài khoản**, chọn **TikTok Shop**.
   - Form hiện địa chỉ dạng `https://javis.tenmien.vn/ext/tiktok-shop-inbox/callback`. Chép nguyên
     địa chỉ đó.
   - Lưu ý: mở Javis bằng đúng tên miền https của bạn rồi mới chép. Mở bằng IP hay `localhost` thì
     địa chỉ sai.
6. Phần **Webhook** để trống. Javis tự hỏi TikTok Shop vài giây một lần nên không cần webhook.
7. Lưu app.
8. Mở app vừa tạo, vào **Basic Information** (hoặc khối **Credentials**), chép lại 3 thứ:
   - **App key**
   - **App secret** (đang bị che, bấm hiện ra)
   - **Service ID**

**App secret giống như mật khẩu.** Đừng gửi qua chat, đừng dán lên trang web lạ. Chỉ dán vào form
của Javis: Javis mã hoá rồi mới lưu, và chỉ gửi nó tới TikTok Shop.

## Bước 3. Bật quyền API cho app

1. Vào **App & Service**, chọn app, bấm **Manage**, rồi **Manage API**.
2. Bật **Shop Authorized Information**. Javis cần quyền này để biết app được cấp quyền cho shop nào
   và lấy mã shop.
3. Tìm **Customer Service** (mã quyền `seller.customer_service`), bấm xin quyền (Apply).
   Quyền này **mặc định tắt** và phải được TikTok Shop duyệt riêng. Xem bước 4 để viết đơn.
4. Nếu **không thấy Customer Service trong danh sách**: một số tài khoản không tự bật được mà phải
   xin TikTok Shop cấp. Gửi yêu cầu qua AM, hoặc mở yêu cầu hỗ trợ (ticket) trong Partner Center,
   nói rõ bạn là người bán tự làm công cụ chăm sóc khách cho shop mình.
5. **Chỉ bật quyền cần dùng.** TikTok Shop ghi rõ bật thừa quyền làm việc duyệt lâu hơn. Gói Javis
   chỉ cần 2 quyền ở trên.

## Bước 4. Viết đơn xin quyền Customer Service

TikTok Shop dành API này cho **người bán hoặc đối tác tự làm công cụ chăm sóc khách qua chat**, có
màn hình chat thật đang chạy. Người bán có đội kỹ thuật riêng (danh mục TikTok Shop Seller) có thể
được duyệt riêng. Đơn càng rõ thì càng dễ qua.

Chuẩn bị:

- **2 đến 4 ảnh chụp màn hình** Javis: trang **Chatbot**, tab **Hòm thư bot** có khung chat, và tab
  **Tạo chatbot** với cài đặt bot. Nếu được, quay một video ngắn 1 đến 2 phút: tin khách tới, bot trả lời, nhân viên vào trả lời
  tay.
- **Tên shop và Shop ID**.
- **Số cuộc chat ước tính mỗi ngày**.

Mẫu mô tả để dán vào đơn (tiếng Anh, sửa phần trong ngoặc vuông):

```
App purpose: an in-house customer service tool for our own TikTok Shop
([shop name], Shop ID [shop id], Vietnam). We are the seller and build this
tool for our shop only.

How it works: buyer messages appear in our own support inbox. An AI assistant
answers common questions (product details, stock, sizes, order status,
shipping time). Our staff can read every conversation and take over at any
time; when a staff member replies, the assistant stops answering that chat.

Data: we only access our own shop's conversations. Data is stored on our own
server, access tokens are encrypted, and nothing is shared with or sold to
third parties.

Policy: we only reply to buyers who contact us first, we do not send
marketing spam, and we never ask buyers to move off TikTok Shop.

Expected volume: about [number] conversations per day.
```

## Bước 5. Chờ duyệt và xử lý khi bị từ chối

- Theo dõi trạng thái trong **Manage API** và email. TikTok Shop không công bố thời gian duyệt.
- **Bị từ chối:** đọc kỹ lý do, bổ sung đúng chỗ còn thiếu (thường là ảnh chụp, mô tả cách dùng,
  hoặc cách bảo vệ dữ liệu), rồi nộp lại. Nhờ AM hỏi thêm nếu lý do không rõ.
- Một số thị trường còn có **bước duyệt bảo mật dữ liệu** riêng. Nếu Partner Center yêu cầu, điền
  bảng câu hỏi theo đúng thực tế: dữ liệu nằm trên máy chủ của bạn, token được mã hoá, không chia sẻ
  cho ai.

## Bước 6. Nối app vào Javis

Khi quyền Customer Service đã được duyệt:

1. Cài gói **TikTok Shop: Chat với người mua** ở Javis Store (nếu chưa cài).
2. Mở **Chatbot**, tab **Tài khoản bot**, bấm **Thêm tài khoản**, chọn **TikTok Shop**.
3. Dán **App key**, **App secret**, **Service ID**. Bấm **Tải shop** một lần để Javis lưu app (lần
   này Javis báo "chưa có shop nào cấp quyền" là bình thường).
4. Mở **Link cấp quyền** trên form, đăng nhập **tài khoản chính của shop**, bấm đồng ý. Trang báo
   "Đã cấp quyền" là xong.
5. Quay lại form, bấm **Tải shop**, chọn shop, lưu.
6. Sang tab **Tạo chatbot**, tạo bot mới hoặc gắn tài khoản này vào bot có sẵn.

Xem thêm các lưu ý khi chạy (luật sàn, nhân viên trả lời, ảnh, thẻ sản phẩm) ở
[hướng dẫn chung TikTok Shop và Shopee](tiktok-shop-shopee-chat.md).

## Gặp lỗi thì xem ở đây

- **Lỗi có mã `105005`, hoặc báo thiếu quyền (scope):** app chưa có đủ quyền. Bật quyền còn thiếu
  trong **Manage API**, rồi **mở lại Link cấp quyền** để shop cấp lại. Quyền mới chỉ có hiệu lực sau
  khi shop cấp quyền lại.
- **Javis báo "App cần quyền Customer Service do TikTok Shop duyệt":** quyền Customer Service chưa
  được duyệt, hoặc được duyệt sau lúc shop cấp quyền. Chờ duyệt xong rồi mở lại Link cấp quyền.
- **Javis báo "Shop này chưa được cấp quyền cho app":** chưa mở Link cấp quyền, hoặc đăng nhập nhầm
  tài khoản (tài khoản phụ, shop khác). Mở lại link bằng tài khoản chính.
- **Trang cấp quyền của TikTok Shop báo lỗi địa chỉ chuyển hướng:** Redirect URL trong app khác với
  địa chỉ Javis đang hiện. Chép lại đúng địa chỉ trên form, dán vào app, lưu, thử lại.
- **Trang "Link cấp quyền đã hết hạn":** link chỉ dùng được một lần và trong 30 phút. Mở lại link
  mới từ form.
- **Javis tắt quá lâu, token hết hạn:** mở lại Link cấp quyền là chạy lại, không mất cài đặt bot.
- **Nối từ 25 shop trở lên vào một app:** TikTok Shop yêu cầu duyệt app. Với một shop thì không cần.

## Không xin được quyền thì sao

- **Dùng gói Pancake hội thoại:** Pancake đã có sẵn quyền chat của TikTok Shop. Bạn nối shop vào
  Pancake, rồi dán token của page vào Javis là chạy, không cần xin quyền gì (xem
  [hướng dẫn Pancake](pancake-inbox.md)).
- **Chat TikTok cá nhân** (không phải TikTok Shop) không đi qua API này. Dùng gói **Zernio** (xem
  [hướng dẫn Zernio](zernio.md)).

## Nguồn

Tài liệu chính thức trên TikTok Shop Partner Center (cần đăng nhập để xem đầy đủ):

- [Seller developer onboarding](https://partner.tiktokshop.com/docv2/page/seller-developer-onboarding-onepager)
- [Developer onboarding](https://partner.tiktokshop.com/docv2/page/developer-onboarding)
- [Create your app](https://partner.tiktokshop.com/docv2/page/create-your-app)
- [Access scope](https://partner.tiktokshop.com/docv2/page/access-scope)
- [Customer Service API overview](https://partner.tiktokshop.com/docv2/page/customer-service-api-overview)
- [App review process](https://partner.tiktokshop.com/docv2/page/app-review-process)
- [Partner authorization guide](https://partner.tiktokshop.com/docv2/page/partner-authorization-guide)
