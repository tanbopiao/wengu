[![PyPI](https://img.shields.io/pypi/v/wengu)](https://pypi.org/project/wengu/)
[![Listed on mcpservers.org](https://mcpservers.org/badge.svg)](https://mcpservers.org/servers/tanbopiao/wengu)

<!-- mcp-name: io.github.tanbopiao/wengu -->

# wengu (温故)

[中文](README.md) | English

Cross-session persistent memory for AI agents — pure-stdlib, single-file Python, zero dependencies.

> "温故而知新，可以为师矣" — reviewing the old to learn the new (The Analects, Wei Zheng)

Persistent memory for agents across sessions, pure-stdlib single-file Python, zero dependencies.

Every new agent session starts from zero: re-reading the same files, re-asking the same questions, re-tripping over bugs you already fixed together. wengu distills the three steps — "capture observations → inject compact index → fetch details on demand" — into a single-file tool, so the next session picks up where the last one ended.

## Name origin

The name comes from The Analects (Wei Zheng): "reviewing the old to learn the new." Old sessions settle into the "old"; new sessions are injected with the "new" — review-and-learn is exactly how this tool works.

## Usage

```bash
# Capture an observation (decision / fix / feature / note)
wengu.py add --project myproj --type decision --title "网关改用 FastMCP" \
  --narrative "官方 SDK 无 MCPServer 类，改 FastMCP 构造函数传参" \
  --fact "SDK 1.30.0 无该类" --file kernel_mcp_server.py

# Capture a session-end summary (Stop equivalent)
wengu.py summary --project myproj --text "完成两处网关修复并握手验证"

# New session start: inject the compact index (~10-20 tokens per entry)
wengu.py index --project myproj --limit 50

# Three-layer progressive retrieval
wengu.py search  --project myproj --query "网关 修复"   # Layer 1: keyword index
wengu.py timeline --project myproj --id 2               # Layer 2: timeline context
wengu.py get --project myproj --id 1 --id 2             # Layer 3: full details

# Stats
wengu.py stats --project myproj
```

Storage is `~/.wengu/<project>.jsonl`, one observation per line — plain text, readable, portable. Copying the file is the whole backup and migration story.

## Trade-offs vs. upstream

Upstream [thedotmack/claude-mem](https://github.com/thedotmack/claude-mem) (Apache-2.0) is a complete memory system: Node.js + Bun runtime, Express worker service, React UI, SQLite + Chroma vector store, 19 host adapters, telemetry and cloud sync.

wengu keeps only the core three steps and cuts everything else:

| Dimension | claude-mem | wengu |
| --- | --- | --- |
| Runtime | Node.js 20+ / Bun | Python 3 stdlib, zero dependencies |
| Components | worker + Express + React + SQLite + Chroma | single file, ~220 lines |
| Retrieval | full-text + vector semantics | keyword scoring + three-layer progressive |
| Footprint | hundreds of MB in full form | 12.5 MB peak measured |
| Telemetry | PostHog on by default | none |
| Storage | SQLite + Chroma binaries | JSONL plain text |

## Honest limits

- Keyword retrieval is not semantic retrieval: paraphrases won't match; literal terms must hit.
- Observation compression (the observer) requires an external model; wengu only stores, retrieves, and does not generate content.
- No web UI, no cloud sync, no multi-host adapters — single-machine, single-user scope.

## Rewrite philosophy

Features can be re-created, architecture can be re-created, logic can be re-created — the code operators are generated and refined in-house to reach the same functionality and capability, at an order of magnitude lower resource footprint.

## Acknowledgments

This project is an independent rewrite with no code lineage to upstream. The core scenario and the three-layer progressive retrieval idea were inspired by [thedotmack/claude-mem](https://github.com/thedotmack/claude-mem) (Apache-2.0) — thanks to the upstream project for its open-source contribution.

## License

Dual-licensed: AGPL-3.0 (default) or a commercial license for closed-source use — see [DUAL-LICENSE.md](DUAL-LICENSE.md).

## v1.1.0 memory-gateway operator pack

v1.1.0 folds the memory-gateway operators (12 items, pure stdlib, boundary spec v0.1) on top of the core three steps:

| Operator | Description | Command |
| --- | --- | --- |
| Auto confidence + evidence counting | S/A/B/C four grades (0.4–0.95), scored automatically on write | `add` auto |
| Append mode | Append evidence under the same key, preserving history | `add --append KEY` |
| Similarity detection (rule-based) | Word-overlap Jaccard; ≥0.92 suggests appending; similar-but-different marks supersedes, conflicts keep both versions | `add` auto |
| Auto key generation | `AUTO.<timestamp>.<seq>.<hash>` | `add` auto |
| truth_type inference | Keyword rules classify into 9 types (meta_law/rule/config/decision/data/creative/risk/protocol/unknown) | `add` auto |
| Four-layer scope | org/session/agent/user, query-filterable by layer | `add --scope` |
| Validity window | `--valid-to`; expired entries are auto-downweighted 70% in queries, never deleted | `add --valid-to` |
| supersedes evolution trace | Old-to-new rule relationships recorded automatically | `add` auto / `--supersede` |
| Token-budget recall | Keyword matching + budget truncation | `search --max-tokens` |
| Three-factor scoring (rule-based) | preference 0.40 + relevance 0.35 + freshness 0.25; ≥0.75 forced retention in index | `index` auto |
| Time-decay freshness | freshness = 2^(−age/30d), multiplied into retrieval ranking | `search` auto |
| Soft forget | No hard delete; retrieval priority lowered, audit trail preserved | `forget --id` |

Honest limits: scoring and similarity are rule-based approximations, not model-grade; semantic retrieval leaves an interface rather than faking it; HMAC service routing, five-domain federated reads, and cloud-projection contracts are out of pack scope (lightweight iron rule: no new service processes).

## Official release pages

- [Memory system lightweight-upgrade whitepaper (Memory Gateway v2.0-lite)](https://www.huodouai.com/whitepaper/memory-gateway-upgrade.html)
- [Federated Memory Gateway technical whitepaper V1.0](https://www.huodouai.com/whitepaper/federated-memory-gateway-v1.0.html)
- [HyMemory2.0 × SFMP lightweight federated memory pool fusion](https://www.huodouai.com/whitepaper/hy-memory-sfmp-light-fusion-20261019.html)
- [IMA knowledge-base cloud memory persistence integration](https://www.huodouai.com/whitepaper/ima-memory-layer.html)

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
**Ecosystem navigation**: this work belongs to the [Yuanshu tool shelf](https://github.com/tanbopiao) (21 MCP servers, auto-aggregated).
Siblings: [tanze](https://github.com/tanbopiao/tanze) (deep research) · [pialuo](https://github.com/tanbopiao/pialuo) (web extraction) · [jiwei](https://github.com/tanbopiao/jiwei) (pixel effects) · [constraint-runtime](https://github.com/tanbopiao/constraint-runtime) (constraint governance) · [agent-eval-engine](https://github.com/tanbopiao/agent-eval-engine) (verifiable evaluation) · [all works](https://github.com/tanbopiao)
<!-- ECOSYSTEM:END -->


<!-- STAR:START -->
---
💡 If wengu saves you from re-explaining context in every session, a ⭐ on the repo helps other developers discover it.
<!-- STAR:END -->

<!-- PORTAL:START (auto portal links, do not remove) -->

---

<p align="center">🧩 <a href="https://www.modelscope.cn/profile/zongyuanroot">魔搭 · ModelScope 作品页</a></p>
<!-- PORTAL:END -->
