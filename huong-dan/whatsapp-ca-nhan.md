# WhatsApp cá nhân: đăng nhập bằng quét mã QR

Gói **WhatsApp cá nhân** (`javis.whatsapp`) đưa số WhatsApp của chính bạn vào Javis: quét mã QR
bằng WhatsApp trên điện thoại, máy chạy Javis thành một **thiết bị liên kết** (giống mở WhatsApp Web trên máy tính).
Từ đó:

- **Chăm sóc khách:** khách nhắn vào là hiện trong **Hộp thư** của Javis, bot trả lời bằng chính số của bạn, bạn tiếp
  quản bất cứ lúc nào (trả lời từ Hộp thư hay ngay trên điện thoại thì bot nhường).
- **Trợ lý Javis:** đọc tin mới, tìm và đọc cuộc chat, gửi tin khi bạn bảo.

> **Đây là đường KHÔNG chính thức.** Gói chạy trên [Baileys](https://github.com/WhiskeySockets/Baileys), thư viện của
> cộng đồng giả làm WhatsApp Web. WhatsApp có thể khoá số bạn dùng với nó. Đọc hết mục **Cảnh báo** trước khi cài.
> Cần nhắn khách số lượng lớn thì dùng WhatsApp Business API chính thức có sẵn trong Javis
> ([hướng dẫn](https://git.javisos.com/javis-os/blob/docs/29-slack-whatsapp.md)).

Cần Javis 0.681.0 trở lên và Node.js 20+ trên máy chạy Javis.

## Cảnh báo

1. **Không chính thức.** WhatsApp và Meta không làm, không duyệt và không cho phép Baileys. Điều khoản của WhatsApp
   cấm ứng dụng không chính thức và nhắn tin tự động.
2. **Số có thể bị khoá tạm hoặc khoá hẳn,** không báo trước, kháng nghị thường không được. Dùng một **số phụ**, đừng
   dùng số chính hay số đang bán hàng.
3. **Javis không giới hạn số tin gửi đi.** Gửi càng nhiều, và càng nhắn người lạ, thì số càng dễ bị khoá. Dễ bị khoá
   nhất khi: số mới đăng ký, nhắn người chưa từng nhắn mình, gửi nhiều tin giống nhau, gửi dồn dập, bị nhiều người chặn
   hoặc báo cáo. **Bắt đầu chậm:** vài tin mỗi ngày với số mới, rồi tăng dần.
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
11. **Bắt đầu ở mức Chỉ đọc** cho trợ lý Javis; muốn trợ lý gửi tin thì nâng kết nối lên Toàn quyền ở trang Kết nối.
    Bot ở Hộp thư thì trả lời khách theo cài đặt của bot ở trang Chatbot. Mọi tin Javis gửi đều mang tên bạn.
12. **Bot tự trả lời khách bằng số cá nhân** chính là kiểu tự động mà WhatsApp cấm, nên rủi ro khoá số cao hơn khi chỉ
    đọc tin. Bot chỉ trả lời người tự nhắn tới, không nhắn trước, và không giới hạn số câu trả lời; bạn trả lời tay trên
    điện thoại thì bot nhường. Nhóm thì tắt sẵn: muốn bot nói trong nhóm thì bật ở cài đặt tài khoản và cho phép từng
    nhóm; bot đặt trả lời "Mọi cuộc chat trên kênh" thì nói ở mọi nhóm có số này, không cần cho phép. Rủi ro khoá số
    trong nhóm còn cao hơn. Duyệt kỹ chỉ dẫn của bot trước khi bật.

Màn quét QR trong Javis hiện đúng danh sách này (nút (i) cạnh câu cảnh báo), và phải tích "đã đọc" mới hiện mã.

## Gửi bao nhiêu là do bạn

Từ bản 1.1.1 Javis **không giới hạn** số tin gửi đi, mỗi phút hay mỗi ngày. Gửi bao nhiêu là quyết định của bạn, và
rủi ro cũng là của bạn: gửi càng nhiều, càng nhắn người lạ, thì số càng dễ bị khoá.

- **Bắt đầu chậm.** Số mới thì vài tin mỗi ngày, chủ yếu trả lời người tự nhắn tới, rồi tăng dần qua vài tuần.
- Ưu tiên trả lời người vừa nhắn mình. Nhắn người lạ là lý do bị khoá hay gặp nhất.
- Đừng gửi cùng một nội dung cho nhiều người.

Muốn tự đặt trần cho máy của mình thì đặt biến môi trường trên máy chạy Javis (để trống hoặc 0 là không giới hạn):
`JAVIS_WHATSAPP_MAX_PER_MINUTE`, `JAVIS_WHATSAPP_MAX_REPLIES_PER_MINUTE` (trả lời người vừa nhắn trong 24 giờ),
`JAVIS_WHATSAPP_MAX_PER_DAY`, `JAVIS_WHATSAPP_MAX_NEW_CHATS_PER_DAY`. `whatsapp_status` cho biết trần đang áp dụng.

## Những gì Javis vẫn làm để giảm rủi ro

- Mỗi tin cách tin trước ít nhất 3 giây, và trước khi gửi hiện "đang soạn tin..." vài giây như người thật.
- Nhắn **người chưa từng nhắn số này** thì phải được bạn bảo rõ.
- Mỗi lần chỉ gửi cho **một** cuộc chat.
- Gửi ảnh hay file chỉ đi từ thư mục outbox của tài khoản (Javis chép file vào đó trước), nên không file nào khác trên
  máy bị gửi ra ngoài được.
- Không bật trạng thái "đang online", nên điện thoại vẫn nhận thông báo như thường.
- Bị WhatsApp đăng xuất hay từ chối (403) thì dừng hẳn, không tự kết nối lại liên tục.

Những điều này giảm rủi ro chứ **không bảo đảm** số không bị khoá: luật chống spam của WhatsApp không công bố và thay
đổi theo thời gian.

## Cài và quét

1. Javis: **Kho cài đặt**, tìm **WhatsApp cá nhân**, đọc màn đồng ý rồi cài.
2. **Kết nối**, chọn thẻ **WhatsApp cá nhân**, bấm **Kết nối**.
3. Đọc cảnh báo trong nút (i), tích ô đã đọc, bấm hiện mã QR. Lần đầu Javis tải thư viện, mất khoảng một phút.
4. Điện thoại: mở WhatsApp, vào **Thiết bị được liên kết**, chọn **Liên kết thiết bị**, quét mã.
5. Chờ Javis báo đã đăng nhập (vài giây đồng bộ lịch sử). Xong.

Muốn trợ lý Javis gửi tin khi bạn bảo: trang Kết nối, bấm vào tài khoản WhatsApp, đổi mức quyền sang **Toàn quyền**.

## Chăm sóc khách qua Hộp thư

1. Quét QR như trên.
2. Javis: trang **Chatbot**, tab **Tài khoản bot**, thêm tài khoản, chọn kênh **WhatsApp cá nhân**, chọn số vừa quét.
3. Tạo bot (hoặc mở bot có sẵn), gắn tài khoản đó vào, viết chỉ dẫn cho bot, bật bot.

Từ lúc đó:

- Tin khách nhắn **riêng** vào số này hiện trong Hộp thư, bot trả lời. Lần đầu bật, bot không trả lời tin cũ.
- Ảnh, file, tin thoại khách gửi (tới 16 MB) được tải về cho bot xem; tin thoại được chép thành chữ nếu đã có key
  Groq ở trang Models.
- Bạn trả lời từ Hộp thư hay từ điện thoại đều được; bạn vừa trả lời tay thì bot nhường cuộc chat đó.
- Bot gửi được ảnh và file (ví dụ ảnh sản phẩm) theo chỉ dẫn của bạn.
- Khách trả lời vào một tin có ảnh hay file đã gửi trước đó thì bot thấy lại ảnh hay file đó.
- Tin trong nhóm thì bot để yên, trừ khi bạn bật nhóm (xem dưới).

Bot và trợ lý dùng chung một kết nối tới WhatsApp, nên số này vẫn chỉ là một thiết bị liên kết.

## Javis làm được gì

| Việc | Tool |
|---|---|
| Xem đã kết nối chưa, số nào, đã gửi bao nhiêu hôm nay, trần gửi nếu bạn đã đặt | `whatsapp_status` |
| Danh sách cuộc chat gần đây, số tin chưa đọc | `whatsapp_list_chats` |
| Tìm cuộc chat theo tên hay số | `whatsapp_search_chats` |
| Đọc một cuộc chat | `whatsapp_get_messages` |
| Đọc ảnh, file, tin thoại hoặc cả album trong một tin | `whatsapp_read_media` |
| Tin mới trên mọi cuộc chat trong N phút | `whatsapp_get_new_messages` |
| Số này có WhatsApp không | `whatsapp_check_number` |
| Đánh dấu đã đọc | `whatsapp_mark_read` |
| Gửi một tin chữ | `whatsapp_send_message` |
| Gửi một ảnh hay file (từ thư mục outbox) | `whatsapp_send_file` |
| Tin mới theo số thứ tự (kênh Hộp thư dùng) | `whatsapp_get_updates` |

Thử nhắn Javis: "Đọc tin WhatsApp mới trong một giờ qua", "Tìm cuộc chat WhatsApp với Lan", "Đọc file báo giá khách vừa gửi trong nhóm WhatsApp".

**Ảnh và file trong nhóm (từ bản 1.2.0):** Javis tải về mục `attachments/whatsapp/` của brain rồi mở, tới 50 MB mỗi file.
Việc này ghi file vào brain nên trợ lý cần mức Ghi trở lên. Tin đến trước khi bạn cập nhật bản này thì Javis chưa giữ
được file, nhờ người gửi gửi lại. File đã quá lâu, WhatsApp xoá khỏi máy chủ thì Javis hỏi điện thoại của bạn, nên điện
thoại cần đang có mạng.

## Nhóm (từ bản 1.1.0)

Nhóm tắt sẵn. Bot nói trong nhóm là nói bằng chính số của bạn trước mặt nhiều người, rủi ro khoá số cao hơn chat riêng.

1. Trang **Chatbot**, tab **Tài khoản bot**, mở tài khoản WhatsApp cá nhân, đặt **Trả lời trong nhóm** là 1, lưu.
2. Có tin trong một nhóm thì nhóm đó hiện ở thẻ bot, chờ bạn bấm **Cho phép**. Nhóm chưa cho phép thì bot im.
   Ngoại lệ: bot đặt trả lời **Mọi cuộc chat trên kênh** thì mọi nhóm có số này đều coi như đã cho phép.
3. Mặc định bot chỉ trả lời khi được gọi: tin có "@số của bạn", hoặc tin trả lời vào tin Javis đã gửi.

Trong nhóm bot không bao giờ nói câu soạn sẵn, tránh nhóm 10 phút sau khi bạn nhắn ở đó (trên điện thoại, từ Hộp thư
hay nhờ trợ lý), và trích tin nó đang trả lời để cả nhóm biết nó nói với ai. Tin gọi bot trong 10 phút bot tránh nhóm thì không vào Hộp thư. Chưa làm được: ảnh và file gửi trong nhóm (bot chỉ thấy "[image]"), và tag bằng mã ẩn
của WhatsApp (bot chỉ nhận ra tag ghi đúng số điện thoại, hoặc gọi đúng tên bot).

Chống vòng lặp: bot đã trả lời 20 lần trong 10 phút ở một nhóm thì tạm dừng ở nhóm đó tới khi bớt, vì hai số Javis
chung một nhóm sẽ trả lời nhau mãi. Đây không phải giới hạn gửi tin: chat riêng và các nhóm khác không bị ảnh hưởng.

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
[`mcp-nguon/javis-whatsapp`](https://git.javisos.com/javis-store/tree/mcp-nguon/javis-whatsapp). Chỉ nói
chuyện với WhatsApp. Thư viện duy nhất là `@whiskeysockets/baileys` ghim đúng một bản; `npm-shrinkwrap.json` ghim cả cây
thư viện con kèm dấu vân tay, nên máy nào cài cũng đúng bộ mã đã được đọc.
