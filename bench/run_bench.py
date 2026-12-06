#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wengu 确定性评测脚手架：固定语料 + 精确断言 + 性能水位，零依赖可复现。

诚实边界：本评测度量 wengu 的确定性引擎行为（检索命中、时序遗忘、演化链
闭包、预算截断、并发与崩溃一致性、性能水位），不度量模型级语义质量。
同输入必同输出——所有断言可精确复现，性能数字受机器规格影响，报告头已记录。

用法：
  python3 bench/run_bench.py            # 跑全部六个维度，结果落 bench/results/
  python3 bench/run_bench.py --quick    # 跳过大规模性能水位（秒级速跑）
"""
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WENGU = os.path.join(ROOT, "wengu.py")
sys.path.insert(0, ROOT)
import wengu  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("%s %s%s" % ("PASS" if cond else "FAIL", name,
                       ("  <- " + detail) if (detail and not cond) else ""))


def run(*args, home):
    env = dict(os.environ, HOME=home)
    return subprocess.run([sys.executable, WENGU] + list(args),
                          capture_output=True, text=True, env=env)


def load(home, project):
    path = os.path.join(home, ".wengu", project + ".jsonl")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


# ---- 固定语料：种子 42 确定性生成，不依赖网络 ----
TOPICS = ["网关", "缓存", "队列", "索引", "事务", "鉴权", "限流", "日志",
          "配置", "调度", "存储", "监控", "告警", "部署", "回滚", "压测",
          "容灾", "迁移", "灰度", "熔断", "幂等", "分片", "副本", "一致性",
          "锁", "连接池", "序列化", "重试", "超时", "降级"]
FILLER = "系统运行记录条目，用于评测语料填充。"


def build_corpus(home, project, n_per_topic=10):
    """每主题 n_per_topic 条，共 30*n 条；同主题记录叙事含主题词。"""
    rng = random.Random(42)
    for t in TOPICS:
        for i in range(n_per_topic):
            r = run("add", "--project", project, "--type", "note",
                    "--title", "%s观察%d" % (t, i),
                    "--narrative", "%s：第%d条%s %s" % (t, i, FILLER, rng.random()),
                    home=home)
            assert r.returncode == 0, r.stderr
    return load(home, project)


# ---- 维度一：检索命中（查全 + 排序）----
def bench_retrieval(home, project, corpus):
    ok_all = True
    for t in TOPICS:
        r = run("search", "--project", project, "--query", t,
                "--limit", "10", home=home)
        lines = [l for l in r.stdout.splitlines() if l.strip()]
        hits = [l for l in lines if t in l]
        if len(hits) < min(10, 10):  # top10 应全部命中该主题
            ok_all = False
    check("retrieval top10 all on-topic (30 topics)", ok_all)
    # 查全：limit 50 时单主题 10 条全部召回
    r = run("search", "--project", project, "--query", "缓存",
            "--limit", "50", home=home)
    got = sum(1 for l in r.stdout.splitlines() if "缓存" in l)
    check("retrieval recall 10/10 for one topic", got == 10, "got %d" % got)


# ---- 维度二：时序衰减 / 过期降权 / 软遗忘 ----
def bench_decay(home):
    p = "decay"
    now = time.time()
    stamps = [("fresh", now), ("d10", now - 10 * 86400),
              ("d30", now - 30 * 86400), ("d90", now - 90 * 86400)]
    for name, ts in stamps:
        rec = {"id": 0, "type": "note", "title": name, "narrative": "衰减标记词 " + name,
               "facts": [], "files": [], "ts": wengu.now_iso(), "project": p,
               "key": "K." + name, "truth_type": "unknown", "scope": "agent",
               "valid_from": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(ts)),
               "valid_to": None, "supersedes": None, "evidence_count": 1,
               "forgotten": False, "history": []}
        rec["id"] = wengu.next_id(load(home, p))
        wengu._write(rec, p)
    # 过期记录：valid_to 已过
    rec = {"id": wengu.next_id(load(home, p)), "type": "note", "title": "expired",
           "narrative": "衰减标记词 expired", "facts": [], "files": [],
           "ts": wengu.now_iso(), "project": p, "key": "K.expired",
           "truth_type": "unknown", "scope": "agent",
           "valid_from": wengu.now_iso(),
           "valid_to": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now - 86400)),
           "supersedes": None, "evidence_count": 1, "forgotten": False, "history": []}
    wengu._write(rec, p)
    titles = {rec["title"]: rec["id"] for rec in load(home, p)}
    r = run("search", "--project", p, "--query", "衰减标记词",
            "--limit", "10", home=home)
    order = [int(l.split()[0][1:]) for l in r.stdout.splitlines() if l.strip()]
    got = [next((t for t, i in titles.items() if i == o), "?")
           for o in order]
    check("decay: fresh ranks first", got and got[0] == "fresh", str(got))
    check("decay: fresh > d10 > d30 ordering",
          got.index("fresh") < got.index("d10") < got.index("d30"), str(got))
    # 过期降权 0.3 约等于 52 天龄（0.3 = 2^(-52/30)），故断言过期记录
    # 排在半衰期内（d30 之前龄）的未过期记录之后，而非机械垫底
    check("decay: expired downweighted below d30",
          got.index("expired") > got.index("d30"), str(got))
    # 软遗忘：遗忘 fresh 后应跌出首位
    fid = titles["fresh"]
    run("forget", "--project", p, "--id", str(fid), home=home)
    r = run("search", "--project", p, "--query", "衰减标记词",
            "--limit", "10", home=home)
    order = [int(l.split()[0][1:]) for l in r.stdout.splitlines() if l.strip()]
    got2 = [next((t for t, i in titles.items() if i == o), "?")
            for o in order]
    check("forget: forgotten drops from first", got2 and got2[0] == "d10", str(got2))


# ---- 维度三：演化链闭包 ----
def bench_closure(home):
    p = "closure"
    ids = {}
    def add(name, supersede=None):
        args = ["add", "--project", p, "--type", "decision",
                "--title", "方案" + name, "--narrative", "演化链方案" + name]
        if supersede is not None:
            args += ["--supersede", str(supersede)]
        run(*args, home=home)
        ids[name] = load(home, p)[-1]["id"]
    add("甲")
    add("乙", supersede=ids["甲"])    # 乙接棒甲
    add("乙2", supersede=ids["甲"])   # 乙2 也接棒甲：分叉
    add("丙", supersede=ids["乙"])    # 丙接棒乙：跨代下探
    r = run("timeline", "--project", p, "--id", str(ids["甲"]), home=home)
    out = r.stdout
    check("closure: ancestor none for root", "演化自" not in out)
    check("closure: root sees two forks and grandchild",
          out.count("接棒") == 3, out)
    r = run("timeline", "--project", p, "--id", str(ids["乙"]), home=home)
    check("closure: mid node sees ancestor and descendant",
          "演化自" in r.stdout and "接棒" in r.stdout)


# ---- 维度四：token 预算截断 ----
def bench_budget(home, project):
    r = run("search", "--project", project, "--query", "系统运行记录",
            "--limit", "50", "--max-tokens", "60", home=home)
    lines = [l for l in r.stdout.splitlines() if l.strip()]
    used = sum(wengu.est_tokens(l) for l in lines)
    check("budget: output within token budget", used <= 60,
          "used=%d lines=%d" % (used, len(lines)))
    check("budget: truncated not empty", 0 < len(lines) < 50)


# ---- 维度五：并发与崩溃一致性 ----
def bench_concurrency(home):
    p = "conc"
    procs = [subprocess.Popen(
        [sys.executable, WENGU, "add", "--project", p, "--type", "note",
         "--title", "并发%d" % i, "--narrative", "并发评测记录 %d" % i],
        env=dict(os.environ, HOME=home),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for i in range(8)]
    for pr in procs:
        pr.wait()
    recs = [r for r in load(home, p) if r["title"].startswith("并发")]
    ids = [r["id"] for r in recs]
    check("concurrency: 8/8 land, ids unique",
          len(recs) == 8 and len(set(ids)) == 8)
    # 崩溃一致性：残留 .tmp 垃圾后重写，库仍合法且 .tmp 被原子替换
    path = os.path.join(home, ".wengu", p + ".jsonl")
    with open(path + ".tmp", "w") as f:
        f.write("GARBAGE from simulated crash\n")
    target = recs[0]["id"]
    r = run("forget", "--project", p, "--id", str(target), home=home)
    ok = r.returncode == 0
    try:
        after = load(home, p)
        ok = ok and len(after) == len(load(home, p)) and not any(
            r["id"] == target and not r["forgotten"] for r in after)
    except Exception:
        ok = False
    check("crash: store valid, tmp atomically replaced", ok)
    check("crash: no tmp residue", not os.path.exists(path + ".tmp"))


# ---- 维度六：性能水位 ----
def bench_perf(home, quick):
    out = {}
    # 写入水位：直接调 _write 写 1000 条
    p = "perf"
    recs = []
    for i in range(1000):
        recs.append({"id": i + 1, "type": "note", "title": "性能%d" % i,
                     "narrative": "性能语料条目 %d %s" % (i, FILLER),
                     "facts": [], "files": [], "ts": wengu.now_iso(),
                     "project": p, "key": "K.%d" % i, "truth_type": "unknown",
                     "scope": "agent", "valid_from": wengu.now_iso(),
                     "valid_to": None, "supersedes": None,
                     "evidence_count": 1, "forgotten": False, "history": []})
    t0 = time.perf_counter()
    for rec in recs:
        wengu._write(rec, p)
    out["write_1000_s"] = round(time.perf_counter() - t0, 4)
    # 检索水位：1 万条语料上 load_all + 评分检索
    big = os.path.join(home, ".wengu", "big.jsonl")
    with open(big, "w", encoding="utf-8") as f:
        for i in range(10000):
            f.write(json.dumps(recs[i % 1000] | {"id": i + 1,
                     "narrative": "大规模语料 %d" % i}, ensure_ascii=False) + "\n")
    t0 = time.perf_counter()
    records = wengu.load_all("big")
    load_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    terms = ["大规模", "语料"]
    scored = [(wengu.effective_score(r, wengu._score(r, terms)), r)
              for r in records]
    hits = sorted((s for s, _ in scored if s > 0), reverse=True)[:10]
    search_s = time.perf_counter() - t0
    out["load_10k_s"] = round(load_s, 4)
    out["search_10k_s"] = round(search_s, 4)
    out["search_10k_hits"] = len(hits)
    if not quick:
        # 10 万条加载水位（只测 load，不测评分）
        with open(os.path.join(home, ".wengu", "huge.jsonl"), "w",
                  encoding="utf-8") as f:
            line = json.dumps(recs[0], ensure_ascii=False) + "\n"
            f.write(line * 100000)
        t0 = time.perf_counter()
        wengu.load_all("huge")
        out["load_100k_s"] = round(time.perf_counter() - t0, 4)
    for k, v in out.items():
        print("  perf %s = %s" % (k, v))
    return out


def main():
    quick = "--quick" in sys.argv
    home = tempfile.mkdtemp(prefix="wengu_bench_")
    # 直连内核调用（_write/load_all 等）也必须落在隔离 HOME 里
    wengu.STORE = os.path.join(home, ".wengu")
    try:
        t0 = time.perf_counter()
        corpus = build_corpus(home, "main")
        n = len(corpus)
        print("corpus: %d records (seed=42, 30 topics x %d)"
              % (n, n // len(TOPICS)))
        bench_retrieval(home, "main", corpus)
        bench_decay(home)
        bench_closure(home)
        bench_budget(home, "main")
        bench_concurrency(home)
        perf = bench_perf(home, quick)
        elapsed = round(time.perf_counter() - t0, 2)

        import platform
        result = {
            "wengu_version": "1.2.3",
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "elapsed_s": elapsed,
            "passed": len(PASS), "failed": len(FAIL),
            "failed_names": FAIL,
            "checks": PASS + ["FAIL:" + f for f in FAIL],
            "perf": perf,
            "honest_boundary": "确定性引擎行为评测，非模型级语义质量；"
                               "性能数字受机器规格影响，对比需同机。",
        }
        results_dir = os.path.join(HERE, "results")
        os.makedirs(results_dir, exist_ok=True)
        out_path = os.path.join(results_dir, "1.2.3.json")
        prev = None
        if os.path.exists(out_path):
            with open(out_path, encoding="utf-8") as f:
                prev = json.load(f)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print("\n%d passed, %d failed (%.1fs) -> %s"
              % (len(PASS), len(FAIL), elapsed, out_path))
        if prev:
            print("prev run: %d passed / %d failed, perf=%s"
                  % (prev["passed"], prev["failed"], prev.get("perf")))
        return 1 if FAIL else 0
    finally:
        shutil.rmtree(home, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
