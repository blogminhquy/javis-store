"""Zernio's MCP tools land in the right permission group, by the old names (v1) and the new ones (v2).

    JAVIS_OS_DIR=../javis-os python tests/javis.zernio/test_zernio_permissions.py      (no network)

blogminhquy/javis-os#2731: `call_operation` of MCP v2 runs every operation of Zernio, and an undeclared name with no
write verb in it counts as a read, so a Read only connection could post through it."""
import json
import os
import sys
from pathlib import Path

STORE = Path(__file__).resolve().parents[2]
ROOT = Path(os.environ.get("JAVIS_OS_DIR") or (STORE.parent / "javis-os")).resolve()
sys.path.insert(0, str(ROOT / "server"))
import mcp_catalog  # noqa: E402

CON = json.loads((STORE / "packs" / "javis.zernio" / "connectors" / "zernio.json").read_text(encoding="utf-8"))
fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  [{extra}]"))
    if not cond:
        fails.append(name)


def group(tool, args=None):
    return mcp_catalog.classify(CON, tool, args)


def run(op):
    return group("call_operation", {"operation_id": op, "arguments": {}})


check("new connections use the v2 address", CON["url"] == "https://mcp.zernio.com/v2/mcp", CON["url"])

for names, want in (
        (("list_posts", "get_post", "list_accounts", "list_conversation_messages", "list_post_comments", "get_job",
          "validate_media", "validate_post_job", "search_operations", "docs_search", "zernio_overview",
          "show_failed_posts", "posts_list", "comments_list_inbox_comments"), "read"),
        (("create_media_upload", "complete_media_upload", "create_media_upload_link", "profiles_create"), "write"),
        (("create_post", "delete_post", "create_post_retry", "create_comment_reply", "send_message",
          "send_email_message", "create_broadcast", "open_managed_ad_account", "invite_creator_campaign_participant",
          "order_imessage_sender", "support_ask", "ui_publish_post", "ui_dismiss_ads_alert", "retweet_post",
          "dial_call", "posts_create", "call_tool"), "danger")):
    wrong = {n: group(n) for n in names if group(n) != want}
    check(f"tools that are {want}", not wrong, wrong)

check("call_operation is listed on a Read only connection", group("call_operation") == "read")
check("it reads by either spelling", run("listPosts") == run("list_posts") == run("getAdAccountHealth") == "read")
check("it drafts", run("createProfile") == run("create_media_upload") == "write")
bad = [o for o in ("createPost", "create_post", "deletePost", "sendMessage", "createBroadcast", "purchasePhoneNumber",
                   "getWebhookCredentials", "getTrackingSite", "somethingZernioAddsLater", "") if run(o) != "danger"]
check("posting, sending, paying, secrets and unknown operations need Full access", not bad, bad)
check("no operation name at all needs Full access", group("call_operation", {}) == "danger")
for perm, op, want in (("readonly", "createPost", False), ("safe", "createPost", False), ("readonly", "listPosts", True),
                       ("safe", "createProfile", True), ("full", "createPost", True)):
    got = mcp_catalog.allowed(CON, perm, "full", "call_operation", {"operation_id": op})[0]
    check(f"{perm}: {op} {'runs' if want else 'is blocked'}", got is want)

print("\nALL PASS" if not fails else f"\n{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
