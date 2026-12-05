# Nguồn của gói `javis.kakaotalk`

Gói này **không mang theo mã của tác giả**. Nó chỉ là một tờ khai connector trỏ Javis chạy MCP cộng đồng
[kakaotalk-mcp](https://github.com/kronenz/kakaotalk-mcp) của kronenz (giấy phép MIT):

```
uvx --with "mcp~=1.3" --from https://github.com/kronenz/kakaotalk-mcp/archive/7b41dd9da473e7a9e2f4b07ec27bdf3289fcc5fb.zip kakaotalk-mcp
```

MCP này lái app KakaoTalk PC đang chạy trên máy qua Win32 API (pywin32): tìm cửa sổ theo lớp và tiêu đề, bấm chuột,
gõ phím giả, chép và dán qua clipboard. Nên nó chỉ chạy trên Windows, và chỉ khi Javis chạy thẳng trên máy đó (bản cài
Windows của Javis tự chạy dưới tài khoản người dùng đang đăng nhập, nên thấy được màn hình).

## Vì sao tải từ GitHub, và vì sao ghim commit

Luật của kho là đi theo bản chính thức trên PyPI kèm `@latest`. kakaotalk-mcp chưa có bản nào trên PyPI: README của
tác giả ghi `uvx kakaotalk-mcp` nhưng PyPI trả 404 cho gói đó (soát 05/12/2026, cả các tên gần giống). Bản phát hành
duy nhất là tag `v0.2.0` trên GitHub, trỏ vào commit `7b41dd9da473e7a9e2f4b07ec27bdf3289fcc5fb`.

Nên connector khai `ngoai_le_ban_chinh_thuc` và tải đúng commit đó dưới dạng tệp nén của GitHub:

- Ghim commit chứ không ghim tag hay nhánh `main`: tag dời được, commit thì không. Mã chạy trên máy người dùng là
  đúng mã kho đã đọc.
- Tệp nén chứ không `git+https://`: máy Windows thường không có git, còn tệp nén thì uv tự tải và tự build (gói thuần
  Python, build bằng hatchling).

Kho không tự build và giữ tệp trong `mcp/` như KiotViet hay Haravan, vì đường GitHub ở đây chạy được thẳng bằng uvx.

Khi tác giả lên PyPI: đổi `args` về `kakaotalk-mcp@latest` (giữ `--with mcp~=1.3` nếu bên đó chưa chạy được với
mcp 2.x), bỏ `ngoai_le_ban_chinh_thuc`, ra bản gói mới.

## Vì sao có `--with mcp~=1.3`

Bản gốc khai `mcp[cli]>=1.3.0`. Cài mới hôm nay thì uv chọn mcp 2.3.0, và từ mcp 2.x module `mcp.server.fastmcp` không
còn (FastMCP đổi tên thành MCPServer). Kết quả là MCP chết ngay lúc import, trước khi kịp trả lời Javis:

```
ModuleNotFoundError: No module named 'mcp.server.fastmcp'. This is mcp 2.x, where FastMCP was renamed to MCPServer ...
```

`mcp~=1.3` nghĩa là từ 1.3 tới dưới 2.0, nên vẫn nhận các bản vá của dòng 1.x. Viết `~=` thay cho `<2` để trong lệnh
không có ký tự `<`, phòng khi lệnh đi qua `cmd.exe` trên Windows.

## Đã soát mã gì (commit 7b41dd9)

Đọc hết `server.py`, `controller.py`, `parser.py`, `config.py`:

- Không gọi mạng, không gửi dữ liệu đi đâu, không đọc biến môi trường nào ngoài `LOCALAPPDATA` và `USERPROFILE`.
- Lệnh ngoài duy nhất là PowerShell trong `kakao_send_image`, để đổi ảnh sang BMP trước khi đưa vào clipboard. Đường
  dẫn ảnh được bọc trong chuỗi nháy đơn và nháy đơn bên trong được nhân đôi, đúng cách thoát của PowerShell.
- Ghi tệp duy nhất là `kakao_download_images`: chép ảnh từ bộ nhớ đệm của KakaoTalk
  (`%LOCALAPPDATA%\Kakao\KakaoTalk\users\<mã>\chat_data\...`) ra thư mục được chỉ, mặc định
  `Documents\KakaoMCP_Images`.
- Mô tả tool là lời mô tả thường, không có câu nào chỉ đạo mô hình.

## Đã chạy thử gì (05/12/2026)

Máy thử là Linux, không có Windows hay KakaoTalk, nên phần Win32 được thay bằng module giả chỉ để MCP khởi động:

- Đúng dạng lệnh trên (uvx, `--with`, `--from` tệp nén có một thư mục gốc như tệp của GitHub): MCP khởi động với mcp
  1.30.0 và liệt kê đủ 13 tool.
- Bỏ `--with mcp~=1.3`: uv chọn mcp 2.3.0 và MCP chết với lỗi ở mục trên.
- Giải phụ thuộc cho Windows (`uv pip compile --python-platform x86_64-pc-windows-msvc`): ra mcp 1.30.0, pywin32 312.
- Test của tác giả: 32 qua, 2 đỏ chỉ vì module Win32 giả của máy thử thiếu hằng số.
- Chưa thử: lái KakaoTalk thật trên Windows. Phần đó cần một máy Windows có KakaoTalk đăng nhập.

## Phân loại quyền cho 13 tool

`mcp_catalog.classify` xếp tool không khai và không khớp tên ghi nào về `read`, nên cả 13 tool đều được kể tên.

| Mức | Gồm gì |
|---|---|
| `read` | `kakao_health_check`, `kakao_list_open_rooms`, `kakao_read_messages`, `kakao_extract_links`, `kakao_get_monitor_events`, `kakao_stop_monitor` |
| `write` | `kakao_open_room`, `kakao_download_images`, `kakao_start_monitor` |
| `danger` | `kakao_send_message`, `kakao_send_bulk`, `kakao_send_image`, `kakao_send_mention` |

- Đọc tin (`kakao_read_messages`, `kakao_extract_links`) để ở mức đọc dù nó kéo cửa sổ lên trước, bấm vào khung chat và
  ghi đè clipboard: nó không đổi gì trong KakaoTalk và không gửi gì ra ngoài. Phòng phải được mở sẵn, nên mức này không
  tự mở phòng nào. Câu `risk` nói rõ chuyện clipboard.
- `kakao_stop_monitor` ở mức đọc vì nó chỉ dừng vòng canh, và phải gọi được ở mọi mức, kể cả khi kết nối bị hạ mức sau
  lúc bật canh.
- `kakao_open_room` ở mức ghi: mở phòng là tin trong đó thành đã xem với người gửi, và khi không thấy đúng tên thì hàm
  tìm phòng trả về một cửa sổ chat khác đang mở mà vẫn báo thành công.
- `kakao_download_images` ở mức ghi: nó ghi tệp ra một thư mục trên máy, và lấy ảnh mới nhất của mọi phòng chứ không
  riêng phòng được nêu.
- `kakao_start_monitor` ở mức ghi: vòng canh chạy nền tới khi bị dừng, mỗi vài giây (ít nhất 3) lại kéo KakaoTalk lên
  trước và bấm vào khung chat, nên trong lúc canh máy gần như không dùng được.
- Bốn tool gửi ở mức `danger`: gửi ra ngoài bằng tài khoản thật và không thu hồi qua Javis được.

Kết nối có `rate_limit` 20 lần gọi mỗi phút, để AI không gửi dồn dập bằng tài khoản cá nhân.

## Giới hạn đã biết (đọc từ mã)

- **Giao diện tiếng Hàn.** Cửa sổ chính được tìm theo tiêu đề `카카오톡`, và bộ đọc tin chỉ nhận dòng có giờ kiểu
  `[Tên] [오전 10:30] ...`. Một đoạn chat chép ra mà giờ ghi kiểu khác thì đọc được 0 tin.
- **@ nhắc tên chỉ gõ được tên tiếng Hàn.** Hàm gõ tên tách chữ Hangul thành phím của bàn phím 2벌식 và bỏ qua mọi ký
  tự khác. Tên tiếng Việt hay tiếng Anh thì không gõ được chữ nào, rồi Enter chọn người đang đứng đầu danh sách gợi ý.
  Bàn phím của Windows cũng phải đang ở chế độ tiếng Hàn.
- **Gửi nhiều phòng có thể gửi nhầm.** `kakao_send_bulk` tìm từng phòng bằng ô tìm kiếm rồi Enter mở kết quả đầu; không
  thấy cửa sổ đúng tên thì nó lấy cửa sổ chat đầu tiên đang mở. Gửi một phòng (`kakao_send_message`) thì đòi tiêu đề
  cửa sổ khớp đúng, nên an toàn hơn.
- **Mượn chuột, bàn phím, clipboard.** Mọi thao tác đọc và gửi kéo KakaoTalk lên trước, di chuột, gõ phím giả và ghi
  đè clipboard. Màn hình khoá thì phím giả không tới được KakaoTalk.

## Logo

`assets/kakaotalk.png` là biểu tượng KakaoTalk (ô vuông vàng, bong bóng nâu chữ TALK), vẽ lại ở 256x256 từ hình
`kakaotalk` của [Simple Icons](https://simpleicons.org) 16.39.0 (nguồn ghi trong Simple Icons: tệp KakaoTalk_logo.svg
trên Wikimedia Commons), màu vàng `#FEE500` và nâu `#3C1E1E` của Kakao.
