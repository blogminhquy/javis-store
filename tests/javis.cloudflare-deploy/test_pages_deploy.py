"""cf_pages_deploy tạo được dự án Pages mới trên Wrangler 4.17x (blogminhquy/javis-os#2176).

    JAVIS_OS_DIR=../javis-os python tests/javis.cloudflare-deploy/test_pages_deploy.py      (không mạng)

Wrangler 4.107.0 trở đi báo dự án chưa có bằng câu `The Pages project "<ten>" does not exist.`, không còn
"project not found" hay mã 8000007 trong output, nên plugin không chạy bước tạo dự án và trả ok=false.

Từ 4.108.0, `wrangler pages project create` chạy trong một AI agent sẽ chuyển dự án Pages MỚI sang Workers (ghi
wrangler.jsonc và .assetsignore vào thư mục, ra *.workers.dev), trừ khi có cờ ẩn `--force`. Cờ đó chỉ cần ở bước
tạo: dự án có rồi thì Wrangler không chuyển nữa. Bước deploy của plugin luôn truyền `--branch` và
`--commit-dirty`, hai cờ khiến Wrangler không chuyển lệnh deploy sang Workers, nên deploy không cần `--force`.

Wrangler cũ hơn 4.108.0 (npx còn giữ bản cũ trong bộ đệm) không biết `--force` và từ chối nó ("Unknown argument"):
khi đó plugin tạo lại không kèm cờ, vì bản đó cũng không chuyển sang Workers.

Bản Wrangler nào lỡ chuyển sang Workers (bỏ qua `--force`) thì ghi wrangler.jsonc và .assetsignore vào thư mục nó
chạy. Bước tạo vì thế chạy trong một thư mục trống tạm, để hai tệp đó không lẫn vào trang deploy ngay sau
(`LenhTaoKhongXaThuMucWeb`, chạy một wrangler giả thật bằng tiến trình con, chỉ trên Linux/macOS).

Phần còn lại nạp thẳng plugin.py, thay `_chay` bằng bản giả ghi lại argv, không gọi Wrangler thật.
"""
import asyncio
import importlib.util
import json
import os
import sys
import textwrap
import tempfile
import unittest
from pathlib import Path

PLUGIN = (Path(__file__).resolve().parents[2] / "packs" / "javis.cloudflare-deploy" / "plugins"
          / "cloudflare-deploy" / "plugin.py")

CU = ("✘ [ERROR] A request to the Cloudflare API (/accounts/x/pages/projects/trang) failed.\n"
      "  Project not found. The specified project name does not match any of your existing projects. "
      "[code: 8000007]")
MOI = ('X [ERROR] The Pages project "trang-moi" does not exist.\n'
       "Maybe you intended to deploy a Worker project instead? Workers are the recommended way to deploy "
       "all new projects. If so, run `wrangler deploy`.\n\n"
       "Otherwise, if you are trying to create a new Pages project, start by running: "
       "`wrangler pages project create` (though we strongly recommend using Workers instead).")


def _nap():
    # Không ghi __pycache__ vào thư mục gói: tools/kiem-tra.py so zip với từng tệp trên đĩa.
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("cf_deploy_plugin_test", PLUGIN)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _kq(ma=0, out=""):
    return {"ma": ma, "het_gio": False, "out": out, "giay": 0.1}


class NhanCauBaoChuaCo(unittest.TestCase):
    def setUp(self):
        self.p = _nap()

    def test_cau_cu_van_nhan(self):
        for out in (CU, "Error: Could not find project trang", "code 8000007"):
            self.assertTrue(self.p._du_an_chua_co(out), out)

    def test_cau_moi_cua_wrangler_4_17x(self):
        self.assertTrue(self.p._du_an_chua_co(MOI))

    def test_loi_khac_khong_nhan(self):
        for out in ("", "Authentication error [code: 10000]",
                    "ENOENT: no such file or directory, the path does not exist"):
            self.assertFalse(self.p._du_an_chua_co(out), out)


class TaoDuAnKhiChuaCo(unittest.TestCase):
    def setUp(self):
        self.p = _nap()
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "index.html").write_text("<h1>hi</h1>", encoding="utf-8")
        p = self.p
        p._npx = lambda: "npx"
        p._ket_noi = lambda ten=None: ({"id": "cf1", "label": "Cloudflare"}, None)
        p._can_toan_quyen = lambda conn: ""
        p._thu_muc = lambda ctx, raw: (self.dir, None)
        p._bi_mat = lambda conn: {"api_token": "tok-bi-mat", "account_id": "acc"}
        self.goi = []

    def tearDown(self):
        self.tmp.cleanup()

    def _gia(self, tra_loi):
        async def _chay(argv, cwd, env, timeout):
            self.goi.append(list(argv))
            return tra_loi(argv)
        self.p._chay = _chay

    def _deploy(self):
        return asyncio.run(self.p._pages_deploy({"path": "web", "project_name": "trang-moi"}, None))

    def test_bao_does_not_exist_thi_tao_roi_deploy_lai(self):
        def tra_loi(argv):
            if "create" in argv:
                return _kq(0, "Successfully created the 'trang-moi' project.")
            if sum("deploy" in g for g in self.goi) == 1:
                return _kq(1, MOI)
            return _kq(0, "Deployment complete! https://abc.trang-moi.pages.dev")
        self._gia(tra_loi)
        kq = self._deploy()

        self.assertEqual(len(self.goi), 3, self.goi)
        deploy1, tao, deploy2 = self.goi
        self.assertEqual(deploy1[2:5], [self.p.WRANGLER, "pages", "deploy"])
        self.assertEqual(tao[2:7], [self.p.WRANGLER, "pages", "project", "create", "trang-moi"])
        self.assertIn("--force", tao, "thiếu --force: Wrangler 4.108+ chuyển dự án Pages mới sang Workers")
        self.assertEqual(tao[tao.index("--production-branch") + 1], "main")
        self.assertEqual(deploy2, deploy1, "deploy lại phải đúng lệnh lần đầu")
        self.assertNotIn("--force", deploy1, "deploy không cần --force: dự án đã có thì Wrangler không chuyển")
        self.assertTrue(kq["ok"], kq)
        self.assertTrue(kq["project_created"], kq)
        self.assertEqual(kq["urls"], ["https://abc.trang-moi.pages.dev"])

    def test_wrangler_cu_khong_biet_force_thi_tao_khong_co(self):
        def tra_loi(argv):
            if "create" in argv:
                if "--force" in argv:
                    return _kq(1, "✘ [ERROR] Unknown argument: force")
                return _kq(0, "Successfully created the 'trang-moi' project.")
            if sum("deploy" in g for g in self.goi) == 1:
                return _kq(1, CU)
            return _kq(0, "Deployment complete! https://abc.trang-moi.pages.dev")
        self._gia(tra_loi)
        kq = self._deploy()

        tao = [g for g in self.goi if "create" in g]
        self.assertEqual(len(tao), 2, self.goi)
        self.assertIn("--force", tao[0])
        self.assertNotIn("--force", tao[1])
        self.assertEqual(tao[1], [a for a in tao[0] if a != "--force"])
        self.assertTrue(kq["ok"], kq)
        self.assertTrue(kq["project_created"], kq)

    def test_tao_loi_that_thi_dung_khong_deploy_lai(self):
        def tra_loi(argv):
            if "create" in argv:
                return _kq(1, "✘ [ERROR] Authentication error [code: 10000] tok-bi-mat")
            return _kq(1, MOI)
        self._gia(tra_loi)
        kq = self._deploy()

        self.assertEqual(len(self.goi), 2, self.goi)
        self.assertFalse(kq["ok"])
        self.assertEqual(kq["step"], "pages project create")
        self.assertNotIn("tok-bi-mat", kq["output"])

    def test_du_an_da_co_thi_khong_tao(self):
        self._gia(lambda argv: _kq(0, "Deployment complete! https://abc.trang-moi.pages.dev"))
        kq = self._deploy()
        self.assertEqual(len(self.goi), 1, self.goi)
        self.assertTrue(kq["ok"])
        self.assertFalse(kq["project_created"])


# Wrangler giả: một tệp chạy được thay cho npx. Bước tạo luôn ghi wrangler.jsonc và .assetsignore vào thư mục
# nó chạy, như lần Wrangler chuyển dự án sang Workers. `pages deploy` gặp cấu hình Workers trong thư mục thì
# lỗi như người báo lỗi gặp, không thì ghi lại các tệp nó đưa lên.
FAKE_WRANGLER = """#!{python}
import json, os, sys
from pathlib import Path
state = Path({state!r})
st = json.loads(state.read_text())
args = sys.argv[1:]
cwd = Path.cwd()
if args[2:5] == ["pages", "project", "create"]:
    st["create_cwd"] = str(cwd)
    (cwd / "wrangler.jsonc").write_text('{{"name": "%s", "assets": {{"directory": "."}}}}' % args[5])
    (cwd / ".assetsignore").write_text("wrangler.jsonc\\n")
    if st.get("create_makes_project", True):
        st["projects"].append(args[5])
        print("Successfully created the '%s' project." % args[5])
    else:
        print("Delegating to the latest version of Cloudflare Pages, now part of Cloudflare Workers")
        print("https://%s.acc.workers.dev" % args[5])
    state.write_text(json.dumps(st))
    sys.exit(0)
if args[2:4] == ["pages", "deploy"]:
    name = args[args.index("--project-name") + 1]
    if name not in st["projects"]:
        print('X [ERROR] The Pages project "%s" does not exist.' % name)
        sys.exit(1)
    if (cwd / "wrangler.jsonc").is_file():
        print("X [ERROR] wrangler.jsonc is not a Pages configuration file")
        sys.exit(1)
    st["uploaded"] = sorted(os.listdir(cwd))
    state.write_text(json.dumps(st))
    print("Deployment complete! https://abc.%s.pages.dev" % name)
    sys.exit(0)
print("unexpected: %r" % args)
sys.exit(2)
"""


@unittest.skipUnless(os.name == "posix", "wrangler giả là script có shebang")
class LenhTaoKhongXaThuMucWeb(unittest.TestCase):
    def setUp(self):
        self.p = _nap()
        self.tmp = tempfile.TemporaryDirectory()
        goc = Path(self.tmp.name)
        self.web = goc / "web"
        self.web.mkdir()
        (self.web / "index.html").write_text("<h1>hi</h1>", encoding="utf-8")
        self.state = goc / "state.json"
        self.state.write_text(json.dumps({"projects": []}))
        fake = goc / "npx"
        fake.write_text(textwrap.dedent(FAKE_WRANGLER.format(python=sys.executable, state=str(self.state))))
        fake.chmod(0o755)
        p = self.p
        p._npx = lambda: str(fake)
        p._ket_noi = lambda ten=None: ({"id": "cf1", "label": "Cloudflare"}, None)
        p._can_toan_quyen = lambda conn: ""
        p._thu_muc = lambda ctx, raw: (self.web, None)
        p._bi_mat = lambda conn: {"api_token": "tok-bi-mat", "account_id": "acc"}

    def tearDown(self):
        self.tmp.cleanup()

    def _deploy(self):
        return asyncio.run(self.p._pages_deploy({"path": "web", "project_name": "trang-moi"}, None))

    def _st(self):
        return json.loads(self.state.read_text())

    def test_tep_workers_cua_buoc_tao_khong_vao_trang(self):
        kq = self._deploy()
        st = self._st()
        self.assertTrue(kq["ok"], kq)
        self.assertTrue(kq["project_created"], kq)
        self.assertNotEqual(Path(st["create_cwd"]).resolve(), self.web.resolve(),
                            "bước tạo không được chạy trong thư mục web")
        self.assertFalse(Path(st["create_cwd"]).exists(), "thư mục tạm của bước tạo phải được xoá")
        self.assertEqual(sorted(os.listdir(self.web)), ["index.html"])
        self.assertEqual(st["uploaded"], ["index.html"])
        self.assertNotIn("warning", kq)

    def test_wrangler_chuyen_sang_workers_thi_bao_ro(self):
        st = self._st()
        st["create_makes_project"] = False
        self.state.write_text(json.dumps(st))
        kq = self._deploy()
        self.assertFalse(kq["ok"], kq)
        self.assertIn("Workers", kq.get("hint", ""), kq)
        self.assertEqual(sorted(os.listdir(self.web)), ["index.html"])

    def test_tep_workers_co_san_thi_canh_bao_khong_xoa(self):
        st = self._st()
        st["projects"] = ["trang-moi"]
        self.state.write_text(json.dumps(st))
        (self.web / ".assetsignore").write_text("x\n", encoding="utf-8")
        kq = self._deploy()
        self.assertTrue(kq["ok"], kq)
        self.assertIn(".assetsignore", kq.get("warning", ""), kq)
        self.assertTrue((self.web / ".assetsignore").is_file(), "không được tự xoá tệp của chủ")


if __name__ == "__main__":
    r = unittest.main(exit=False, verbosity=2).result
    sys.exit(0 if r.wasSuccessful() else 1)
