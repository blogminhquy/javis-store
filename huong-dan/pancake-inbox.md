# Pancake: đưa chat và bình luận Shopee, TikTok Shop, Lazada vào Hộp thư của Javis

Shopee và TikTok Shop không mở cửa chat cho ứng dụng nhỏ, nhưng Pancake (pages.fm) thì đã nối sẵn
bằng API chính thức của từng sàn. Gói **Pancake hội thoại** đưa hộp thư (từ bản 1.2.0) và bình luận
(từ bản 1.3.0) của các page trên Pancake vào thẳng **Hộp thư của Javis**: bot Javis trả lời khách,
bạn trả lời tay ngay trong Javis khi cần, nhân viên vẫn chat trên Pancake như cũ.

Mặc định Javis tự hỏi Pancake vài giây một lần, nên **không cần tên miền** và **không tốn thêm suất
webhook** trong gói Pancake. Máy có tên miền HTTPS thì bật thêm webhook (mục cuối) để tin tới ngay.
Cần Javis 0.675.1 trở lên; bình luận hiện đúng mục Bình luận từ bản Javis có hỗ trợ bình luận của
kênh Store.

## Nối được những gì

Mỗi page trên Pancake là một tài khoản kênh trong Javis. Javis đọc mạng của page từ Page ID:

| Page ID bắt đầu bằng | Mạng |
|---|---|
| `spo_` | Shopee |
| `tts_` | TikTok Shop |
| `tt_`, `ttm_` | TikTok |
| `lzd_` | Lazada |
| `ln_` | LINE |
| `tk_` | Tokopedia |
| dãy số | Facebook |
| `igo_`, `zl_`, `pzl_`, `tl_`, `wa_` | Instagram, Zalo, Telegram, WhatsApp |

Facebook, Instagram, Zalo, Telegram, WhatsApp đã có kênh riêng trong Javis. Nối lại qua Pancake thì
form sẽ cảnh báo trước, vì khách nhắn một lần có thể bị trả lời hai lần.

## Bước 1. Lấy Page ID và Page Access Token

Làm một lần cho mỗi page, cần quyền quản trị page trên Pancake:

1. Mở page trên [pages.fm](https://pages.fm). Chép luôn link trên thanh địa chỉ: Javis tự lấy Page ID
   từ link đó.
2. Vào **Cài đặt**, **Công cụ**. Page đã có Page Access Token thì **chép token đó, đừng bấm tạo lại**
   (token mới làm hỏng các ứng dụng khác đang dùng token cũ). Chưa có thì bấm tạo.

## Bước 2. Thêm tài khoản trong Javis

1. Cài gói **Pancake hội thoại** ở Javis Store (đã cài thì bấm **Có bản mới**).
2. Mở trang **Chatbot**, tab **Tài khoản bot**, bấm **Thêm tài khoản**, chọn **Pancake**.
3. Dán link page (hoặc Page ID) và Page Access Token, bấm **Kiểm tra page**. Thấy hiện
   "Shopee · spo_..." là đúng, Javis tự chọn page đó.
4. Lưu, rồi tạo bot (hoặc gắn vào bot có sẵn) ở tab **Tạo chatbot**.

## Bình luận

Mỗi bình luận gốc dưới bài viết là một hội thoại riêng trong Hộp thư, các trả lời bên dưới gom chung
vào đó, đầu hội thoại có thẻ bài viết. Bạn trả lời trong Hộp thư thì câu đó hiện **công khai ngay dưới
bình luận**; bấm **Trả lời** ở một bình luận để đáp đúng bình luận ấy.

Chọn cách xử lý ở **Sửa tài khoản**, ô **Bình luận**:

- **Hiện trong Hộp thư, mình tự trả lời** (mặc định): bình luận vào Hộp thư, bot không tự trả lời.
- **Bot trả lời công khai dưới bình luận**: bot trả lời ngắn gọn, không xin số điện thoại, không mời
  ra ngoài sàn.
- **Không đọc bình luận.**

Lần đầu bật, bình luận cũ được coi là lịch sử: bot không trả lời lại bình luận của mấy hôm trước.

## Webhook (không bắt buộc)

Chỉ dùng khi Javis mở được từ Internet qua HTTPS (tên miền riêng hoặc Cloudflare Tunnel). Lợi ích:
khách nhắn là Javis đọc ngay, và Javis chỉ còn tự hỏi Pancake 2 phút một lần cho chắc.

1. Trên form thêm tài khoản Pancake, chép **Địa chỉ webhook** (một địa chỉ dùng chung cho mọi page).
2. Trên Pancake: **Cài đặt**, **Công cụ**, thẻ **Webhook**, dán địa chỉ, chọn sự kiện **Messaging**,
   bấm xác minh rồi lưu. Nhiều page: dùng nút **Sao chép** trên thẻ Webhook của Pancake.
3. Không cần bật gì thêm trong Javis: thấy webhook tới là Javis tự chuyển sang chế độ chờ báo.

Pancake tính thêm **1 suất kết nối** cho mỗi page bật webhook. Pancake tạm dừng webhook nếu địa chỉ
lỗi nhiều; lúc đó Javis vẫn tự hỏi 2 phút một lần, và sau 30 phút không thấy webhook thì quay về hỏi
vài giây một lần, khách vẫn được trả lời.

## Những điều nên biết trước

- **Luật sàn:** Shopee và TikTok Shop phạt shop khi chat kéo khách ra ngoài sàn (xin số điện thoại,
  mời qua Zalo, gửi link ngoài). Hãy dặn rõ điều này trong file Agent của bot.
- **Nhân viên trả lời trên Pancake** hoặc ngay trên app người bán của sàn (Shopee, TikTok Shop) thì
  tin đó, kể cả ảnh và file, hiện trong Hộp thư của Javis và bot tự nhường, như với Zalo OA hay
  Messenger.
- **Tin tự động của page** (lời chào, trả lời nhanh của sàn) không làm bot nhường và không được bot
  trả lời lại. Tin sàn tự trả lời mà không đánh dấu tự động vẫn hiện trong Hộp thư như tin của shop.
- Javis mặc định hỏi Pancake 10 giây một lần, chỉnh được từ 5 đến 120 giây trong cài đặt của tài
  khoản kênh.
