# WhatsApp cá nhân: quét QR như Zalo

Gói **WhatsApp cá nhân** (`javis.whatsapp`) cho Javis đọc và gửi tin WhatsApp bằng chính số của bạn. Bạn quét mã QR
bằng WhatsApp trên điện thoại, máy chạy Javis thành một **thiết bị liên kết**, giống mở WhatsApp Web trên máy tính.

> **Đây là đường KHÔNG chính thức.** Gói chạy trên [Baileys](https://github.com/WhiskeySockets/Baileys), thư viện của
> cộng đồng giả làm WhatsApp Web. WhatsApp có thể khoá số bạn dùng với nó. Đọc hết mục **Cảnh báo** trước khi cài.
> Cần nhắn khách số lượng lớn thì dùng WhatsApp Business API chính thức có sẵn trong Javis
> ([hướng dẫn](https://github.com/blogminhquy/javis-os/blob/main/docs/29-slack-whatsapp.md)).

Cần Javis 0.678.0 trở lên và Node.js 20+ trên máy chạy Javis.

## Cảnh báo

1. **Không chính thức.** WhatsApp và Meta không làm, không duyệt và không cho phép Baileys. Điều khoản của WhatsApp
   cấm ứng dụng không chính thức và nhắn tin tự động.
2. **Số có thể bị khoá tạm hoặc khoá hẳn,** không báo trước, kháng nghị thường không được. Dùng một **số phụ**, đừng
   dùng số chính hay số đang bán hàng.
3. **Dễ bị khoá nhất khi:** số mới đăng ký, nhắn người chưa từng nhắn mình, gửi nhiều tin giống nhau, gửi dồn dập, bị
   nhiều người chặn hoặc báo cáo.
4. **Không dùng để quảng cáo hay nhắn hàng loạt.**
5. **Phiên đăng nhập là toàn quyền tài khoản.** Thư mục phiên trên máy chạy Javis đọc được mọi tin và gửi tin thay bạn.
   Ai lấy được máy đó hay bản sao lưu của nó là lấy được WhatsApp của bạn. Tin nhắn được giải mã và lưu trên máy đó
   (300 tin gần nhất mỗi cuộc chat).
6. **Tin của người khác** (khách, bạn bè, nhóm) đi vào máy chạy Javis, và vào mô hình AI bạn chọn mỗi khi Javis đọc.
7. **Thiết bị liên kết:** quét xong, mục Thiết bị được liên kết trên điện thoại có thêm một thiết bị. Thôi dùng hoặc
   thấy lạ thì đăng xuất nó ngay trên điện thoại, rồi xoá kết nối trong Javis.
8. **14 ngày:** điện thoại phải mở WhatsApp có mạng ít nhất 14 ngày một lần, nếu không WhatsApp tự đăng xuất thiết bị
   liên kết.
9. **Có thể hỏng bất chợt** khi WhatsApp đổi giao thức, tới khi thư viện có bản vá. Javis chỉ đọc được tin từ lúc
   liên kết, cộng phần lịch sử WhatsApp gửi kèm khi quét.
10. **Chỉ cài từ Kho Javis.** Năm 2025 trên npm có bản Baileys giả mạo (`lotusbail`, hơn 56.000 lượt tải) lấy trộm tin
    và cài thiết bị của kẻ gian vào tài khoản người dùng. Gói này ghim đúng bản thư viện đã được đọc, kèm dấu vân tay
    của từng gói con.
11. **Bắt đầu ở mức Chỉ đọc.** Muốn Javis gửi tin thì nâng kết nối lên Toàn quyền ở trang Kết nối. Mọi tin Javis gửi
    đều mang tên bạn.

Màn quét QR trong Javis hiện đúng danh sách này (nút (i) cạnh câu cảnh báo), và phải tích "đã đọc" mới hiện mã.

## Javis tự hãm để giảm rủi ro

- Tối đa **6 tin mỗi phút**, **200 tin mỗi ngày**, cách nhau ít nhất 3 giây.
- Nhắn **người chưa từng nhắn số này** thì phải được bạn bảo rõ, và tối đa **5 người mới mỗi ngày**.
- Mỗi lần chỉ gửi cho **một** cuộc chat. Trước khi gửi hiện "đang soạn tin..." vài giây như người thật.
- Không bật trạng thái "đang online", nên điện thoại vẫn nhận thông báo như thường.
- Bị WhatsApp đăng xuất hay từ chối (403) thì dừng hẳn, không tự kết nối lại liên tục.

Các phanh này giảm rủi ro chứ **không bảo đảm** số không bị khoá: luật chống spam của WhatsApp không công bố và thay
đổi theo thời gian.

## Cài và quét

1. Javis: **Kho cài đặt**, tìm **WhatsApp cá nhân**, đọc màn đồng ý rồi cài.
2. **Kết nối**, chọn thẻ **WhatsApp cá nhân**, bấm **Kết nối**.
3. Đọc cảnh báo trong nút (i), tích ô đã đọc, bấm hiện mã QR. Lần đầu Javis tải thư viện, mất khoảng một phút.
4. Điện thoại: mở WhatsApp, vào **Thiết bị được liên kết**, chọn **Liên kết thiết bị**, quét mã.
5. Chờ Javis báo đã đăng nhập (vài giây đồng bộ lịch sử). Xong.

Muốn Javis gửi tin: trang Kết nối, bấm vào tài khoản WhatsApp, đổi mức quyền sang **Toàn quyền**.

## Javis làm được gì

| Việc | Tool |
|---|---|
| Xem đã kết nối chưa, số nào, đã gửi bao nhiêu hôm nay | `whatsapp_status` |
| Danh sách cuộc chat gần đây, số tin chưa đọc | `whatsapp_list_chats` |
| Tìm cuộc chat theo tên hay số | `whatsapp_search_chats` |
| Đọc một cuộc chat | `whatsapp_get_messages` |
| Tin mới trên mọi cuộc chat trong N phút | `whatsapp_get_new_messages` |
| Số này có WhatsApp không | `whatsapp_check_number` |
| Đánh dấu đã đọc | `whatsapp_mark_read` |
| Gửi một tin chữ | `whatsapp_send_message` |

Thử nhắn Javis: "Đọc tin WhatsApp mới trong một giờ qua", "Tìm cuộc chat WhatsApp với Lan".

**Chưa có ở bản 1.0.0:** gửi ảnh và file, tải ảnh khách gửi, kênh Hộp thư để bot tự trả lời khách.

## Thôi dùng

1. Trên điện thoại: WhatsApp, **Thiết bị được liên kết**, chọn thiết bị Javis, **Đăng xuất**.
2. Trong Javis: trang Kết nối, xoá kết nối WhatsApp. Javis xoá thư mục phiên và các tin đã lưu trên máy.

Làm cả hai bước. Chỉ xoá trong Javis thì thiết bị vẫn còn trên điện thoại cho tới khi bạn đăng xuất nó ở đó.

## Khắc phục sự cố

| Hiện tượng | Cách xử lý |
|---|---|
| Báo cần Node.js | Cài Node.js 20 trở lên trên máy chạy Javis (nodejs.org), rồi thử lại. |
| Không hiện mã, báo không tới được WhatsApp | Máy chạy Javis cần ra được internet tới web.whatsapp.com. |
| Mã hết hạn | Bấm lại để lấy mã mới, quét trong vòng vài chục giây. |
| `whatsapp_status` báo `logged_out` | Thiết bị đã bị đăng xuất (bạn gỡ trên điện thoại, hoặc điện thoại không online 14 ngày). Xoá kết nối, quét lại. |
| `whatsapp_status` báo `forbidden` | WhatsApp từ chối số này, có thể đã bị hạn chế hoặc khoá. Mở WhatsApp trên điện thoại xem thông báo. Đừng kết nối lại liên tục. |
| `whatsapp_status` báo `busy` | Một tiến trình khác đang giữ phiên (thường là bản cũ sau khi Javis khởi động lại). Javis tự thử lại mỗi 10 giây. |

## Về mã nguồn

CLI `javis-whatsapp` do Kho tự viết, mã ở
[`mcp-nguon/javis-whatsapp`](https://github.com/blogminhquy/javis-store/tree/main/mcp-nguon/javis-whatsapp). Chỉ nói
chuyện với WhatsApp. Thư viện duy nhất là `@whiskeysockets/baileys` ghim đúng một bản; `npm-shrinkwrap.json` ghim cả cây
thư viện con kèm dấu vân tay, nên máy nào cài cũng đúng bộ mã đã được đọc.
