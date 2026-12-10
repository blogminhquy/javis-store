# WeChat cá nhân: đăng nhập bằng quét mã QR

Gói **WeChat cá nhân** (`javis.wechat`) đưa nick WeChat của chính bạn vào Javis: quét mã QR bằng
WeChat trên điện thoại, máy chạy Javis đăng nhập như một bản **WeChat trên máy tính**. Từ đó:

- **Chăm sóc khách:** khách nhắn vào là hiện trong **Hộp thư** của Javis, bot trả lời bằng chính nick của bạn, bạn tiếp
  quản bất cứ lúc nào (trả lời từ Hộp thư hay ngay trên điện thoại thì bot nhường).
- **Trợ lý Javis:** đọc tin mới, tìm và đọc cuộc chat, gửi tin khi bạn bảo.

> **Đây là đường KHÔNG chính thức.** Gói nói giao thức WeChat Web (bản web của WeChat), thứ WeChat không mở cho ứng
> dụng ngoài. WeChat có thể từ chối đăng nhập hoặc khoá nick bạn dùng với nó. Đọc hết mục **Cảnh báo** trước khi cài.
> Cần đường chính thức thì dùng WeChat Official Account có sẵn trong Javis
> ([hướng dẫn](https://git.javisos.com/javis-os/blob/docs/36-wechat.md)).

Cần Javis 0.681.0 trở lên và Node.js 20+ trên máy chạy Javis. Máy đó phải ra được internet tới `wx.qq.com` hoặc
`web.wechat.com`.

## Thử trước bằng nick phụ

Gói này được kiểm bằng một máy chủ WeChat giả (đủ các bước đăng nhập, đọc, gửi, đăng nhập lại), **chưa được chạy với
một nick WeChat thật** lúc phát hành bản 1.0.0. Lần đầu dùng, hãy thử bằng một nick phụ và xem ba việc: quét QR có
vào được không, tin khách nhắn có hiện trong Hộp thư không, Javis trả lời có tới không. Chỗ nào không chạy thì báo
lại ở Kho Javis kèm câu lỗi Javis hiện.

## Cảnh báo

1. **Không chính thức.** Tencent không làm, không duyệt và không cho phép cách đăng nhập này. Điều khoản của WeChat cấm
   ứng dụng không chính thức và nhắn tin tự động.
2. **Nick có thể bị hạn chế, bị chặn đăng nhập web vĩnh viễn hoặc khoá hẳn,** không báo trước, kháng nghị thường không
   được. Nick WeChat còn gắn với ví, định danh và danh bạ, nên mất nick là mất nhiều thứ. Dùng một **nick phụ**.
3. **WeChat từ chối đăng nhập web với nhiều nick:** nick mới lập, nick chưa xác minh danh tính, nick từng bị đánh dấu.
   Quét xong mà điện thoại báo **"Dịch vụ này chưa sử dụng được"** và không hiện nút Đăng nhập (Javis báo lại sau
   khoảng 2 phút), hoặc bấm Đăng nhập xong Javis báo lỗi kèm lời của WeChat, thì đều là WeChat chặn nick đó đăng nhập
   web. Gói này không đổi được: thử nick khác lâu năm, đã xác minh danh tính, hoặc dùng WeChat Official Account.
   WeChat cũng có thể đóng hoặc đổi bản web bất cứ lúc nào, lúc đó kết nối hỏng tới khi có bản vá.
4. **Dễ bị khoá nhất khi:** nick mới, nhắn người chưa từng nhắn mình, gửi nhiều tin giống nhau, gửi dồn dập, bị nhiều
   người báo cáo.
5. **Không dùng để quảng cáo hay nhắn hàng loạt.**
6. **Phiên đăng nhập đọc được mọi tin và gửi tin thay bạn.** Nó nằm trong thư mục phiên trên máy chạy Javis. Ai lấy
   được máy đó hay bản sao lưu của nó là dùng được WeChat của bạn. Tin nhắn cũng lưu trên máy đó (300 tin gần nhất mỗi
   cuộc chat).
7. **Tin của người khác** (khách, bạn bè, nhóm) đi vào máy chạy Javis, và vào mô hình AI bạn chọn mỗi khi Javis đọc.
8. **WeChat tự ngắt phiên web** lúc nào tuỳ nó (thường sau vài ngày, có khi vài giờ), và ngắt ngay khi bạn đăng nhập
   WeChat trên một máy tính hay trang web khác. Tin đến trong lúc mất phiên bị lỡ. Xem mục **Đăng nhập lại**.
9. **Mã QR phải quét bằng camera trong WeChat** rồi bấm Đăng nhập trên điện thoại; WeChat không nhận mã từ ảnh đã lưu
   trong máy. Nên cần hai màn hình: một màn hiện mã, điện thoại để quét.
10. **Không có lịch sử cũ, và không có WeChat ID thật.** Javis chỉ đọc được tin từ lúc đăng nhập. Xem mục
    **Javis nhận ra khách bằng gì**.
11. **Bắt đầu ở mức Chỉ đọc** cho trợ lý Javis; muốn trợ lý gửi tin thì nâng kết nối lên Toàn quyền ở trang Kết nối.
    Bot ở Hộp thư thì trả lời khách theo cài đặt của bot ở trang Chatbot. Mọi tin Javis gửi đều mang tên bạn.
12. **Bot tự trả lời khách bằng nick cá nhân** chính là kiểu tự động mà WeChat cấm, nên rủi ro khoá nick cao hơn khi
    chỉ đọc tin. Bot chỉ trả lời người tự nhắn tới (không nhắn trước, không vào nhóm), tối đa 15 tin trả lời mỗi phút;
    bạn trả lời tay trên điện thoại thì bot nhường. Duyệt kỹ chỉ dẫn của bot trước khi bật.

Màn quét QR trong Javis hiện đúng danh sách này (nút (i) cạnh câu cảnh báo), và phải tích "đã đọc" mới hiện mã.

## Javis tự hãm để giảm rủi ro

- Tối đa **6 tin mỗi phút** khi tự nhắn, **15 tin mỗi phút** khi trả lời người vừa nhắn trong 24 giờ (chăm sóc khách),
  **200 tin mỗi ngày**, cách nhau ít nhất 3 giây.
- Nhắn **người chưa nhắn tới từ lúc đăng nhập** thì phải được bạn bảo rõ, và tối đa **5 người mới mỗi ngày**.
- Mỗi lần chỉ gửi cho **một** cuộc chat, mỗi tin tối đa 2.000 ký tự.
- Gửi ảnh hay file chỉ đi từ thư mục outbox của tài khoản (Javis chép file vào đó trước), nên không file nào khác trên
  máy bị gửi ra ngoài được.
- Không tự chấp nhận lời mời kết bạn, không tự vào nhóm, không đụng tới ví, lì xì hay chuyển khoản (chỉ hiện nhãn).
- Bị WeChat ngắt phiên thì dừng hẳn, không tự đăng nhập lại liên tục.
- Chỉ nói chuyện với máy chủ web của chính WeChat (`wx.qq.com`, `web.wechat.com` và các máy `login.`, `file.`,
  `webpush.` của chúng). Mọi địa chỉ khác bị chặn ngay trong mã.

Các phanh này giảm rủi ro chứ **không bảo đảm** nick không bị khoá: luật chống spam của WeChat không công bố và thay
đổi theo thời gian.

## Cài và quét

1. Javis: **Kho cài đặt**, tìm **WeChat cá nhân**, đọc màn đồng ý rồi cài.
2. **Kết nối**, chọn thẻ **WeChat cá nhân**, bấm **Kết nối**.
3. Đọc cảnh báo trong nút (i), tích ô đã đọc, bấm hiện mã QR.
4. Điện thoại: mở WeChat, bấm dấu cộng ở góc trên, chọn **Quét** (Scan), quét mã, rồi bấm **Đăng nhập** (Log in).
5. Chờ Javis báo đã đăng nhập.
6. **Dùng ngay:** hỏi Javis "WeChat có tin gì mới không", hoặc làm luôn mục Chăm sóc khách bên dưới. Phiên web để lâu
   không ai hỏi tới sẽ bị WeChat ngắt.

Muốn trợ lý Javis gửi tin khi bạn bảo: trang Kết nối, bấm vào tài khoản WeChat, đổi mức quyền sang **Toàn quyền**.

## Chăm sóc khách qua Hộp thư

1. Quét QR như trên.
2. Javis: trang **Chatbot**, tab **Tài khoản bot**, thêm tài khoản, chọn kênh **WeChat cá nhân**, chọn nick vừa quét.
3. Tạo bot (hoặc mở bot có sẵn), gắn tài khoản đó vào, viết chỉ dẫn cho bot, bật bot.

Từ lúc đó:

- Tin khách nhắn **riêng** vào nick này hiện trong Hộp thư, bot trả lời. Lần đầu bật, bot không trả lời tin cũ.
- Ảnh, file, video, tin thoại khách gửi (tới 16 MB) được tải về cho bot xem; tin thoại được chép thành chữ nếu đã có
  key Groq ở trang Models.
- Bạn trả lời từ Hộp thư hay từ điện thoại đều được; bạn vừa trả lời tay thì bot nhường cuộc chat đó.
- Bot gửi được ảnh và file (ví dụ ảnh sản phẩm) theo chỉ dẫn của bạn. WeChat không có chú thích trên file, nên lời
  kèm theo đi thành một tin riêng ngay sau.
- WeChat chỉ hiện chữ thường: chữ đậm, tiêu đề, gạch đầu dòng trong câu trả lời của bot được đổi thành chữ thường.
- Bot để yên: tin trong nhóm, tài khoản công chúng (Official Account), File Transfer, lời mời kết bạn, dòng thông báo
  của WeChat và cuộc gọi.

Bot và trợ lý dùng chung một phiên WeChat Web, và chính việc bot hỏi tin mới vài giây một lần giữ cho phiên đó sống.

## Javis nhận ra khách bằng gì

WeChat Web phát cho mỗi người một mã mới ở **mỗi lần đăng nhập** và không bao giờ cho biết WeChat ID thật. Nên Javis
tự đặt mã cuộc chat từ thứ không đổi:

- **Tên gợi nhớ** (Remark) bạn đặt cho người đó trong WeChat, nếu có.
- Không có thì **biệt danh** cộng giới tính và vùng trên hồ sơ của họ.

Hệ quả cần biết:

- Hai người **trùng hệt** nhau (cùng biệt danh, cùng hồ sơ, không tên gợi nhớ): Javis không dám đoán ai là ai, nên
  cuộc chat của họ chỉ giữ được tới lần đăng nhập sau. Đặt tên gợi nhớ khác nhau cho họ là hết.
- Người **đổi biệt danh** (và bạn chưa đặt tên gợi nhớ) sẽ thành một cuộc chat mới trong Hộp thư.
- Bạn **đổi tên gợi nhớ** của một người cũng làm cuộc chat của họ thành cuộc mới.

Với khách quan trọng, đặt tên gợi nhớ một lần rồi để yên.

## Đăng nhập lại

Khi WeChat ngắt phiên, thẻ bot ở trang Chatbot báo lỗi và Javis không đọc, không gửi được nữa. Cách vào lại mà **giữ
nguyên** kết nối, Hộp thư và bot:

1. Nhắn Javis: "đăng nhập lại WeChat".
2. Javis đưa một địa chỉ ảnh mã QR của WeChat. Mở nó trên máy tính (hoặc một màn hình khác điện thoại).
3. Quét bằng **đúng nick cũ** rồi bấm Đăng nhập. Quét bằng nick khác thì Javis từ chối.

Cách khác: xoá kết nối ở trang Kết nối rồi quét lại từ đầu, và chọn lại nick ở trang Chatbot.

## Javis làm được gì

| Việc | Tool |
|---|---|
| Xem đã kết nối chưa, nick nào, đã gửi bao nhiêu hôm nay | `wechat_status` |
| Danh sách cuộc chat từ lúc đăng nhập, số tin chưa đọc | `wechat_list_chats` |
| Tìm người, nhóm hay cuộc chat theo tên | `wechat_search_chats` |
| Đọc một cuộc chat | `wechat_get_messages` |
| Tin mới trên mọi cuộc chat trong N phút | `wechat_get_new_messages` |
| Lấy mã QR để đăng nhập lại đúng nick đó | `wechat_relogin` |
| Đánh dấu đã đọc | `wechat_mark_read` |
| Gửi một tin chữ | `wechat_send_message` |
| Gửi một ảnh hay file (từ thư mục outbox) | `wechat_send_file` |
| Tin mới theo số thứ tự (kênh Hộp thư dùng) | `wechat_get_updates` |

Thử nhắn Javis: "Đọc tin WeChat mới trong một giờ qua", "Tìm cuộc chat WeChat với Lan".

**Chưa có ở bản 1.0.0:** bot trả lời trong nhóm, chấp nhận lời mời kết bạn, lịch sử trước lúc đăng nhập.

## Thôi dùng

1. Trên điện thoại: mở WeChat, đầu danh sách chat có dòng báo đang đăng nhập trên máy tính, bấm vào đó rồi bấm
   **Đăng xuất**.
2. Trong Javis: trang Kết nối, xoá kết nối WeChat. Javis xoá thư mục phiên và các tin đã lưu trên máy.

Làm cả hai bước.

## Khắc phục sự cố

| Hiện tượng | Cách xử lý |
|---|---|
| Báo cần Node.js | Cài Node.js 20 trở lên trên máy chạy Javis (nodejs.org), rồi thử lại. |
| Không hiện mã, báo không tới được WeChat | Máy chạy Javis cần ra được internet tới `login.wx.qq.com`. Một số VPS bị WeChat chặn theo vùng, thử máy khác. |
| Quét xong, điện thoại báo "Dịch vụ này chưa sử dụng được", không có nút Đăng nhập | WeChat chặn nick này đăng nhập web (xem Cảnh báo 3). Javis báo lại lý do sau khoảng 2 phút. Gói không vượt được việc đó: thử nick khác đã dùng lâu và đã xác minh danh tính, hoặc dùng WeChat Official Account. |
| Quét xong báo WeChat từ chối đăng nhập web | Nick này không được WeChat cho vào bản web (xem Cảnh báo 3). Gói không vượt được việc đó. Thử nick khác đã dùng lâu và đã xác minh danh tính. |
| Mã hết hạn | Javis tự đổi mã mới sau khoảng 4 phút. Hết giờ thì bấm lại để lấy mã mới. |
| `wechat_status` báo `logged_out` | WeChat đã ngắt phiên. Làm theo mục Đăng nhập lại. |
| `wechat_status` báo `busy` | Một tiến trình khác đang giữ phiên (thường là bản cũ sau khi Javis khởi động lại). Javis tự thử lại. |
| Gửi báo cuộc chat không thuộc lần đăng nhập này | Người đó trùng hệt tên với người khác, hoặc đã đổi tên. Tìm lại họ bằng `wechat_search_chats` để lấy mã cuộc chat mới. |

## Về mã nguồn

CLI `javis-wechat` do Kho tự viết, mã ở
[`mcp-nguon/javis-wechat`](https://git.javisos.com/javis-store/tree/mcp-nguon/javis-wechat). **Không có thư viện phụ
thuộc nào:** tệp trong `mcp/` là toàn bộ mã sẽ chạy, chỉ dùng Node.js. Cách nói chuyện với WeChat Web được viết lại
sau khi đọc [wechat4u](https://github.com/nodeWechat/wechat4u) (giấy phép MIT).
