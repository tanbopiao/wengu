#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
wengu 温故 —— Agent 跨会话持久记忆（纯标准库单文件）

铭文：温故而知新，可以为师矣（《论语·为政》）
上游：thedotmack/claude-mem（Apache-2.0）。独立重写，无代码血缘。
取舍：只保留核心三步——观察沉淀、索引注入、三层渐进检索（索引→时间线→全文）。
外围全砍：Node/Bun 运行时、Express 服务、React 界面、Chroma 向量库、遥测、云同步。

v1.1.0 并入记忆网关算子包（12 项纯标准库算子，边界方案稿 v0.1）：
  自动置信度+证据计数 / append 追加 / 相似检测(规则版) / key 自动生成 /
  truth_type 推断(9类) / scope 四层 / 有效期窗口(过期降权70%) /
  supersedes 演化追溯 / token 预算召回 / 三维打分(规则版) /
  时序指数衰减 / 软遗忘。
诚实边界：打分与相似度是规则近似非模型级；语义检索留接口不伪造；
  HMAC 服务路由/联邦读取/投影契约不在包内（轻量化铁律：不新增服务进程）。

用法：
  wengu.py add --project P --type decision --title T --narrative N [--fact F]... [--file PATH]...
              [--scope SCOPE] [--valid-to ISO] [--key KEY] [--append KEY]
  wengu.py index --project P [--limit 50]              # 会话启动注入的紧凑索引（三维≥0.75强制保留）
  wengu.py search --project P --query Q [--limit 10] [--max-tokens N]  # 关键词检索+预算截断
  wengu.py timeline --project P --id ID [--around 3] [--no-chain]
                                                       # 第二层：时间上下文 + supersedes 演化链闭包（^祖先 v后代）
  wengu.py get --project P --id 1 --id 2 ...           # 第三层：全文详情
  wengu.py summary --project P --text S                # 会话结束摘要（Stop 等价物）
  wengu.py forget --project P --id ID                  # 软遗忘：降权不硬删，保留审计溯源
  wengu.py stats --project P

存储：~/.wengu/<project>.jsonl，每行一条观察记录，纯文本可读可迁移。

v1.2.2 存储安全加固：
  文件锁（fcntl.flock，非 POSIX 平台退化为无锁）串行化全部写操作，
  消除并发写撞 ID / 交错写坏行；整文件重写改为临时文件 + fsync + os.replace
  原子替换，中途崩溃不再损库。
"""
import argparse
import contextlib
import hashlib
import json
import math
import os
import re
import sys
import time

__version__ = "1.2.5"

try:
    import fcntl
except ImportError:  # 非 POSIX（如 Windows）：退化为无锁，单进程场景仍安全
    fcntl = None

STORE = os.path.join(os.path.expanduser("~"), ".wengu")
TYPES = ("decision", "bugfix", "feature", "refactor", "note", "summary")
TRUTH_TYPES = ("meta_law", "rule", "config", "decision", "data",
               "creative", "risk", "protocol", "unknown")
SCOPES = ("org", "session", "agent", "user")

# ---- 记忆网关算子参数（边界方案稿 v0.1 第一圈）----
CONF_MIN, CONF_MAX = 0.4, 0.95          # 置信度区间
MERGE_LINE = 0.92                        # 相似度合并线（对齐 MEMORY-MERGE-CONFLICT）
EXPIRE_DOWNWEIGHT = 0.3                  # 过期降权 70%（对齐记忆网关 v2.0-lite ⑩）
FORGET_DOWNWEIGHT = 0.3                  # 软遗忘降权（对齐 MEMORY-SOFT-FORGET）
HALF_LIFE_DAYS = 30.0                    # 时序衰减半衰期（对齐 MEMORY-TIME-DECAY）
PREF_W, ASSOC_W, TIME_W = 0.40, 0.35, 0.25   # 三维权重（对齐 MEMORY-SCORING-3D）
FORCE_KEEP = 0.75                        # 三维 ≥0.75 强制保留
TYPE_PREF = {"decision": 0.9, "bugfix": 0.8, "feature": 0.7,
             "refactor": 0.6, "summary": 0.5, "note": 0.4}
_TRUTH_KEYWORDS = (
    ("meta_law", ("公理", "铁律", "元规则", "最高", "治理规则", "meta")),
    ("rule", ("规则", "规范", "流程", "sop", "纪律", "约定")),
    ("config", ("配置", "参数", "开关", "环境变量", "端口", "路径")),
    ("risk", ("风险", "事故", "漏洞", "回滚", "熔断", "降级")),
    ("protocol", ("协议", "握手", "鉴权", "签名", "token", "凭据")),
    ("decision", ("拍板", "决定", "决策", "裁定", "选型")),
    ("data", ("数据", "条目", "账本", "统计", "指标", "记录")),
    ("creative", ("文案", "脚本", "设计", "创意", "命名")),
)


def store_path(project):
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", project)
    return os.path.join(STORE, safe + ".jsonl")


def _defaults(rec):
    """旧记录缺字段补默认值，向后兼容，不迁移文件。"""
    rec.setdefault("key", None)
    rec.setdefault("truth_type", "unknown")
    rec.setdefault("scope", "agent")
    rec.setdefault("confidence", None)
    rec.setdefault("conf_score", None)
    rec.setdefault("evidence_count", 1)
    rec.setdefault("valid_from", rec.get("ts"))
    rec.setdefault("valid_to", None)
    rec.setdefault("supersedes", None)
    rec.setdefault("forgotten", False)
    rec.setdefault("history", [])
    return rec


def load_all(project):
    path = store_path(project)
    if not os.path.exists(path):
        return []
    out = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(_defaults(json.loads(line)))
                except json.JSONDecodeError:
                    continue
    return out


def next_id(records):
    return (max((r["id"] for r in records), default=0)) + 1


def est_tokens(text):
    # 粗估：中文按 1 字 1 token，英文按 4 字符 1 token
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    return cjk + max(0, (len(text) - cjk) // 4)


def index_row(r):
    conf = (" conf=%s" % r["confidence"]) if r.get("confidence") else ""
    ev = (" ev=%d" % r["evidence_count"]) if r["evidence_count"] > 1 else ""
    sup = (" supersedes=#%d" % r["supersedes"]) if r.get("supersedes") is not None else ""
    fg = " [forgotten]" if r.get("forgotten") else ""
    return "#%d [%s/%s] %s%s%s%s (~%dtok)" % (
        r["id"], r["type"], r["truth_type"], r["title"], conf, ev, sup + fg,
        est_tokens(r["narrative"]))


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _parse_ts(ts):
    try:
        return time.mktime(time.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S"))
    except (ValueError, TypeError):
        return None


def _age_days(rec, now=None):
    t = _parse_ts(rec.get("valid_from") or rec.get("ts"))
    if t is None:
        return 0.0
    now = now if now is not None else time.time()
    return max(0.0, (now - t) / 86400.0)


# ---- 算子：相似度（规则版，词重合 Jaccard）----
def _words(text):
    text = (text or "").lower()
    words = set(re.findall(r"[a-z0-9_]+", text))
    cjk = re.findall(r"[\u4e00-\u9fff]", text)
    words.update(a + b for a, b in zip(cjk, cjk[1:]))  # 中文二元组
    return words


def similarity(a, b):
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return 0.0
    inter = len(wa & wb)
    return inter / (len(wa) + len(wb) - inter) if (len(wa) + len(wb) - inter) else 0.0


# ---- 算子：truth_type 自动推断（9 类关键词规则）----
def infer_truth_type(text):
    low = (text or "").lower()
    best, hits = "unknown", 0
    for tt, kws in _TRUTH_KEYWORDS:
        n = sum(1 for k in kws if k in low)
        if n > hits:
            best, hits = tt, n
    return best


# ---- 算子：key 自动生成 ----
def auto_key(narrative, seq):
    h = hashlib.sha256((narrative or "").encode("utf-8")).hexdigest()[:8]
    return "AUTO.%s.%d.%s" % (time.strftime("%Y%m%d%H%M%S"), seq, h)


# ---- 算子：自动置信度 S/A/B/C（0.4–0.95）----
def grade_confidence(rec):
    score = TYPE_PREF.get(rec["type"], 0.5)
    n = len(rec.get("narrative") or "")
    if n > 200:
        score += 0.05
    if n > 500:
        score += 0.05
    score += min(0.1, 0.02 * len(rec.get("facts") or []))
    if rec.get("files"):
        score += 0.05
    if rec.get("evidence_count", 1) > 1:
        score += min(0.1, 0.02 * (rec["evidence_count"] - 1))
    score = max(CONF_MIN, min(CONF_MAX, score))
    grade = "S" if score >= 0.85 else "A" if score >= 0.7 else "B" if score >= 0.55 else "C"
    return grade, round(score, 2)


# ---- 算子：有效期窗口 ----
def is_expired(rec, now=None):
    vt = rec.get("valid_to")
    if not vt:
        return False
    t = _parse_ts(vt)
    if t is None:
        return False
    now = now if now is not None else time.time()
    return now > t


# ---- 算子：时序指数衰减 freshness = 2^(-age/30d) ----
def freshness(rec, now=None):
    return math.pow(2.0, -_age_days(rec, now) / HALF_LIFE_DAYS)


# ---- 算子：三维打分（规则版：偏好+关联+时效）----
def score3d(rec, now=None):
    pref = TYPE_PREF.get(rec["type"], 0.5)
    assoc = min(1.0, 0.5 + 0.1 * max(0, rec["evidence_count"] - 1))  # 证据越多关联越强
    timeliness = freshness(rec, now)
    return round(PREF_W * pref + ASSOC_W * assoc + TIME_W * timeliness, 3)


def effective_score(rec, base, now=None):
    """检索排序分：基础分 × 衰减 ×（过期降权）×（软遗忘降权）。"""
    s = base * freshness(rec, now)
    if is_expired(rec, now):
        s *= EXPIRE_DOWNWEIGHT
    if rec.get("forgotten"):
        s *= FORGET_DOWNWEIGHT
    return s


@contextlib.contextmanager
def _store_lock(project):
    """写操作互斥锁：fcntl.flock 独占锁，进程退出/文件关闭自动释放。"""
    os.makedirs(STORE, exist_ok=True)
    lock_path = store_path(project) + ".lock"
    f = open(lock_path, "a")
    try:
        if fcntl is not None:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        f.close()


def _write(rec, project):
    os.makedirs(STORE, exist_ok=True)
    with open(store_path(project), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())


def _find_similar(records, narrative, exclude_id=None):
    best, best_sim = None, 0.0
    for r in records:
        if exclude_id is not None and r["id"] == exclude_id:
            continue
        if r.get("forgotten"):
            continue
        s = similarity(narrative, r["narrative"])
        if s > best_sim:
            best, best_sim = r, s
    return best, best_sim


def cmd_add(args):
    with _store_lock(args.project):
        return _cmd_add_locked(args)


def _cmd_add_locked(args):
    records = load_all(args.project)

    # append 追加模式：同 key 追加证据，保留历史轨迹而非覆盖
    if args.append:
        target = next((r for r in records if r.get("key") == args.append), None)
        if not target:
            print("not found: key=%s" % args.append, file=sys.stderr)
            return 1
        target.setdefault("history", []).append({
            "ts": now_iso(), "narrative": args.narrative,
            "facts": args.fact or [], "files": args.file or []})
        target["narrative"] = target["narrative"] + "\n" + args.narrative
        target["facts"] = (target.get("facts") or []) + (args.fact or [])
        target["files"] = (target.get("files") or []) + (args.file or [])
        target["evidence_count"] = target.get("evidence_count", 1) + 1
        target["confidence"], target["conf_score"] = grade_confidence(target)
        _rewrite_all(args.project, records)
        print(index_row(target))
        return 0

    rec = {
        "id": next_id(records),
        "type": args.type,
        "title": args.title,
        "narrative": args.narrative,
        "facts": args.fact or [],
        "files": args.file or [],
        "ts": now_iso(),
        "project": args.project,
        "key": args.key or auto_key(args.narrative, next_id(records)),
        "truth_type": infer_truth_type(args.title + " " + args.narrative),
        "scope": args.scope,
        "valid_from": now_iso(),
        "valid_to": args.valid_to,
        "supersedes": args.supersede,
        "evidence_count": 1,
        "forgotten": False,
        "history": [],
    }
    rec["confidence"], rec["conf_score"] = grade_confidence(rec)

    # 相似检测：≥合并线提示追加；相似但不同 → 新记录标记 supersedes（冲突保留双版本）
    old, sim = _find_similar(records, args.narrative)
    if old is not None and sim >= MERGE_LINE:
        if sim >= 0.999 and not args.supersede:
            print("duplicate of #%d (sim=%.3f), use --append %s to add evidence"
                  % (old["id"], sim, old.get("key")), file=sys.stderr)
            return 1
        if rec["supersedes"] is None:
            rec["supersedes"] = old["id"]
            print("similar to #%d (sim=%.3f >= %.2f): marked supersedes, both kept"
                  % (old["id"], sim, MERGE_LINE), file=sys.stderr)

    _write(rec, args.project)
    print(index_row(rec))
    return 0


def _rewrite_all(project, records):
    """原子重写：先写临时文件并落盘，再 os.replace 原子替换，中途崩溃不损库。"""
    os.makedirs(STORE, exist_ok=True)
    path = store_path(project)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def cmd_index(args):
    records = load_all(args.project)
    now = time.time()
    tail = records[-args.limit:]
    # 三维打分 ≥0.75 强制保留（对齐 MEMORY-SCORING-3D）
    forced = [r for r in records if r not in tail and score3d(r, now) >= FORCE_KEEP]
    for r in forced + tail:
        print(index_row(r))
    return 0


def _score(record, terms):
    hay = " ".join([record["title"], record["narrative"],
                    " ".join(record["facts"]), " ".join(record["files"])]).lower()
    return sum(hay.count(t) for t in terms)


def cmd_search(args):
    terms = [t for t in re.split(r"\s+", args.query.strip().lower()) if t]
    if not terms:
        return 0
    records = load_all(args.project)
    now = time.time()
    scored = [(effective_score(r, _score(r, terms), now), r) for r in records]
    hits = [(s, r) for s, r in scored if s > 0]
    hits.sort(key=lambda p: (-p[0], p[1]["id"]))
    used = 0
    printed = 0
    for s, r in hits:
        if printed >= args.limit:
            break
        if args.max_tokens is not None:
            cost = est_tokens(index_row(r))
            if used + cost > args.max_tokens:
                break
            used += cost
        print(index_row(r))
        printed += 1
    return 0


def _supersedes_closure(records, target_id):
    """沿 supersedes 链补全演化上下文：祖先链（演化自谁）与后代（被谁接棒）。"""
    by_id = {r["id"]: r for r in records}
    # 祖先链：target -> supersedes -> ...（防环）
    ancestors, seen_a, cur = [], set(), by_id.get(target_id)
    while cur is not None and cur.get("supersedes") is not None:
        sid = cur["supersedes"]
        if sid in seen_a:
            break
        seen_a.add(sid)
        anc = by_id.get(sid)
        if anc is None:
            break
        ancestors.append(anc)
        cur = anc
    # 后代：supersedes 指向链内节点的所有记录（含传递，防环）
    descendants, seen_d = [], {target_id}
    frontier = [target_id]
    while frontier:
        fid = frontier.pop(0)
        for r in records:
            if r.get("supersedes") == fid and r["id"] not in seen_d:
                seen_d.add(r["id"])
                descendants.append(r)
                frontier.append(r["id"])
    return ancestors, descendants


def cmd_timeline(args):
    records = load_all(args.project)
    ids = [r["id"] for r in records]
    if args.id not in ids:
        print("not found: #%d" % args.id, file=sys.stderr)
        return 1
    pos = ids.index(args.id)
    lo = max(0, pos - args.around)
    hi = min(len(records), pos + args.around + 1)
    for r in records[lo:hi]:
        mark = " ->" if r["id"] == args.id else "   "
        print("%s #%d %s [%s] %s" % (mark, r["id"], r["ts"], r["type"], r["title"]))
    # v1.2.3 演化链补全：沿 supersedes 回溯祖先、下探后代，闭包呈现
    if getattr(args, "chain", True):
        ancestors, descendants = _supersedes_closure(records, args.id)
        for r in ancestors:
            print("  ^ #%d %s [%s] %s（演化自）" % (r["id"], r["ts"], r["type"], r["title"]))
        for r in descendants:
            print("  v #%d %s [%s] %s（接棒）" % (r["id"], r["ts"], r["type"], r["title"]))
    return 0


def cmd_get(args):
    records = load_all(args.project)
    by_id = {r["id"]: r for r in records}
    for i in args.id:
        r = by_id.get(i)
        if not r:
            print("not found: #%d" % i, file=sys.stderr)
            continue
        print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0


def cmd_summary(args):
    with _store_lock(args.project):
        rec = {
        "id": 0,
        "type": "summary",
        "title": (args.text[:40] + "…") if len(args.text) > 40 else args.text,
        "narrative": args.text,
        "facts": [],
        "files": [],
        "ts": now_iso(),
        "project": args.project,
        "key": auto_key(args.text, 0),
        "truth_type": infer_truth_type(args.text),
        "scope": "session",
        "valid_from": now_iso(),
        "valid_to": None,
        "supersedes": None,
        "evidence_count": 1,
        "forgotten": False,
        "history": [],
    }
    records = load_all(args.project)
    rec["id"] = next_id(records)
    rec["key"] = auto_key(args.text, rec["id"])
    rec["confidence"], rec["conf_score"] = grade_confidence(rec)
    _write(rec, args.project)
    print(index_row(rec))
    return 0


def cmd_forget(args):
    with _store_lock(args.project):
        records = load_all(args.project)
        target = next((r for r in records if r["id"] == args.id), None)
        if not target:
            print("not found: #%d" % args.id, file=sys.stderr)
            return 1
        target["forgotten"] = True   # 软遗忘：不硬删，降检索优先级，保留审计溯源
        _rewrite_all(args.project, records)
        print(index_row(target))
        return 0


def cmd_stats(args):
    records = load_all(args.project)
    by_type, by_scope, by_conf = {}, {}, {}
    forgotten = superseded = expired = 0
    now = time.time()
    for r in records:
        by_type[r["type"]] = by_type.get(r["type"], 0) + 1
        by_scope[r["scope"]] = by_scope.get(r["scope"], 0) + 1
        if r.get("confidence"):
            by_conf[r["confidence"]] = by_conf.get(r["confidence"], 0) + 1
        if r.get("forgotten"):
            forgotten += 1
        if r.get("supersedes") is not None:
            superseded += 1
        if is_expired(r, now):
            expired += 1
    print("project=%s records=%d forgotten=%d superseded=%d expired=%d"
          % (args.project, len(records), forgotten, superseded, expired))
    print("types=%s" % json.dumps(by_type, ensure_ascii=False))
    print("scopes=%s confidences=%s" % (json.dumps(by_scope, ensure_ascii=False),
                                        json.dumps(by_conf, ensure_ascii=False)))
    return 0


def main():
    p = argparse.ArgumentParser(prog="wengu", description="温故：Agent 跨会话持久记忆")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add")
    a.add_argument("--project", required=True)
    a.add_argument("--type", choices=TYPES, default="note")
    a.add_argument("--title", required=True)
    a.add_argument("--narrative", required=True)
    a.add_argument("--fact", action="append")
    a.add_argument("--file", action="append")
    a.add_argument("--scope", choices=SCOPES, default="agent")
    a.add_argument("--valid-to", default=None, help="有效期止（ISO 时刻），过期查询自动降权70%%")
    a.add_argument("--key", default=None, help="显式指定 key；缺省自动生成 AUTO.时间戳.序号.哈希")
    a.add_argument("--append", metavar="KEY", default=None,
                   help="追加模式：向指定 key 追加证据，保留历史轨迹")
    a.add_argument("--supersede", type=int, default=None, help="显式标记演化自某条记录")
    a.set_defaults(func=cmd_add)

    i = sub.add_parser("index")
    i.add_argument("--project", required=True)
    i.add_argument("--limit", type=int, default=50)
    i.set_defaults(func=cmd_index)

    s = sub.add_parser("search")
    s.add_argument("--project", required=True)
    s.add_argument("--query", required=True)
    s.add_argument("--limit", type=int, default=10)
    s.add_argument("--max-tokens", type=int, default=None,
                   help="token 预算截断（对齐 /api/recall 语义）")
    s.set_defaults(func=cmd_search)

    t = sub.add_parser("timeline")
    t.add_argument("--project", required=True)
    t.add_argument("--id", type=int, required=True)
    t.add_argument("--around", type=int, default=3)
    t.add_argument("--no-chain", dest="chain", action="store_false",
                   help="关闭 supersedes 演化链补全（默认开启）")
    t.set_defaults(func=cmd_timeline)

    g = sub.add_parser("get")
    g.add_argument("--project", required=True)
    g.add_argument("--id", type=int, action="append", required=True)
    g.set_defaults(func=cmd_get)

    su = sub.add_parser("summary")
    su.add_argument("--project", required=True)
    su.add_argument("--text", required=True)
    su.set_defaults(func=cmd_summary)

    fo = sub.add_parser("forget")
    fo.add_argument("--project", required=True)
    fo.add_argument("--id", type=int, required=True)
    fo.set_defaults(func=cmd_forget)

    st = sub.add_parser("stats")
    st.add_argument("--project", required=True)
    st.set_defaults(func=cmd_stats)

    args = p.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
