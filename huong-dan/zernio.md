# Zernio: đăng bài đa kênh ngay trong Javis

Mỗi ngày mở 5, 7 app để đăng cùng một bài là mất nửa tiếng, chưa kể quên kênh, sai giờ, ảnh lệch
khung. Kết nối [Zernio](https://zernio.link/JavisOS) với Javis thì chỉ cần **một câu lệnh trong
chat**: Javis soạn bài, chỉnh cho từng kênh, lên lịch đúng giờ vàng và đăng cùng lúc lên tất cả
trang của bạn.

> **[👉 Đăng ký Zernio miễn phí](https://zernio.link/JavisOS)**
>
> Zernio có gói miễn phí để bắt đầu. Đăng ký qua link này là bạn ủng hộ Javis tiếp tục phát triển.

---

## Zernio làm được gì cho bạn

- **Một bài, lên mọi kênh.** Facebook, Instagram, TikTok, YouTube, LinkedIn, X (Twitter), Threads,
  Pinterest, Bluesky, Reddit, Snapchat, Telegram, Google Business Profile và nhiều kênh khác.
  Mỗi kênh một nội dung riêng nếu muốn, trong cùng một lần đăng.
- **Lên lịch theo giờ vàng.** Javis xem giờ nào khách của bạn tương tác nhiều nhất rồi đặt lịch
  đúng lúc đó.
- **Hàng chờ đăng tự động.** Đặt sẵn khung giờ mỗi tuần, bài mới tự xếp vào ô trống kế tiếp.
- **Kiểm tra trước khi đăng.** Bắt lỗi quá số ký tự, thiếu ảnh cho Instagram hay TikTok, sai định
  dạng video, trước khi bài lên mạng.
- **Số liệu và sức khoẻ tài khoản.** Lượt xem, tương tác, người theo dõi, tài khoản nào đang lỗi
  kết nối.
- **Trả lời bình luận và lượt nhắc tên** ngay từ chat, không phải mở từng app.
- **Nhiều thương hiệu, nhiều khách hàng.** Mỗi thương hiệu một hồ sơ riêng, hợp cho agency và
  người làm nhiều shop.

## Bước 1. Có tài khoản Zernio

1. [Đăng ký Zernio miễn phí](https://zernio.link/JavisOS) (hoặc đăng nhập nếu đã có).
2. Trong Zernio, **kết nối các trang mạng xã hội** bạn muốn đăng: Facebook, Instagram, TikTok...
   Đây là bước duy nhất phải làm bên Zernio, Javis không tự đăng nhập hộ các mạng xã hội.

## Bước 2. Lấy API key

1. Vào [trang API Keys của Zernio](https://zernio.com/dashboard/api-keys).
2. Bấm tạo key mới, đặt tên dễ nhớ (vd "Javis"), rồi **copy key dạng `sk_...`**.

Giữ key như mật khẩu. Lỡ lộ thì quay lại trang đó xoá key cũ, tạo key mới.

## Bước 3. Kết nối trong Javis

1. Mở Javis, vào **Javis Store**, tab **Kết nối**, tìm **Zernio** rồi bấm **Cài đặt**.
2. Vào trang **Kết nối**, chọn **Zernio**, dán API key, bấm **Kết nối**.
3. Muốn Javis đăng bài thật thì nâng kết nối lên **Toàn quyền** (xem bảng dưới).

## Chọn mức quyền

| Mức | Javis làm được |
|---|---|
| **Chỉ đọc** (mặc định) | Xem tài khoản, bài đã lên lịch, số liệu, giờ đăng tốt nhất, bình luận. Kiểm tra trước nội dung bài, không đăng. |
| **Ghi nháp** | Thêm: tạo và sửa hồ sơ thương hiệu, khung giờ trong hàng chờ, tải ảnh lên. Vẫn chưa đăng bài. |
| **Toàn quyền** | Thêm: tạo, lên lịch, đăng ngay, sửa, gỡ, xoá bài; trả lời bình luận và lượt nhắc tên; dùng mọi tính năng còn lại của Zernio (nhắn tin, quảng cáo, liên hệ...). |

**Lưu ý:** ở mức Toàn quyền, bài đăng **lên mạng thật** bằng tài khoản của bạn và khách hàng thấy
ngay. Javis để mặc định Chỉ đọc; hãy nâng quyền khi bạn đã sẵn sàng.

## Thử ngay

- "Mình đang kết nối những kênh nào trên Zernio?"
- "Viết bài giới thiệu sản phẩm X, đăng lên Facebook và Instagram lúc 8 giờ tối mai."
- "Đăng video này lên TikTok, YouTube Shorts và Reels, mỗi kênh một caption phù hợp."
- "Tuần này mình nên đăng vào giờ nào để được nhiều tương tác nhất?"
- "Bài nào tuần trước được xem nhiều nhất? So với tuần trước nữa."
- "Có bình luận nào chưa trả lời không? Gợi ý câu trả lời giúp mình."

## Cho bot trả lời tin nhắn TikTok, WeChat, LINE... (từ gói 1.1.0)

Gói Zernio còn mang một **kênh Hộp thư**: tin nhắn của các tài khoản đã nối trong Zernio vào thẳng
Hộp thư của Javis, bot Javis trả lời khách, bạn trả lời tay ngay trong Hộp thư khi cần. Hợp nhất
với những mạng Javis chưa có kênh riêng: **TikTok, LINE, X, Bluesky, Reddit, iMessage, SMS**.

Javis tự hỏi Zernio vài giây một lần, nên **không cần tên miền, không cần webhook**. Cần Javis
0.675.1 trở lên.

1. Trong Javis, mở trang **Chatbot**, tab **Tài khoản bot**, bấm **Thêm tài khoản**, chọn **Zernio**.
2. Ô **Kết nối Zernio** tự chọn kết nối Zernio đã có ở trang Kết nối (Bước 3), nên không phải dán lại API key.
   Chưa nối thì bấm **Mở Kết nối** để nối một lần, hoặc chọn **Không dùng** rồi dán API key riêng. Chọn tài
   khoản cần nối trong ô **Tài khoản** (bấm **Tải tài khoản** nếu danh sách chưa hiện).
3. Lưu, rồi tạo bot (hoặc gắn vào bot có sẵn) ở tab **Tạo chatbot**.

**Những điều nên biết trước:**

- **TikTok:** phải là **tài khoản Business** (TikTok cá nhân không mở tin nhắn qua API; chuyển
  sang Business trong app TikTok là miễn phí). Chỉ trả lời được người **nhắn trước**, tối đa **10
  tin trong 48 giờ** kể từ tin cuối của khách, nên bot gửi mỗi câu trả lời thành một tin.
- **WeChat:** Zernio chỉ nối **WeChat Official Account đã xác minh**, không nối WeChat cá nhân.
  Javis cũng có sẵn kênh WeChat riêng; nối cả hai thì form sẽ cảnh báo để khách không bị trả lời
  hai lần.
- **Facebook, Instagram, Telegram, WhatsApp, Slack** đã có kênh riêng trong Javis, nên form cũng
  cảnh báo trước khi nối lại qua Zernio.
- **Gửi tin cần workspace Zernio bật thanh toán.** Mỗi tháng 10.000 tin gửi đi được miễn phí, sau
  đó 1 USD cho 10.000 tin. Đọc tin thì không tính phí.
- Workspace miễn phí của Zernio được gọi API 60 lần mỗi phút, nên Javis mặc định hỏi 15 giây một
  lần. Muốn nhanh hơn hay chậm hơn thì chỉnh trong cài đặt của tài khoản kênh.

## Câu hỏi thường gặp

**Zernio báo chuyển sang MCP v2, tôi có phải nối lại không?**
Không. Kết nối cũ chạy tiếp, và ngày 7/3/2027 Zernio tự chuyển nó sang v2 với đúng API key đang dùng. Kết nối tạo từ gói
1.4.0 trở đi dùng v2 ngay. Tên vài công cụ đổi theo (ví dụ `posts_create` thành `create_post`), nên quy trình hay chỉ
dẫn nào bạn viết có gọi đích danh tên cũ thì sửa lại; bạn nói bằng lời thường thì không phải làm gì.

**Có nhiều trang cùng một mạng (vd 3 fanpage) thì sao?**
Javis hỏi lại bạn muốn đăng lên trang nào, không tự đoán.

**Đăng ảnh, video từ máy được không?**
Được. Javis xin Zernio một link tải lên, đưa tệp lên rồi gắn vào bài.

**Bài đăng lỗi thì sao?**
Nhờ Javis "xem các bài đăng lỗi", nó liệt kê lý do và đăng lại khi bạn đồng ý.

## Tài liệu Zernio

Hướng dẫn đầy đủ các tính năng của Zernio: [docs.zernio.com](https://docs.zernio.com).
