#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wengu 1.1.0 记忆网关算子自检：12 项算子 + 向后兼容。纯标准库，直接 python 运行。"""
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WENGU = os.path.join(HERE, "..", "wengu.py")
PASS = 0
FAIL = []


def run(*args, home):
    env = dict(os.environ, HOME=home)
    return subprocess.run([sys.executable, WENGU] + list(args),
                          capture_output=True, text=True, env=env)


def load(home, project):
    path = os.path.join(home, ".wengu", project + ".jsonl")
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def check(name, cond):
    global PASS
    if cond:
        PASS += 1
        print("PASS %s" % name)
    else:
        FAIL.append(name)
        print("FAIL %s" % name)


def main():
    home = tempfile.mkdtemp(prefix="wengu_test_")
    P = "t"

    # 1. add：key 自动生成 + truth_type 推断 + scope + 置信度
    r = run("add", "--project", P, "--type", "decision",
            "--title", "网关改用 FastMCP",
            "--narrative", "官方 SDK 无 MCPServer 类，拍板改 FastMCP 构造函数传参",
            "--scope", "org", home=home)
    check("add exits 0", r.returncode == 0)
    recs = load(home, P)
    check("key auto-generated AUTO.*", recs[0]["key"].startswith("AUTO."))
    check("truth_type inferred decision", recs[0]["truth_type"] == "decision")
    check("scope stored", recs[0]["scope"] == "org")
    check("confidence graded", recs[0]["confidence"] in ("S", "A", "B", "C"))
    check("conf_score in range", 0.4 <= recs[0]["conf_score"] <= 0.95)
    check("evidence_count=1", recs[0]["evidence_count"] == 1)

    # 2. 重复写入：完全重复被拒（幂等）
    r = run("add", "--project", P, "--type", "decision",
            "--title", "网关改用 FastMCP",
            "--narrative", "官方 SDK 无 MCPServer 类，拍板改 FastMCP 构造函数传参",
            home=home)
    check("exact duplicate rejected", r.returncode == 1 and "duplicate" in r.stderr)

    # 3. 相似但不同：supersedes 自动标记，双版本保留
    r = run("add", "--project", P, "--type", "decision",
            "--title", "网关改用 FastMCP v2",
            "--narrative", "官方 SDK 无 MCPServer 类，拍板改 FastMCP 构造函数传参并升级 1.30",
            "--supersede", "1", home=home)
    recs = load(home, P)
    check("supersedes marked", recs[-1]["supersedes"] == 1)
    check("both versions kept", len(recs) == 2)

    # 4. append 追加模式：证据计数递增，历史保留
    key = recs[0]["key"]
    r = run("add", "--project", P, "--type", "decision",
            "--title", "补充证据", "--narrative", "实测 FastMCP 传参可用",
            "--append", key, home=home)
    recs = load(home, P)
    check("append evidence_count=2", recs[0]["evidence_count"] == 2)
    check("append history kept", len(recs[0]["history"]) == 1)

    # 5. 有效期窗口：过期降权 70%
    past = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 86400))
    r = run("add", "--project", P, "--type", "note",
            "--title", "临时口径", "--narrative", "临时折扣口径 special",
            "--valid-to", past, home=home)
    recs = load(home, P)
    expired_rec = recs[-1]
    r = run("search", "--project", P, "--query", "special", home=home)
    check("expired record searchable", "#3" in r.stdout)

    # 6. 软遗忘：降权不硬删
    r = run("forget", "--project", P, "--id", "3", home=home)
    recs = load(home, P)
    check("forgotten marked", recs[2]["forgotten"] is True)
    check("forgotten not deleted", len(recs) == 3)

    # 7. token 预算召回
    r = run("search", "--project", P, "--query", "FastMCP 传参",
            "--max-tokens", "60", home=home)
    lines = [l for l in r.stdout.strip().splitlines() if l.strip()]
    check("token budget truncates", 0 < len(lines) <= 2)

    # 7b. limit 截断：命中数超过 limit 时只返回 limit 条
    r = run("search", "--project", P, "--query", "网关 OR FastMCP OR special OR 旧记录",
            "--limit", "1", home=home)
    lines = [l for l in r.stdout.strip().splitlines() if l.strip()]
    check("limit caps result count", len(lines) == 1)
    r = run("search", "--project", P, "--query", "网关 OR FastMCP OR special OR 旧记录",
            home=home)
    lines = [l for l in r.stdout.strip().splitlines() if l.strip()]
    check("default limit applies", 0 < len(lines) <= 10)

    # 8. 三维打分：decision 高偏好记录强制保留
    r = run("index", "--project", P, "--limit", "1", home=home)
    check("index force-keep includes decision", "FastMCP" in r.stdout)

    # 9. stats：遗忘/演化/过期计数
    r = run("stats", "--project", P, home=home)
    check("stats counters", "forgotten=1" in r.stdout and "superseded=1" in r.stdout
          and "expired=1" in r.stdout)

    # 10. 向后兼容：旧格式记录（无新字段）可读且补默认值
    legacy = {"id": 99, "type": "note", "title": "旧记录", "narrative": "legacy record",
              "facts": [], "files": [], "ts": "2026-10-01T10:00:00+0800", "project": P}
    with open(os.path.join(home, ".wengu", P + ".jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(legacy, ensure_ascii=False) + "\n")
    r = run("stats", "--project", P, home=home)
    check("legacy record loads", r.returncode == 0 and "records=4" in r.stdout)
    r = run("get", "--project", P, "--id", "99", home=home)
    d = json.loads(r.stdout)
    check("legacy defaults filled", d["scope"] == "agent" and d["evidence_count"] == 1
          and d["forgotten"] is False and d["truth_type"] == "unknown")

    # 11. 时序衰减：freshness 单调
    sys.path.insert(0, os.path.dirname(WENGU))
    import wengu
    old_rec = {"valid_from": "2026-01-01T00:00:00+0800"}
    new_rec = {"valid_from": time.strftime("%Y-%m-%dT%H:%M:%S")}
    check("freshness decays with age",
          wengu.freshness(old_rec) < wengu.freshness(new_rec) <= 1.0)

    # 12. 相似度函数：同文 1.0，无关文低
    check("similarity identical", wengu.similarity("网关修复完成", "网关修复完成") == 1.0)
    check("similarity unrelated low",
          wengu.similarity("网关修复完成", "粤语标注产线脚手架") < 0.3)

    # 13. truth_type 覆盖 9 类中的多类
    check("truth_type rule", wengu.infer_truth_type("发布纪律：必须先自检") == "rule")
    check("truth_type risk", wengu.infer_truth_type("发现漏洞需要回滚") == "risk")
    check("truth_type unknown", wengu.infer_truth_type("hello world") == "unknown")

    # 14. 置信度边界
    g, s = wengu.grade_confidence({"type": "decision", "narrative": "x" * 600,
                                   "facts": ["a", "b", "c"], "files": ["f"],
                                   "evidence_count": 3})
    check("confidence capped at S/0.95", g == "S" and s <= 0.95)
    g, s = wengu.grade_confidence({"type": "note", "narrative": "x", "facts": [],
                                   "files": [], "evidence_count": 1})
    check("confidence floored at 0.4", s >= 0.4)

    # 15. v1.2.2 并发写安全：8 个进程同时 add，ID 唯一、行行合法（文件锁回归）
    procs = [subprocess.Popen(
        [sys.executable, WENGU, "add", "--project", P, "--type", "note",
         "--title", "并发%d" % i, "--narrative", "并发写入测试 %d 号记录" % i],
        env=dict(os.environ, HOME=home),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for i in range(8)]
    for p in procs:
        p.wait()
    recs = load(home, P)
    conc = [r for r in recs if r["title"].startswith("并发")]
    ids = [r["id"] for r in conc]
    check("concurrent adds all land", len(conc) == 8)
    check("concurrent ids unique", len(set(ids)) == len(ids))

    # 16. v1.2.2 原子重写：forget 后无 .tmp 残留、文件仍为合法 JSONL（原子替换回归）
    r = run("forget", "--project", P, "--id", "1", home=home)
    check("forget exits 0", r.returncode == 0)
    check("no tmp residue", not os.path.exists(
        os.path.join(home, ".wengu", P + ".jsonl.tmp")))
    try:
        recs = load(home, P)
        conc = [r for r in recs if r["title"].startswith("并发")]
        check("store valid after rewrite", len(conc) == 8
              and recs[0]["forgotten"] is True)
    except Exception:
        check("store valid after rewrite", False)

    # 17. v1.2.3 演化链闭包：timeline 沿 supersedes 回溯祖先、下探后代
    r = run("add", "--project", P, "--type", "decision",
            "--title", "方案甲", "--narrative", "初版方案甲：网关直连",
            home=home)
    recs = load(home, P)
    base = next(r for r in recs if r["title"] == "方案甲")
    r = run("add", "--project", P, "--type", "decision",
            "--title", "方案乙", "--narrative", "二版方案乙：改走代理",
            "--supersede", str(base["id"]), home=home)
    mid = next(r for r in load(home, P) if r["title"] == "方案乙")
    r = run("add", "--project", P, "--type", "decision",
            "--title", "方案丙", "--narrative", "三版方案丙：代理加缓存",
            "--supersede", str(mid["id"]), home=home)
    r = run("timeline", "--project", P, "--id", str(mid["id"]), home=home)
    out = r.stdout
    check("timeline exits 0", r.returncode == 0)
    check("timeline marks target", "-> #%d" % mid["id"] in out)
    check("timeline shows ancestor", "^ #%d" % base["id"] in out and "演化自" in out)
    check("timeline shows descendant", "接棒" in out and "方案丙" in out)
    r = run("timeline", "--project", P, "--id", str(mid["id"]),
            "--no-chain", home=home)
    check("no-chain disables closure", "演化自" not in r.stdout
          and "接棒" not in r.stdout)

    print("\n%d passed, %d failed" % (PASS, len(FAIL)))
    if FAIL:
        print("FAILED:", FAIL)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
