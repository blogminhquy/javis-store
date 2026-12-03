# Kết nối Google Flow với Javis

[Google Flow](https://flow.google.com/) là công cụ làm video AI của Google (Veo, Omni), dùng credit của gói
Google AI. Kết nối xong, bạn nhờ Javis bằng lời thường: xem còn bao nhiêu credit, tạo dự án mới, đổi tên, dọn
dự án cũ, xem video nào dựng xong rồi tải về, đưa clip hỏng vào Thùng rác.

Kết nối chạy được cả khi Javis nằm trên máy chủ (VPS): nó không cần mở trình duyệt.

## Điều cần biết trước

- **Không chính thức.** Google chưa có API cho Flow. Kết nối này gửi đúng các lệnh nội bộ mà trang Flow gửi,
  bằng phiên đăng nhập bạn dán vào. Google đổi giao thức lúc nào cũng có thể làm kết nối gãy.
- **Cookie là chìa khoá cả tài khoản Google**, không riêng gì Flow (Gmail, Drive... cũng mở bằng nó). Nên dùng
  một **tài khoản Google phụ** chỉ để làm video.
- **Javis không tự bấm tạo video qua kết nối này.** Lệnh tạo video, tải tệp lên và xuất 1080p của Flow kèm
  một mã chống robot (reCAPTCHA) mà chỉ trang Flow thật mới cấp. Kết nối này không chạy và không giả mã đó.
  Xem mục "Làm một video" bên dưới.

## Bước 1. Lấy cookie

Làm trên máy cá nhân, mất khoảng 1 phút.

1. Cài tiện ích [Cookie-Editor](https://github.com/Moustachauve/cookie-editor) cho Chrome hoặc Edge.
2. Mở [flow.google.com](https://flow.google.com/) và đăng nhập đúng tài khoản có gói Google AI.
3. Bấm biểu tượng Cookie-Editor, chọn **Export**, rồi **JSON**. Cookie được chép vào bộ nhớ tạm.

Đừng gửi chuỗi này cho ai và đừng dán vào khung chat.

## Bước 2. Kết nối trong Javis

1. Mở Javis, vào **Kết nối**, tab **Kho cài đặt**, cài gói **Google Flow**.
2. Ở trang **Kết nối**, chọn **Google Flow**, dán chuỗi vừa chép vào ô cookie.
3. Bấm **Kết nối**. Javis thử đọc số credit: đọc được là xong.

Ô User-Agent để trống cũng được. Điền vào nếu Google hay bắt xác minh: đó là dòng trình duyệt tự giới thiệu,
xem ở `chrome://version`, dòng "User Agent".

## Bước 3. Chọn mức quyền

| Mức | Javis làm được |
|---|---|
| **Chỉ đọc** (mặc định) | Xem credit, model, dự án, video và ảnh trong dự án, chờ video dựng xong. |
| **Ghi nháp** | Thêm tạo dự án, đổi tên dự án, tải video và ảnh về máy chạy Javis, lấy lại từ Thùng rác. |
| **Toàn quyền** | Thêm đưa video, ảnh vào Thùng rác của Flow (lấy lại được) và **xoá hẳn dự án** (không lấy lại được). |

Xoá dự án là xoá mọi video trong đó. Javis phải nêu đúng tên dự án thì lệnh xoá mới chạy, để không xoá nhầm.

## Làm một video

Kết nối lo phần quản lý. Phần bấm tạo vẫn đi qua trang Flow, theo một trong hai cách:

**Cách 1: bạn bấm, Javis lo phần còn lại (an toàn nhất).**

1. Nhờ Javis viết kịch bản và prompt cho từng cảnh, và tạo sẵn dự án: "Tạo dự án Flow tên Quảng cáo nước mắm".
2. Mở dự án trên trang Flow, dán prompt, bấm tạo.
3. Nói với Javis: "Chờ video trong dự án đó xong thì tải về thư mục videos". Javis theo dõi, tải về, rồi ghép
   giọng đọc, phụ đề, nhạc nền như mọi video khác.

**Cách 2: Javis tự bấm trong trình duyệt của nó.**

Cần thêm kết nối **Playwright** và một phiên Google ở trang **Cookies** có bật "Cho bấm và điền form" (xem
hướng dẫn trang Cookies của Javis). Khi đó Javis mở trang dự án, gõ prompt và bấm tạo như một người dùng, rồi
dùng kết nối Google Flow để chờ và tải về. Lưu ý: mỗi lần bấm tạo là **tiêu credit**, và Google dễ bắt xác
minh hơn khi trang được lái tự động từ máy chủ. Hãy dặn Javis hỏi lại bạn trước khi bấm tạo.

## Thử ngay

- "Flow của anh còn bao nhiêu credit?"
- "Liệt kê các dự án Flow."
- "Trong dự án Quảng cáo nước mắm có những video nào, cái nào dựng xong rồi?"
- "Tải video mới nhất của dự án đó về thư mục videos trong brain."
- "Đưa hai clip bị lỗi vào Thùng rác."

## Khi gặp trục trặc

| Hiện tượng | Cách xử lý |
|---|---|
| Javis báo phiên đăng nhập hết hạn | Mở flow.google.com trên trình duyệt, đăng nhập lại, xuất cookie và dán chuỗi mới vào kết nối. |
| Google bắt xác minh "có phải bạn không" | Xác minh trên trình duyệt của bạn, rồi xuất cookie lại. Hay gặp khi Javis chạy trên máy chủ ở nước khác. |
| Javis báo Flow đang hạn chế tốc độ | Chờ đúng số giây Javis nói. Kết nối tự dừng gọi trong lúc đó. |
| Javis báo "wire format may have changed" | Flow vừa đổi giao thức. Báo ở kho Javis Store, kèm tên tool bị lỗi. |
| Tải ảnh về thấy nhỏ hơn bản gốc | Flow chỉ đưa bản xem trước cho mục đó. Tải bản gốc bằng nút tải trên trang Flow. |
| Danh sách dự án thiếu dự án cũ | Flow trả 21 dự án đổi gần nhất. Mở dự án cũ một lần trên trang Flow, hoặc đưa Javis địa chỉ dự án. |

## Chi tiết kỹ thuật

- Mã nguồn: `mcp-nguon/javis-google-flow/` trong kho, không có thư viện phụ thuộc, đọc hết trong một lần.
- Cookie chỉ được gửi tới `flow.google.com`. Tệp video, ảnh được tải từ link đã ký của Google mà không kèm cookie.
- Cookie, mã trang và link đã ký không bao giờ được ghi ra log hay trả về cho AI.
- Mỗi lúc một lệnh, cách nhau ít nhất 0,4 giây. Bị hạn chế thì dừng theo thời gian Flow yêu cầu.
- Hình dạng các lệnh dựa theo số liệu đo công bố của dự án mã nguồn mở
  [gflow-cli](https://github.com/ffroliva/gflow-cli) (MIT). Lựa chọn không đụng tới reCAPTCHA giống
  [flow-mcp](https://github.com/GTAI-1/flow-mcp).
