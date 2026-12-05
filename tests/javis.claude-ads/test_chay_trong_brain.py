"""Lõi Python và đường dẫn của javis.claude-ads phải chạy được ở nơi Javis cài skill.

    python tests/javis.claude-ads/test_chay_trong_brain.py

Skill gốc của Paid Ads (Claude Ads) chạy phần tính toán qua `claude-ads-core`. Bản plugin Claude Code có lệnh đó
trong một môi trường Python dựng riêng; Javis không dựng gì cả. Tác giả ghi đường lùi ngay trong skill gốc:
`PYTHONPATH=<plugin_root> python3 -m claude_ads_core` cho các lệnh không cần thư viện ngoài. Gói đặt
`claude_ads_core/`, `scripts/` và `control-plane/` vào skill `paid-ads` đúng vị trí tương đối như trong gốc plugin
(theo-goc/javis.claude-ads.json), nên <plugin_root> chính là thư mục skill đó, thứ Javis in ở dòng
"Base directory for this skill".

Test dựng đúng điều kiện ấy: chép skill vào `skills/` của một brain tạm (tên có dấu cách), mọi tệp 0644 như
`pack_install.py` của Javis đặt, không biến CLAUDE_* hay PYTHONPATH nào từ môi trường, rồi:

- chạy `ingest-export`, `diagnose` (chấm điểm cần `control-plane/manifests`, lõi tự tìm qua policy_root.py) và
  `status` từ gốc brain, cwd mặc định của terminal Javis, và từ một cwd khác với PYTHONPATH tuyệt đối;
- chạy các script mà skill gọi theo đường `scripts/...`: chúng phải tự tìm thấy `claude_ads_core` ở thư mục cha;
- soát mọi đường dẫn `../paid-ads/...` trong tệp `.md` có đích thật (skill gốc đổi tên từ `ads` thành `paid-ads`
  vì trùng skill của javis.marketingskills, và `thay` viết lại tiền tố đó), và không còn `../ads/` nào.

Lõi chỉ dùng thư viện chuẩn, nên test chạy được trên Python trống của CI. Repo gốc đổi cách chạy lõi (bỏ đường lùi
PYTHONPATH, chuyển lõi đi chỗ khác) thì test này đỏ ở lần đồng bộ, trước khi gói tới tay người dùng.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

GOI = Path(__file__).resolve().parents[2] / "packs" / "javis.claude-ads" / "skills"
GOC = "paid-ads"
DUONG = re.compile(r"\.\./paid-ads/[A-Za-z0-9_./-]*")
# Báo cáo chiến dịch tải từ giao diện Google Ads: hai dòng tiêu đề, số có dấu phẩy và ký hiệu tiền, dòng Total.
CSV = (
    "Campaign performance report\n"
    '"November 1, 2026 - November 30, 2026"\n'
    "Campaign,Campaign status,Budget,Cost,Impr.,Clicks,Conversions,Conv. value,Search impr. share,"
    "Search lost IS (budget),Search lost IS (rank),Bid strategy type,Target CPA\n"
    'Brand Search,Enabled,"$50.00","$1,234.56","12,345","1,234",100.00,"$5,000.00",85.12%,< 10%,5.00%,'
    "Target CPA,$20.00\n"
    "Generic,Enabled,$100.00,$2000,0,0,0,0,--,--,--,Maximize conversions,--\n"
    'Total: Campaigns,,"$150.00","$3,234.56","12,345","1,234",100.00,"$5,000.00",--,--,--,,\n'
)


def _md():
    return sorted(GOI.rglob("*.md"))


def _skill_cua(p: Path) -> Path:
    return GOI / p.relative_to(GOI).parts[0]


class ChayTrongBrain(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="claude-ads-"))
        cls.brain = cls.tmp / "My Brain"
        shutil.copytree(GOI, cls.brain / "skills")
        for f in (cls.brain / "skills").rglob("*"):
            if f.is_file():
                f.chmod(0o644)          # đúng như pack_install.py của Javis đặt
        (cls.brain / "data").mkdir()
        cls.csv = cls.brain / "data" / "google campaigns.csv"
        cls.csv.write_text(CSV, encoding="utf-8")
        cls.env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_", "PYTHON"))}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _chay(self, lenh, cwd=None, pythonpath="skills/paid-ads"):
        env = dict(self.env, PYTHONPATH=pythonpath) if pythonpath else dict(self.env)
        kq = subprocess.run([sys.executable, *lenh], cwd=str(cwd or self.brain), env=env,
                            capture_output=True, text=True, timeout=120)
        self.assertEqual(kq.returncode, 0, f"{lenh}: {kq.stderr[-800:]}")
        return kq.stdout

    def test_skill_goc_van_ghi_duong_lui_pythonpath(self):
        # Gói dựa vào đúng câu này của tác giả. Repo gốc bỏ nó thì phải xem lại cách gói đặt lõi.
        chu = (GOI / GOC / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("PYTHONPATH=<plugin_root> python3 -m claude_ads_core", chu)
        for p in ("claude_ads_core/__main__.py", "control-plane/manifests", "scripts/fetch_page.py"):
            self.assertTrue((GOI / GOC / p).exists(), p)

    def test_loi_doc_va_chan_doan_tu_goc_brain(self):
        snap = json.loads(self._chay(["-m", "claude_ads_core", "ingest-export", "--platform", "google",
                                      "--currency", "USD", str(self.csv)]))
        self.assertEqual(snap["account"]["platform"], "google")
        self.assertEqual(sorted(c["campaign_id"] for c in snap["campaigns"]), ["Brand Search", "Generic"])
        diag = json.loads(self._chay(["-m", "claude_ads_core", "diagnose", "--platform", "google",
                                      "--currency", "USD", "--business-revenue", "20000", str(self.csv)]))
        self.assertEqual(diag["currency"], "USD")
        # Chấm điểm đọc bộ luật trong control-plane/manifests: có hạng mục là lõi đã tự tìm thấy nó.
        self.assertTrue(diag["scoring"]["categories"], diag.get("scoring"))
        self.assertTrue(diag["findings"])
        status = json.loads(self._chay(["-m", "claude_ads_core", "status", "--as-of", "2026-12-05"]))
        self.assertIn("capabilities", status)

    def test_loi_chay_tu_cwd_khac(self):
        # Claude Code và Javis bản mới in đường dẫn tuyệt đối của skill; cwd khi ấy có thể ở bất cứ đâu.
        ra = self._chay(["-m", "claude_ads_core", "diagnose", "--platform", "google", "--currency", "USD",
                         str(self.csv)], cwd=self.tmp, pythonpath=str(self.brain / "skills" / GOC))
        self.assertTrue(json.loads(ra)["scoring"]["categories"])

    def test_script_tu_tim_thay_loi(self):
        s = self.brain / "skills" / GOC / "scripts"
        ra = json.loads(self._chay([str(s / "diagnose_portable.py"), str(self.csv)], pythonpath=None))
        self.assertIn("budget_is_triage", ra)
        # Hai script này import claude_ads_core ngay khi nạp: --help chạy được là đã tìm thấy lõi ở thư mục cha.
        for ten in ("generate_image.py", "capture_screenshot.py"):
            self.assertIn("usage:", self._chay([str(s / ten), "--help"], pythonpath=None))

    def test_khong_con_duong_dan_ads_cu(self):
        con = [p.relative_to(GOI).as_posix() for p in _md() if "../ads/" in p.read_text(encoding="utf-8")]
        self.assertEqual(con, [], "skill gốc nằm ở paid-ads/, ../ads/ trỏ nhầm sang skill `ads` của gói khác")

    def test_duong_dan_paid_ads_co_dich(self):
        thieu, dem = [], 0
        for p in _md():
            for duoi in DUONG.findall(p.read_text(encoding="utf-8")):
                dem += 1
                dich = (_skill_cua(p) / duoi.rstrip(".")).resolve()
                if not dich.exists():
                    thieu.append(f"{p.relative_to(GOI).as_posix()}: {duoi}")
        self.assertGreater(dem, 20)
        self.assertEqual(thieu, [])


if __name__ == "__main__":
    sys.exit(0 if unittest.main(exit=False, verbosity=1).result.wasSuccessful() else 1)
