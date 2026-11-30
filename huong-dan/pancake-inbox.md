# Pancake: đưa chat Shopee, TikTok Shop, Lazada vào Hộp thư của Javis

Shopee và TikTok Shop không mở cửa chat cho ứng dụng nhỏ, nhưng Pancake (pages.fm) thì đã nối sẵn
bằng API chính thức của từng sàn. Gói **Pancake hội thoại** (từ bản 1.2.0) đưa hộp thư của các page
trên Pancake vào thẳng **Hộp thư của Javis**: bot Javis trả lời khách, bạn trả lời tay ngay trong
Javis khi cần, nhân viên vẫn chat trên Pancake như cũ.

Javis tự hỏi Pancake vài giây một lần, nên **không cần tên miền** và **không tốn thêm suất webhook**
trong gói Pancake. Cần Javis 0.675.1 trở lên.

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

1. Mở page trên [pages.fm](https://pages.fm).
2. Vào **Cài đặt**, **Công cụ**. Page đã có Page Access Token thì **chép token đó, đừng bấm tạo lại**
   (token mới làm hỏng các ứng dụng khác đang dùng token cũ). Chưa có thì bấm tạo.
3. Page ID là phần sau `pages.fm/` trên thanh địa chỉ khi mở page.

## Bước 2. Thêm tài khoản trong Javis

1. Cài gói **Pancake hội thoại** ở Javis Store (đã cài thì bấm **Có bản mới**).
2. Mở trang **Chatbot**, tab **Tài khoản bot**, bấm **Thêm tài khoản**, chọn **Pancake**.
3. Dán Page ID và Page Access Token, bấm **Kiểm tra page**. Thấy hiện "Shopee · spo_..." là đúng.
4. Lưu, rồi tạo bot (hoặc gắn vào bot có sẵn) ở tab **Tạo chatbot**.

## Những điều nên biết trước

- **Luật sàn:** Shopee và TikTok Shop phạt shop khi chat kéo khách ra ngoài sàn (xin số điện thoại,
  mời qua Zalo, gửi link ngoài). Hãy dặn rõ điều này trong file Agent của bot.
- **Nhân viên trả lời trên Pancake** thì tin đó hiện trong Hộp thư của Javis và bot tự nhường, như
  với Zalo OA hay Messenger.
- **Tin tự động của page** (lời chào, trả lời nhanh của sàn) không làm bot nhường và không được bot
  trả lời lại.
- Javis mặc định hỏi Pancake 10 giây một lần, chỉnh được từ 5 đến 120 giây trong cài đặt của tài
  khoản kênh.
- Chỉ chat riêng (inbox). Bình luận dưới bài vẫn đọc và trả lời được qua kết nối Pancake (nhờ Javis
  trong chat), nhưng chưa vào Hộp thư.
