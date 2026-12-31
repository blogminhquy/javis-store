"""The pack javis.meta-ads-graph: the Meta Ads card together with the plugin `meta-ads` that reads the numbers.

    JAVIS_OS_DIR=../javis-os python tests/javis.meta-ads-graph/test_meta_ads.py

No network (the token and `_get` are faked), made-up ids. The plugin tests came over from Javis OS
(`tests/python/test_meta_graph.py`, `test_graph_output_secrets.py`) with the plugin on 2026-12-31. Pinned:
  1. The pack brings the card AND the plugin, under a slug the app has never used, only on app versions whose Store
     installs a pack switched on.
  2. Four read-only tools; blocked with a clear message while nobody is signed in.
  3. Each tool asks Graph for the right thing, and Facebook's own error text comes through.
  4. No token ever reaches the answer, nested paging links included.
  5. The real zip installs through pack_install and gives the four tools exactly once, whether or not the app still
     carries its own copy of the plugin.
"""
from _paths import PACK, ROOT, zip_of  # noqa: E402  (server/ of Javis OS on sys.path)
import asyncio
import importlib.util
import json
import re
import sys
from urllib.parse import parse_qs, urlsplit

TOOLS = {"meta_ads_accounts", "meta_ads_insights", "meta_ads_campaigns", "meta_ads_get"}
_fails = []


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  [{str(detail)[:400]}]"))
    if not cond:
        _fails.append(name)


# ---- 1. The pack ----
manifest = (PACK / "javis-pack.yaml").read_text(encoding="utf-8")
plugin_yaml = (PACK / "plugins" / "meta-ads" / "plugin.yaml").read_text(encoding="utf-8")
check("pack: brings the card and the plugin",
      "connectors/meta-ads-graph.json" in manifest and "plugins/meta-ads" in manifest)
check("pack: plugin.yaml carries the pack's version",
      re.search(r"^version:\s*(\S+)", manifest, re.M).group(1) == re.search(r"^version:\s*(\S+)", plugin_yaml, re.M).group(1))
compat = re.search(r'app:\s*">=(\d+)\.(\d+)\.(\d+)"', manifest)
check("pack: only for apps whose Store installs a pack switched on (0.767.0)",
      bool(compat) and tuple(int(x) for x in compat.groups()) >= (0, 767, 0))
check("pack: the plugin's slug is not one the app ships",
      not (ROOT / "system" / "plugins" / "meta-ads").exists() and "slug: meta-ads\n" in plugin_yaml)
check("pack: every tool is listed in plugin.yaml", all(f"  - {t}\n" in plugin_yaml for t in TOOLS))

# ---- 2. The plugin ----
spec = importlib.util.spec_from_file_location("meta_ads_pack_test", str(PACK / "plugins" / "meta-ads" / "plugin.py"))
plug = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plug)


class _Ctx:
    def __init__(self):
        self.tools = []

    def register_tool(self, name, description, handler, schema=None, min_mode="readonly", check_fn=None, **k):
        self.tools.append({"name": name, "min_mode": min_mode, "check_fn": check_fn})


ctx = _Ctx()
plug.register(ctx)
check("plugin: the four tools", {t["name"] for t in ctx.tools} == TOOLS)
check("plugin: all read-only", all(t["min_mode"] == "readonly" for t in ctx.tools))
check("plugin: uses the card of this pack",
      json.loads((PACK / "connectors" / "meta-ads-graph.json").read_text(encoding="utf-8"))["id"] == plug.CONNECTOR_ID)
real_connected = plug._connected_id
plug._connected_id = lambda: None
check("plugin: blocked while nobody is signed in", "Chưa kết nối" in (plug._check() or ""))


# ---- 3. The handlers ----
async def handlers():
    plug._connected_id = lambda: "cmeta"
    calls = {}

    async def token():
        return "TOK"

    async def get(path, params, tok):
        calls["last"] = (path, params, tok)
        if path == "me/adaccounts" and (params or {}).get("limit") == 1:
            return {"data": [{"account_id": "123"}]}
        if path == "me/adaccounts":
            return {"data": [{"account_id": "123", "name": "Shop A", "currency": "VND"}]}
        if path.endswith("/insights"):
            return {"data": [{"spend": "50000"}]}
        if path.endswith("/campaigns"):
            return {"data": [{"name": "Camp 1", "status": "ACTIVE"}]}
        return {"ok": True}

    plug._token, plug._get = token, get
    r = await plug._accounts({}, None)
    check("accounts: returned, with the token passed on", "Shop A" in r and calls["last"][2] == "TOK")
    r = await plug._insights({"date_preset": "last_30d"}, None)
    check("insights: no account given means the first one, and the period is used",
          "50000" in r and calls["last"][0] == "act_123/insights" and calls["last"][1]["date_preset"] == "last_30d")
    await plug._insights({"since": "2026-06-01", "until": "2026-06-10", "account_id": "act_999"}, None)
    check("insights: since and until become a time_range, the account id is kept",
          calls["last"][0] == "act_999/insights" and "time_range" in calls["last"][1])
    r = await plug._campaigns({}, None)
    check("campaigns: listed", "Camp 1" in r and calls["last"][0] == "act_123/campaigns")
    await plug._campaigns({"limit": 9999}, None)
    check("campaigns: at most 200 asked for", calls["last"][1]["limit"] == 200)
    check("get: no path is an error, not a call", (await plug._raw_get({}, None)).startswith("ERROR"))
    await plug._raw_get({"path": "/me/businesses", "params": '{"fields": "name"}'}, None)
    check("get: a path and params written as text", calls["last"][:2] == ("me/businesses", {"fields": "name"}))

    async def refused(path, params, tok):
        return {"error": {"message": "Invalid OAuth access token.", "code": 190}}
    plug._get = refused
    r = await plug._accounts({}, None)
    check("Facebook's own error text comes through", r.startswith("ERROR") and "Invalid OAuth" in r)

asyncio.run(handlers())

# ---- 4. No credential in an answer ----
payload = {
    "data": [{"id": "1", "paging": {"next": "https://graph.facebook.com/v25.0/c?after=a%2Bb&access_token=FAKE_PAGE"}}],
    "paging": {"cursors": {"before": "B", "after": "A"},
               "next": "https://graph.facebook.com/v25.0/x?%61ccess_token=FAKE_USER&limit=1&after=A"},
    "nested": [{"access_token": "FAKE_NESTED", "count": 4}],
}
out = plug._fmt(payload)
safe = json.loads(out)
check("no token in the answer, nested ones included", "FAKE_" not in out)
check("the cursor of the next page is kept",
      parse_qs(urlsplit(safe["paging"]["next"]).query) == {"limit": ["1"], "after": ["A"]})
err = plug._fmt({"error": {"message": "Failed https://graph.facebook.com/a?access_token=FAKE_E&limit=2"}})
check("no token in an error either", err.startswith("ERROR:") and "FAKE_E" not in err)

# ---- 5. The real zip, through the app's own installer ----
import mcp_catalog  # noqa: E402
import pack_install  # noqa: E402
import packs  # noqa: E402
import plugins_host  # noqa: E402

seen = pack_install.soi(zip_of().read_bytes(), zip_of().name)
check("zip: accepted by the installer", seen.get("ok") and not seen.get("error"), seen.get("error"))
check("zip: the consent screen lists the card and the plugin",
      seen.get("connectors") == ["meta-ads-graph"] and seen.get("plugins") == ["meta-ads"] and seen.get("tier") == "code",
      seen)
done = pack_install.cai(seen["staging_id"], seen["sha256"], enable=True)
check("zip: installs", done.get("ok"), done)
packs.invalidate()
plugins_host.invalidate()
check("installed: the card is in the catalog", "meta-ads-graph" in mcp_catalog.load())
tools, _route = plugins_host.plugin_tools(mode="full")
names = [t["fn"] for t in tools]
check("installed: each of the four tools exactly once",
      sorted(n for n in names if n.startswith("meta_ads_")) == sorted(TOOLS), names)

if _fails:
    print(f"\nFAIL - {len(_fails)}: {_fails}")
    sys.exit(1)
print("\nOK - javis.meta-ads-graph")
