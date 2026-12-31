# Kết nối Google Photos với Javis

Kết nối xong, bạn nhắn Javis: "Lấy ảnh trong Google Photos để đăng bài". Javis gửi một link. Bạn mở link trên máy tính
hoặc điện thoại, chọn ảnh ngay trên trang của Google, bấm **Xong**. Javis nhận đúng những ảnh đó và dùng luôn.

Chạy được cả khi Javis nằm trên máy chủ (VPS).

## Làm được và không làm được

| Làm được | Không làm được |
|---|---|
| Lấy ảnh và video bạn chọn, tới 2.000 mục mỗi lần | Tự xem hay tự tìm trong thư viện của bạn |
| Ảnh HEIC của iPhone được lưu thành JPEG để ở đâu cũng xem được | Tải ảnh từ Javis lên Google Photos |
| Thu nhỏ ảnh khi cần đăng bài, hoặc giữ tệp gốc | Sửa, chia sẻ hay xoá ảnh trong Google Photos |

Đây là giới hạn của Google, không phải của Javis: từ 31/3/2025 Google không cho ứng dụng ngoài nào đọc cả thư viện nữa.
Muốn tìm ảnh cũ, bạn gõ vào ô tìm kiếm trên trang chọn ảnh của Google: tìm được theo từ khoá, ngày, nơi chụp, tên album.

## Bước 1. Bật API

**Đã đấu Gmail, Lịch, Ads hay dịch vụ Google khác trong Javis:** bạn có sẵn key rồi. Mở
[Google Photos Picker API](https://console.cloud.google.com/apis/library/photospicker.googleapis.com), chọn đúng project
chứa key đó, bấm **Enable**. Xong thì sang bước 2.

**Chưa có key nào của Google**, làm một lần, khoảng 10 phút:

1. Mở [Google Photos Picker API](https://console.cloud.google.com/apis/library/photospicker.googleapis.com), tạo project
   mới, bấm **Enable**.
2. Mở [Audience](https://console.cloud.google.com/auth/audience), chọn **External**, rồi bấm **Publish app**. Để ở Testing
   cũng dùng được, nhưng phải thêm email của bạn vào Test users, và cứ 7 ngày Google bắt đăng nhập lại.
3. Mở [Tạo OAuth client](https://console.cloud.google.com/apis/credentials/oauthclient), chọn loại **Ứng dụng web**.
4. Ở ô **URI chuyển hướng được ủy quyền**, dán địa chỉ mà Javis hiện sẵn trong khung kết nối.
5. Tải tệp JSON của client về máy.

Javis trên máy chủ cần có tên miền (https), vì Google không nhận địa chỉ là số IP.

## Bước 2. Kết nối trong Javis

1. Vào **Store**, cài gói **Google Photos**, mở **Kết nối**.
2. Có key rồi thì bấm **Dùng lại key**. Chưa có thì kéo thả tệp JSON vào ô.
3. Bấm đăng nhập, chọn đúng tài khoản Google **đang giữ ảnh**.
4. Google báo "ứng dụng chưa được xác minh" thì bấm **Nâng cao**, rồi **Tiếp tục**: đây là ứng dụng của chính bạn.

Nhiều tài khoản Google thì thêm mỗi tài khoản một kết nối.

## Bước 3. Dùng

- "Lấy 5 ảnh trong Google Photos, thu nhỏ để đăng Facebook"
- "Cho anh chọn ảnh chuyến Đà Lạt trong Google Photos rồi viết bài"
- "Lấy video trong Google Photos về brain"

Javis gửi link. Mở link phải đăng nhập đúng tài khoản Google đã kết nối. Bấm **Xong** là link hết tác dụng, muốn lấy
thêm thì nhờ Javis gửi link mới.

## Ảnh nằm ở đâu

Ảnh được lưu trên máy chạy Javis, thường trong thư mục attachments của brain. Google bỏ vị trí chụp khỏi tệp trước khi
đưa cho Javis. Khi bạn nhờ Javis xem hay sửa một ảnh, ảnh đó được gửi tới nhà cung cấp AI bạn đang dùng.

Gỡ quyền: xoá kết nối trong Javis, hoặc gỡ ứng dụng ở [trang quyền của Google](https://myaccount.google.com/permissions).

## Gặp lỗi

| Javis báo | Cách xử lý |
|---|---|
| API này chưa được bật | Làm lại bước bật API, đúng project chứa key, rồi chờ vài phút |
| Phiên đăng nhập hỏng hoặc hết hạn | Bấm Kết nối lại. Cứ 7 ngày lại bị thì ứng dụng còn ở Testing: bấm Publish app |
| Tài khoản chưa có Google Photos | Mở photos.google.com một lần bằng tài khoản đó, hoặc đăng nhập tài khoản đang giữ ảnh |
| Phiên chọn ảnh đã kết thúc | Nhờ Javis gửi link mới |
