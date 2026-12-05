# 0041 — MCP server: the agent's read-only tools, no remediation, low-level SDK server

**Date:** 2026-11-29 · **Status:** Accepted

## Options considered
| Topic | Chosen | Alternatives | Why |
|---|---|---|---|
| Tools | **The agent's own SPECS + Toolbox.run, + `cluster_overview`** | New MCP-specific tools; a kubectl tool | One copy of every tool and safety filter; never a generic command tool (ADR-0019) |
| Writes | **None** | Expose rollback/scale | Changes must pass the guard (risk rules, lock, verify, revert); a chat path would skip it |
| `search_knowledge` | **Not offered** | Offer it | It spends Gemini quota; the client is an LLM already |
| SDK layer | **Low-level `Server` (mcp 2.3) with handlers** | FastMCP-style decorators | Reuses the JSON schemas as they are, no re-declared signatures |
| Transport | **stdio** (Claude Desktop starts it) | HTTP | Local, no port, no auth surface |

## Consequences
- ✅ In-memory tests (3) and a live stdio call against the cluster.
- ⚠️ Connecting Claude Desktop edits the user's own app config (docs/mcp.md), outside this repo.
