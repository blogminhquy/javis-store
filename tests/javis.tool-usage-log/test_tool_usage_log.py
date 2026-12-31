"""The pack javis.tool-usage-log: counts every tool call and shows the most used tools.

    JAVIS_OS_DIR=../javis-os python tests/javis.tool-usage-log/test_tool_usage_log.py

No network. The real zip is installed through the app's own pack_install and the hook is fired the way the app fires
it. Pinned:
  1. The pack brings one plugin, under a slug the app has never used.
  2. First load copies the counts of the app's old plugin `tool-audit` and leaves that file untouched.
  3. Every call adds one, also with many at once; reading the totals is not counted.
  4. A counts file that cannot be read is never started over from zero.
  5. The old file is copied only once: a later load keeps the newer counts.
"""
from _paths import PACK, ROOT, zip_of  # noqa: E402  (server/ of Javis OS on sys.path)
import asyncio
import json
import os
import sys
import threading
from pathlib import Path

import pack_install  # noqa: E402
import packs  # noqa: E402
import plugins_host  # noqa: E402

_fails = []


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  [{str(detail)[:400]}]"))
    if not cond:
        _fails.append(name)


STATE = Path(os.environ["JAVIS_STATE_DIR"])
old_file = STATE / "plugin-data" / "tool-audit" / "counts.json"
new_file = STATE / "plugin-data" / "tool-usage-log" / "counts.json"
OLD = {"javis_read": 200000, "javis_write": 49000, "tìm_ghi_chú": 1000}


def counts():
    return json.loads(new_file.read_text(encoding="utf-8"))


def stats():
    _tools, route = plugins_host.plugin_tools(mode="readonly")
    return asyncio.run(route["javis_tool_stats"]["call"]({}))


# ---- 1. The pack ----
plugin_yaml = (PACK / "plugins" / "tool-usage-log" / "plugin.yaml").read_text(encoding="utf-8")
check("pack: the plugin's slug is not one the app ships",
      not (ROOT / "system" / "plugins" / "tool-usage-log").exists() and "slug: tool-usage-log\n" in plugin_yaml)

# ---- 2. Installed on a machine that used the old plugin ----
old_file.parent.mkdir(parents=True)
old_file.write_text(json.dumps(OLD, ensure_ascii=False), encoding="utf-8")
before = old_file.read_bytes()
seen = pack_install.soi(zip_of().read_bytes(), zip_of().name)
check("zip: accepted by the installer", seen.get("ok") and not seen.get("error"), seen.get("error"))
done = pack_install.cai(seen["staging_id"], seen["sha256"], enable=True)
check("zip: installs", done.get("ok"), done)
packs.invalidate()
plugins_host.invalidate()
check("installed: the tool is there", "250000" in stats(), stats())
check("first load: the old counts came over", counts() == OLD)
check("first load: the old file is untouched", old_file.read_bytes() == before)

# ---- 3. Counting ----
plugins_host.fire_hook("post_tool_call", tool_name="javis_read")
plugins_host.fire_hook("post_tool_call", tool_name="something_new")
plugins_host.fire_hook("post_tool_call", tool_name="javis_tool_stats")
plugins_host.fire_hook("post_tool_call", tool_name="")
check("a call adds one, a new tool starts at one, reading the totals is not counted",
      counts() == {**OLD, "javis_read": 200001, "something_new": 1}, counts())
threads = [threading.Thread(target=lambda: [plugins_host.fire_hook("post_tool_call", tool_name="busy")
                                            for _ in range(25)]) for _ in range(8)]
[t.start() for t in threads]
[t.join() for t in threads]
check("many calls at once are all counted", counts().get("busy") == 200, counts().get("busy"))
top = json.loads(stats())
check("the totals add up and the most used tool is first",
      top["total_calls"] == sum(counts().values()) and top["top"][0] == {"tool": "javis_read", "calls": 200001}, top)

# ---- 4. A damaged file ----
good = new_file.read_bytes()
new_file.write_bytes(good[:20])
plugins_host.fire_hook("post_tool_call", tool_name="javis_read")
check("a file that cannot be read is left alone, not started over", new_file.read_bytes() == good[:20])
check("and the tool says so instead of saying nothing was counted", stats().startswith("ERROR"), stats())
new_file.write_bytes(good)

# ---- 5. Loaded again ----
plugins_host.invalidate()
stats()
check("loaded again: the newer counts stay", new_file.read_bytes() == good)
check("nothing half-written is left", sorted(p.name for p in new_file.parent.iterdir()) == ["counts.json"])

if _fails:
    print(f"\nFAIL - {len(_fails)}: {_fails}")
    sys.exit(1)
print("\nOK - javis.tool-usage-log")
