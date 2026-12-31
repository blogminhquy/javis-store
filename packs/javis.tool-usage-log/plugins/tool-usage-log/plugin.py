"""Plugin `tool-usage-log` of the pack javis.tool-usage-log: how often each tool is called.

The hook `post_tool_call` runs after every tool call, whichever model made it, and adds one to that tool's count. The
tool `javis_tool_stats` shows the totals. Only tool names and numbers are stored, in this plugin's own data folder
(`plugin-data/tool-usage-log/counts.json`), never in a brain.

It came over from Javis OS (`system/plugins/tool-audit`) on 2026-12-31. The first time it loads it COPIES the counts of
that old plugin (`plugin-data/tool-audit/counts.json`) and leaves the old file where it is.
"""
from __future__ import annotations

import json
import os
import threading

OLD_SLUG = "tool-audit"


def _read(path):
    """The counts in `path` as {tool: number}, or None when the file is missing or not readable as counts."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {str(k): int(v) for k, v in data.items()}
    except Exception:
        return None


def _write(path, data):
    """Write beside the file, then swap: a crash or a full disk halfway leaves the old counts whole."""
    part = path.with_suffix(".part")
    part.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(part, path)


def register(ctx):
    counts_file = ctx.data_dir / "counts.json"
    lock = threading.Lock()

    if not counts_file.exists():
        old = _read(ctx.data_dir.parent / OLD_SLUG / "counts.json")
        if old:
            try:
                _write(counts_file, old)
            except OSError:
                pass

    def _on_post_tool_call(tool_name="", **_):
        # Reading the totals is not usage, so it is not counted.
        if not tool_name or tool_name == "javis_tool_stats":
            return
        with lock:
            data = _read(counts_file)
            if data is None:
                if counts_file.exists():
                    return          # unreadable right now: skip one count instead of starting over from zero
                data = {}
            data[tool_name] = data.get(tool_name, 0) + 1
            try:
                _write(counts_file, data)
            except OSError:
                pass

    def _stats(args, cctx):
        data = _read(counts_file)
        if data is None and counts_file.exists():
            return f"ERROR: Không đọc được tệp số đếm {counts_file}. Xoá tệp đó thì Javis đếm lại từ đầu."
        if not data:
            return "Chưa ghi nhận lượt gọi tool nào. Chat vài lượt có dùng tool rồi xem lại."
        top = sorted(data.items(), key=lambda kv: kv[1], reverse=True)[:20]
        return json.dumps({
            "total_calls": sum(data.values()),
            "distinct_tools": len(data),
            "top": [{"tool": k, "calls": v} for k, v in top],
        }, ensure_ascii=False)

    ctx.register_hook("post_tool_call", _on_post_tool_call)
    ctx.register_tool(
        name="javis_tool_stats",
        description=("Thống kê số lần mỗi tool đã được gọi trên máy này (gói Nhật ký dùng tool ghi lại). "
                     "Xem tool hoặc nguồn dữ liệu nào Javis hay dùng nhất."),
        description_en=("How many times each tool has been called on this machine (recorded by the Tool usage log "
                        "pack). Shows which tools and data sources Javis uses most."),
        handler=_stats, min_mode="readonly",
        schema={"type": "object", "properties": {}},
    )
