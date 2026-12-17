[![PyPI](https://img.shields.io/pypi/v/wengu)](https://pypi.org/project/wengu/)
[![Listed on mcpservers.org](https://mcpservers.org/badge.svg)](https://mcpservers.org/servers/tanbopiao/wengu)

> 保存网络锚点：[github.com/tanbopiao](https://github.com/tanbopiao)（网络枢纽）· [huodouai.com](https://huodouai.com)（维护者站点）· 对齐收编网络装修标准
<!-- mcp-name: io.github.tanbopiao/wengu -->

# wengu 温故

[中文](README.md) | English

Cross-session persistent memory for AI agents — pure-stdlib, single-file Python, zero dependencies.

> 温故而知新，可以为师矣 ——《论语·为政》

Agent 跨会话持久记忆，纯标准库单文件 Python，零依赖。

Agent 每次新会话都从零开始：重读同样的文件、重问同样的问题、重踩已经一起修过的坑。wengu 把「观察沉淀 → 索引注入 → 按需取详」这三步提炼成一个单文件工具，让下一个会话从上一个会话结束的地方开始。


## Agent 一键接入

给智能体/Agent 用的最短路径：

```bash
# 1. 安装
pip install wengu

# 2. 注册 MCP（Claude Code 一行；其他客户端见 docs/agent-setup.md）
claude mcp add wengu -- python3 -m mcp_server
# 3. 验证（从源码克隆本仓后）
# 见 README 快速开始
```

完整自装手册（环境确认 → 安装 → 接入方式 → 验证 → 常见问题）见 **[docs/agent-setup.md](docs/agent-setup.md)**。
## 名字出处

「温故而知新，可以为师矣」出自《论语·为政》。旧会话沉淀为「故」，新会话注入为「新」——温故知新正是这套东西的工作方式。

## 用法

```bash
# 沉淀一条观察（决策/修复/功能/笔记）
wengu.py add --project myproj --type decision --title "网关改用 FastMCP" \
  --narrative "官方 SDK 无 MCPServer 类，改 FastMCP 构造函数传参" \
  --fact "SDK 1.30.0 无该类" --file kernel_mcp_server.py

# 会话结束沉淀摘要（Stop 等价物）
wengu.py summary --project myproj --text "完成两处网关修复并握手验证"

# 新会话启动：注入紧凑索引（每条约 10-20 token）
wengu.py index --project myproj --limit 50

# 三层渐进检索
wengu.py search  --project myproj --query "网关 修复"   # 第一层：关键词索引
wengu.py timeline --project myproj --id 2               # 第二层：时间上下文
wengu.py get --project myproj --id 1 --id 2             # 第三层：全文详情

# 统计
wengu.py stats --project myproj
```

存储为 `~/.wengu/<project>.jsonl`，每行一条观察记录，纯文本、可读、可迁移——复制文件即完成备份与迁移。

### MCP 服务（pip 安装后）

pip 安装后直接运行 `wengu-mcp`（stdio JSON-RPC 2.0），或在 MCP 客户端里配置：

```json
{
  "mcpServers": {
    "wengu": {
      "command": "uvx",
      "args": ["--from", "wengu", "wengu-mcp"]
    }
  }
}
```

工具与 CLI 子命令一一对应：`wengu_add` / `wengu_summary` / `wengu_index` / `wengu_search` / `wengu_timeline` / `wengu_get` / `wengu_forget` / `wengu_stats`。

## 与上游的取舍

上游 [thedotmack/claude-mem](https://github.com/thedotmack/claude-mem)（Apache-2.0，约 11 万星）是完整的记忆系统：Node.js + Bun 运行时、Express worker 服务、React 界面、SQLite + Chroma 向量库、19 个宿主适配器、遥测与云同步。

wengu 只提炼核心三步，外围全砍：

| 维度 | claude-mem | wengu |
| --- | --- | --- |
| 运行时 | Node.js 20+ / Bun | Python 3 标准库，零依赖 |
| 组件 | worker + Express + React + SQLite + Chroma | 单文件 ~220 行 |
| 检索 | 全文 + 向量语义 | 关键词打分 + 三层渐进 |
| 资源占用 | 完整形态数百 MB 级 | 实测峰值 12.5 MB |
| 遥测 | PostHog 默认开启 | 无 |
| 存储 | SQLite + Chroma 二进制 | JSONL 纯文本 |

## 如实边界

- 关键词检索不是语义检索：同义改写查不到，需命中字面词。
- 观察压缩（observer）需外部模型完成，wengu 只负责存取与检索，不生成内容。
- 无 Web 界面、无云同步、无多宿主适配——单机单用户场景。

## 复刻哲学

功能可以复刻、架构可以复刻、逻辑可以复刻——代码算子由自己生成完善，达到同样的功能与能力，而资源占用降低一个数量级。

## 致谢

本项目为独立重写，与上游无代码血缘。核心场景与三层渐进检索的思路启发自 [thedotmack/claude-mem](https://github.com/thedotmack/claude-mem)（Apache-2.0），感谢上游项目的开源贡献。

## 许可证

Dual-licensed: AGPL-3.0 (default) or a commercial license for closed-source use — see [DUAL-LICENSE.md](DUAL-LICENSE.md).

## v1.1.0 记忆网关算子包

v1.1.0 在核心三步之上并入记忆网关算子（12 项，纯标准库，边界方案稿 v0.1）：

| 算子 | 说明 | 命令 |
| --- | --- | --- |
| 自动置信度＋证据计数 | S/A/B/C 四级（0.4–0.95），写入自动打分 | `add` 自动 |
| append 追加模式 | 同 key 追加证据，保留历史轨迹 | `add --append KEY` |
| 相似检测（规则版） | 词重合 Jaccard，≥0.92 提示追加；相似不同标记 supersedes，冲突保留双版本 | `add` 自动 |
| key 自动生成 | `AUTO.时间戳.序号.哈希` | `add` 自动 |
| truth_type 推断 | 关键词规则分 9 类（meta_law/rule/config/decision/data/creative/risk/protocol/unknown） | `add` 自动 |
| scope 四层分层 | org/session/agent/user，查询可按层过滤 | `add --scope` |
| 有效期窗口 | `--valid-to` 过期查询自动降权 70%，不删除 | `add --valid-to` |
| supersedes 演化追溯 | 新旧规则关系自动记录 | `add` 自动 / `--supersede` |
| token 预算召回 | 关键词匹配＋预算截断 | `search --max-tokens` |
| 三维打分（规则版） | 偏好 0.40＋关联 0.35＋时效 0.25，≥0.75 索引强制保留 | `index` 自动 |
| 时序指数衰减 | freshness = 2^(−age/30d)，检索排序乘入 | `search` 自动 |
| 软遗忘 | 不硬删，降检索优先级，保留审计溯源 | `forget --id` |

诚实边界：打分与相似度是规则近似非模型级；语义检索留接口不伪造；HMAC 服务路由、五域联邦读取、云端投影契约不在包内（轻量化铁律：不新增服务进程）。

## 官方发布页

- [智能体记忆系统轻量化升级白皮书（记忆网关 v2.0-lite）](https://www.huodouai.com/whitepaper/memory-gateway-upgrade.html)
- [联邦记忆网关技术白皮书 V1.0](https://www.huodouai.com/whitepaper/federated-memory-gateway-v1.0.html)
- [HyMemory2.0 × SFMP 联邦记忆池轻量融合方案](https://www.huodouai.com/whitepaper/hy-memory-sfmp-light-fusion-20261019.html)
- [IMA 知识库云记忆持久层集成方案](https://www.huodouai.com/whitepaper/ima-memory-layer.html)

## MCP Client Configuration

Published on PyPI as `wengu` (install from official PyPI index). For MCP clients (Cline, Cherry Studio, Cursor, etc.):

```json
{
  "mcpServers": {
    "wengu": {
      "command": "uvx",
      "args": ["--from", "wengu", "wengu-mcp"]
    }
  }
}
```

<!-- ECOSYSTEM:START -->
---
**生态导航**：本作品属于 [元枢工具货架](https://github.com/tanbopiao)（32 件 MCP，自动聚合）。
同门：[tanze](https://github.com/tanbopiao/tanze)（深研） · [pialuo](https://github.com/tanbopiao/pialuo)（网页提取） · [jiwei](https://github.com/tanbopiao/jiwei)（像素特效） · [constraint-runtime](https://github.com/tanbopiao/constraint-runtime)（约束治理） · [agent-eval-engine](https://github.com/tanbopiao/agent-eval-engine)（可验证评测） · [全部作品](https://github.com/tanbopiao)
<!-- ECOSYSTEM:END -->


<!-- STAR:START -->
---
💡 如果 wengu 帮你省掉了每次会话重复交代上下文的时间，欢迎给仓库点个 ⭐，让更多开发者找到它。
<!-- STAR:END -->

<!-- PORTAL:START (auto portal links, do not remove) -->

---

<p align="center">🧩 <a href="https://www.modelscope.cn/profile/zongyuanroot">魔搭 · ModelScope 作品页</a></p>
<!-- PORTAL:END -->


## Contact / 联系

- Email: [195162494@qq.com](mailto:195162494@qq.com)
- Website / 官网: [huodouai.com](https://www.huodouai.com)


## FAQ

**What is wengu?**
wengu 温故 (wengu) — Cross-session persistent memory for AI agents — pure-stdlib, single-file Python, zero dependencies.. It is an original work of the tanbopiao preservation network, aligned with the network's curation standard and actively maintained.

**Who maintains this repository?**
The [tanbopiao preservation network](https://github.com/tanbopiao) — maintainer site: [huodouai.com](https://huodouai.com).

**Is this part of a larger network?**
Yes. It belongs to the [tanbopiao preservation network](https://github.com/tanbopiao), whose curation standard this repository follows; see [huodouai.com](https://huodouai.com) for the maintainer site.
