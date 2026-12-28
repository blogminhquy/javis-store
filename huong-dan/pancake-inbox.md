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

## Nhóm Zalo cá nhân

Với page `pzl_`, chọn các nhóm bot được trả lời trong cài đặt bot. Khi có tin mới, nhóm chưa chọn
sẽ hiện trong danh sách chờ. Pancake có thể không báo ai được tag, nên hãy dùng chế độ Tự đánh giá
hoặc trả lời mọi tin trong nhóm đã chọn nếu chế độ chỉ trả lời khi được gọi không nhận được tag.

Ở cài đặt tài khoản Pancake, nhập UID hoặc tên hiển thị của từng nhân viên vào ô **Nhân viên trong
nhóm Zalo**, cách nhau bằng dấu phẩy. Ưu tiên UID như `pzl_u_123` vì hai người có thể trùng tên.
Bot không trả lời tin của các nick này. Đặt số phút nhường tay trên bot để nó tạm im sau tin nhân viên.

## Khi câu trả lời không tới được khách

Từ bản 1.5.0, Pancake lỗi nhất thời thì Javis tự gửi lại, tối đa ba lần. Hết giờ chờ mà chưa rõ
tin đã đi hay chưa, Javis đọc lại cuộc chat trên Pancake: thấy tin rồi thì thôi, chưa thấy mới gửi
lại, nên khách không nhận hai tin giống nhau.

Vẫn không gửi được thì lý do nằm trên thẻ bot cho tới câu trả lời sau đi được. Với bản Javis có
dấu báo giao tin, câu đó trong Hộp thư còn có dấu đỏ và chuông báo cho bạn. Câu dài gửi dở thì ghi
rõ đã gửi được mấy phần.

## Những điều nên biết trước

- **Luật sàn:** Shopee và TikTok Shop phạt shop khi chat kéo khách ra ngoài sàn (xin số điện thoại,
  mời qua Zalo, gửi link ngoài). Hãy dặn rõ điều này trong file Agent của bot.
- Khi Pancake cung cấp tên nhân viên, Javis ghi nhận người đã trả lời và nhường tay theo cài đặt của bot.
- Quảng cáo TikTok, lời chào tự động và tin từ Public API không làm bot nhường tay. Mặc định,
  Javis dùng giờ gửi trên Pancake để nhận diện lời chào ngay sau quảng cáo hoặc tin khách.
  Các tin page không tên khác được xử lý như tin từ app người bán, kể cả ảnh và file.
- Nếu page chỉ gửi tin tự động khi không có tên nhân viên, vào cài đặt tài khoản Pancake,
  chọn **Tin page không có tên nhân viên** rồi chọn **Luôn coi là tự động**. Khi đó tin từ app
  người bán thiếu tên nhân viên cũng không làm bot nhường tay.
- Javis mặc định hỏi Pancake 10 giây một lần, chỉnh được từ 5 đến 120 giây trong cài đặt của tài
  khoản kênh.
