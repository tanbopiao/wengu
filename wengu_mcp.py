#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
wengu-mcp —— wengu 的 MCP stdio 服务入口（纯标准库，零依赖）

铭文：温故而知新，可以为师矣（《论语·为政》）

把 wengu.py 的八个命令暴露为 MCP 工具，协议实现为最小 JSON-RPC 2.0 stdio
循环（initialize / tools/list / tools/call / ping），不引入 mcp SDK，
维持「纯标准库、零依赖、不新增服务进程」的轻量化铁律。

用法（MCP 客户端配置）：
  uvx --from wengu wengu-mcp
或安装后直接运行：
  wengu-mcp
"""
import contextlib
import io
import json
import sys

import wengu

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "wengu", "version": "1.2.0"}

# ---- 工具定义：与 wengu.py 八个子命令一一对应 ----

_ADD_SCHEMA = {
    "type": "object",
    "properties": {
        "project": {"type": "string", "description": "项目名（存储为 ~/.wengu/<project>.jsonl）"},
        "type": {"type": "string", "enum": list(wengu.TYPES), "description": "观察类型，默认 note"},
        "title": {"type": "string", "description": "一句话标题"},
        "narrative": {"type": "string", "description": "正文叙述"},
        "facts": {"type": "array", "items": {"type": "string"}, "description": "支撑事实列表"},
        "files": {"type": "array", "items": {"type": "string"}, "description": "相关文件路径列表"},
        "scope": {"type": "string", "enum": list(wengu.SCOPES), "description": "作用域，默认 agent"},
        "valid_to": {"type": "string", "description": "有效期止（ISO 时刻），过期自动降权"},
        "key": {"type": "string", "description": "显式 key；缺省自动生成"},
        "append_key": {"type": "string", "description": "追加模式：向指定 key 追加证据"},
        "supersede": {"type": "integer", "description": "显式标记演化自某条记录 ID"},
    },
    "required": ["project", "title", "narrative"],
}

_SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {
        "project": {"type": "string"},
        "text": {"type": "string", "description": "会话结束摘要文本"},
    },
    "required": ["project", "text"],
}

_INDEX_SCHEMA = {
    "type": "object",
    "properties": {
        "project": {"type": "string"},
        "limit": {"type": "integer", "description": "返回条数，默认 50"},
    },
    "required": ["project"],
}

_SEARCH_SCHEMA = {
    "type": "object",
    "properties": {
        "project": {"type": "string"},
        "query": {"type": "string", "description": "关键词（字面命中，非语义）"},
        "limit": {"type": "integer", "description": "默认 10"},
        "max_tokens": {"type": "integer", "description": "token 预算截断"},
    },
    "required": ["project", "query"],
}

_TIMELINE_SCHEMA = {
    "type": "object",
    "properties": {
        "project": {"type": "string"},
        "id": {"type": "integer", "description": "记录 ID"},
        "around": {"type": "integer", "description": "前后各取几条，默认 3"},
    },
    "required": ["project", "id"],
}

_GET_SCHEMA = {
    "type": "object",
    "properties": {
        "project": {"type": "string"},
        "ids": {"type": "array", "items": {"type": "integer"}, "description": "记录 ID 列表"},
    },
    "required": ["project", "ids"],
}

_FORGET_SCHEMA = {
    "type": "object",
    "properties": {
        "project": {"type": "string"},
        "id": {"type": "integer", "description": "要软遗忘的记录 ID"},
    },
    "required": ["project", "id"],
}

_STATS_SCHEMA = {
    "type": "object",
    "properties": {"project": {"type": "string"}},
    "required": ["project"],
}

TOOLS = [
    {"name": "wengu_add", "description": "沉淀一条观察（决策/修复/功能/笔记），自动置信度、truth_type 推断与相似检测",
     "inputSchema": _ADD_SCHEMA},
    {"name": "wengu_summary", "description": "会话结束沉淀摘要（Stop 等价物）", "inputSchema": _SUMMARY_SCHEMA},
    {"name": "wengu_index", "description": "新会话启动：注入紧凑索引（三维打分 ≥0.75 强制保留）", "inputSchema": _INDEX_SCHEMA},
    {"name": "wengu_search", "description": "第一层检索：关键词打分 + token 预算截断（字面命中，非语义）", "inputSchema": _SEARCH_SCHEMA},
    {"name": "wengu_timeline", "description": "第二层检索：某条记录的时间上下文", "inputSchema": _TIMELINE_SCHEMA},
    {"name": "wengu_get", "description": "第三层检索：按 ID 取全文详情", "inputSchema": _GET_SCHEMA},
    {"name": "wengu_forget", "description": "软遗忘：降检索优先级，不硬删，保留审计溯源", "inputSchema": _FORGET_SCHEMA},
    {"name": "wengu_stats", "description": "项目记忆统计（条数/类型/作用域/置信度分布）", "inputSchema": _STATS_SCHEMA},
]


def _run(tool, args):
    """调用 wengu.py 对应命令，捕获 stdout/stderr，返回 (文本, 是否出错)。"""
    out, err = io.StringIO(), io.StringIO()
    ns = None
    if tool == "wengu_add":
        ns = _ns(project=args["project"], type=args.get("type", "note"),
                 title=args["title"], narrative=args["narrative"],
                 fact=args.get("facts"), file=args.get("files"),
                 scope=args.get("scope", "agent"), valid_to=args.get("valid_to"),
                 key=args.get("key"), append=args.get("append_key"),
                 supersede=args.get("supersede"))
        fn = wengu.cmd_add
    elif tool == "wengu_summary":
        ns, fn = _ns(project=args["project"], text=args["text"]), wengu.cmd_summary
    elif tool == "wengu_index":
        ns, fn = _ns(project=args["project"], limit=args.get("limit", 50)), wengu.cmd_index
    elif tool == "wengu_search":
        ns, fn = _ns(project=args["project"], query=args["query"],
                     limit=args.get("limit", 10), max_tokens=args.get("max_tokens")), wengu.cmd_search
    elif tool == "wengu_timeline":
        ns, fn = _ns(project=args["project"], id=args["id"],
                     around=args.get("around", 3)), wengu.cmd_timeline
    elif tool == "wengu_get":
        ns, fn = _ns(project=args["project"], id=args["ids"]), wengu.cmd_get
    elif tool == "wengu_forget":
        ns, fn = _ns(project=args["project"], id=args["id"]), wengu.cmd_forget
    elif tool == "wengu_stats":
        ns, fn = _ns(project=args["project"]), wengu.cmd_stats
    else:
        return "unknown tool: %s" % tool, True

    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = fn(ns)
    text = out.getvalue()
    if err.getvalue():
        text = (text + "\n" if text else "") + err.getvalue()
    return text.strip() or "(no output)", rc != 0


def _ns(**kw):
    return type("Args", (), kw)()


def _handle(msg):
    """处理一条 JSON-RPC 请求；通知返回 None。"""
    method = msg.get("method", "")
    mid = msg.get("id")
    params = msg.get("params") or {}

    if method == "initialize":
        version = params.get("protocolVersion", PROTOCOL_VERSION)
        return _ok(mid, {
            "protocolVersion": version if str(version).startswith("2024-") else PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": SERVER_INFO,
        })
    if method == "notifications/initialized":
        return None
    if method == "ping":
        return _ok(mid, {})
    if method == "tools/list":
        return _ok(mid, {"tools": TOOLS})
    if method == "tools/call":
        text, is_error = _run(params.get("name", ""), params.get("arguments") or {})
        return _ok(mid, {"content": [{"type": "text", "text": text}], "isError": is_error})
    if mid is not None:
        return {"jsonrpc": "2.0", "id": mid,
                "error": {"code": -32601, "message": "method not found: %s" % method}}
    return None


def _ok(mid, result):
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def main():
    """stdio 主循环：每行一条 JSON-RPC 消息，响应单行 JSON 写回 stdout。"""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = _handle(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
