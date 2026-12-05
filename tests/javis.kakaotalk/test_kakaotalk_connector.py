"""Khuôn connector KakaoTalk PC (`packs/javis.kakaotalk/connectors/kakaotalk.json`).

    JAVIS_OS_DIR=../javis-os python tests/javis.kakaotalk/test_kakaotalk_connector.py   (KHÔNG mạng)

Vì sao gói chỉ có một tệp JSON mà vẫn có test: MCP này chỉ chạy trên Windows (pywin32), nên job `soi-ban-moi`
trên máy CI Linux không mở được nó để soi bộ tool thật. Test này giữ thay phần đó, cho đúng bản đã ghim:

  1. Đủ 13 tool của commit ghim đều được khai, và Javis xếp chúng đúng mức (tool không khai rơi về đọc).
  2. Lệnh chạy ghim đúng một commit (không phải nhánh hay tag dời được) và giữ thư viện mcp ở 1.x: mcp 2.x bỏ
     `mcp.server.fastmcp` nên MCP chết ngay lúc import.
  3. Không cô lập HOME: MCP tìm bộ nhớ đệm KakaoTalk qua LOCALAPPDATA và lưu ảnh vào USERPROFILE.

Đổi commit ghim thì soát lại bộ tool của commit mới rồi sửa TOOL_THEO_MUC dưới đây cùng lúc.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

STORE = Path(__file__).resolve().parents[2]
ROOT = Path(os.environ.get("JAVIS_OS_DIR") or (STORE.parent / "javis-os")).resolve()
if not (ROOT / "server" / "mcp_catalog.py").is_file():
    raise SystemExit(f"Javis OS checkout not found at {ROOT} (set JAVIS_OS_DIR)")
os.environ["JAVIS_OS_DIR"] = str(ROOT)
os.environ.setdefault("JAVIS_STATE_DIR", tempfile.mkdtemp(prefix="javis-test-kakaotalk-"))
sys.path.insert(0, str(ROOT / "server"))
sys.path.insert(0, str(STORE / "tools"))

import mcp_catalog  # noqa: E402
from ban_chinh_thuc import goi_tu_lenh, loi_ban  # noqa: E402

COMMIT = "7b41dd9da473e7a9e2f4b07ec27bdf3289fcc5fb"   # tag v0.2.0 của kronenz/kakaotalk-mcp

# Bộ tool của commit ghim (server.py), và mức Javis phải xếp cho từng cái.
TOOL_THEO_MUC = {
    "read": ["kakao_health_check", "kakao_list_open_rooms", "kakao_read_messages", "kakao_extract_links",
             "kakao_get_monitor_events", "kakao_stop_monitor"],
    "write": ["kakao_open_room", "kakao_download_images", "kakao_start_monitor"],
    "danger": ["kakao_send_message", "kakao_send_bulk", "kakao_send_image", "kakao_send_mention"],
}

fails = []


def check(name, cond, them=""):
    print(("ok   " if cond else "FAIL ") + name + (("  [" + str(them) + "]") if them and not cond else ""))
    if not cond:
        fails.append(name)


con = json.loads((STORE / "packs" / "javis.kakaotalk" / "connectors" / "kakaotalk.json").read_text(encoding="utf-8"))

# 1. Đủ 13 tool, đúng mức.
tat_ca = sorted(t for ds in TOOL_THEO_MUC.values() for t in ds)
check("bộ tool của commit ghim có 13 tool, không trùng", len(tat_ca) == 13 == len(set(tat_ca)), tat_ca)
khai = sorted(t for ds in (con.get("tool_meta") or {}).values() for t in ds)
check("tool_meta khai đúng 13 tool đó, không thừa không thiếu", khai == tat_ca,
      {"thiếu": sorted(set(tat_ca) - set(khai)), "thừa": sorted(set(khai) - set(tat_ca))})
for muc, ds in TOOL_THEO_MUC.items():
    for t in ds:
        check(f"{t}: Javis xếp {muc} cả lúc liệt kê lẫn lúc gọi",
              mcp_catalog.classify(con, t, None) == muc and mcp_catalog.classify(con, t, {}) == muc,
              (mcp_catalog.classify(con, t, None), mcp_catalog.classify(con, t, {})))
check("mọi tool tên có 'send' đều ở mức danger",
      all(t in TOOL_THEO_MUC["danger"] for t in tat_ca if "send" in t))
check("mặc định chỉ đọc", con.get("default_perm") == "readonly", con.get("default_perm"))
check("có câu risk vì có tool danger", bool(str(con.get("risk") or "").strip()))
check("có giới hạn số lần gọi mỗi phút", int((con.get("rate_limit") or {}).get("calls_per_min") or 0) > 0)

# 2. Lệnh chạy.
args = [str(a) for a in con.get("args") or []]
goi = goi_tu_lenh(con.get("command"), args)
check("chạy bằng uvx", con.get("command") == "uvx", con.get("command"))
check("tải đúng commit ghim, dạng tệp nén của GitHub (máy không cần git)",
      goi == f"https://github.com/kronenz/kakaotalk-mcp/archive/{COMMIT}.zip", goi)
check("chạy lệnh kakaotalk-mcp của gói", args[-1:] == ["kakaotalk-mcp"], args)
i = args.index("--with") if "--with" in args else -1
check("ghim thư viện mcp ở 1.x (mcp 2.x bỏ mcp.server.fastmcp)", i >= 0 and args[i + 1] == "mcp~=1.3", args)
check("lệnh không có ký tự < hay > (cmd.exe hiểu là chuyển hướng)", not any(c in a for a in args for c in "<>|&"), args)
check("khai ngoai_le_ban_chinh_thuc vì chưa có bản PyPI", bool(str(con.get("ngoai_le_ban_chinh_thuc") or "").strip()))
check("qua luật bản chính thức của kho", loi_ban(con) == [], loi_ban(con))

# 3. Không cô lập HOME.
check("không isolate_home (MCP đọc LOCALAPPDATA và USERPROFILE thật)", not con.get("isolate_home"))
check("không cần đăng nhập riêng", (con.get("auth") or {}).get("type") == "none")
check("bấm Test gọi tool chỉ đọc", (con.get("validate") or {}).get("tool") in TOOL_THEO_MUC["read"])

# Bản tiếng Anh đủ các phần hiện trên giao diện.
en = ((con.get("i18n") or {}).get("en") or {})
for k in ("name", "description", "guide", "risk"):
    check(f"i18n.en có {k}", bool(str(en.get(k) or "").strip()))

print()
if fails:
    print(f"{len(fails)} FAIL")
    sys.exit(1)
print("ALL OK")
