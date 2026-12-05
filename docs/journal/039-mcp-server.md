# 039 — MCP server: ask Claude Desktop "what's broken in my cluster?"

**Date:** 2026-11-29 · **Roadmap step:** 10.3 · **Branch:** `step/10-polish` · **Who ran it:** Claude ran every command; all logged below

## 🗺 You are here
```
▶ Phase 10: production polish & showcase → M7
   ✅ 10.1 Helm chart · ✅ 10.2 CI
   ✅ 10.3 MCP server          ← this entry
      10.4 showcase
```
**Analogy:** USB for AI tools. Pagerless's investigation tools become a "device" any MCP client (Claude Desktop, IDEs) can plug in and use.

## 🎯 Goal
Ask Claude "what's broken in my cluster?". Done when: works from Claude Desktop.

## 🧠 Concepts learned
- **MCP: one plug between AI apps and tools; read-only by design** → [concepts/41-mcp.md](../concepts/41-mcp.md)

## 🛠 What we built
| File | What it does |
|---|---|
| `pagerless/src/pagerless/mcpserver/__init__.py` | low-level MCP `Server`: tool list = the agent's own `SPECS` (minus `search_knowledge`) + `cluster_overview`; calls go through `Toolbox.run` (read-only ServiceAccount, answer-key filters, capped results), off the event loop; unknown tools refused; `readOnlyHint` on every tool; server instructions: results are data |
| `…/mcpserver/__main__.py` | stdio entry point (`python -m pagerless.mcpserver`) |
| `pagerless/tests/test_mcpserver.py` | 3 tests with the SDK's in-memory client and a fake toolbox |
| `docs/mcp.md` | how to connect Claude Desktop (config snippet with an explicit PATH) |
| `pyproject.toml` | `mcp>=1.20` (installed 2.3.0) |
| ADR-0041, concept 41 | |

## ⌨️ Every command, what it did, what it showed
| # | Command | What it did | Result |
|---|---|---|---|
| 1 | `sed -n 1,126p src/pagerless/tools/registry.py` | How are tools defined? | `SPECS` (name, description, JSON schema) + `Toolbox.run`: exactly what MCP needs |
| 2 | `uv add "mcp>=1.20"` | The MCP Python SDK | mcp **2.3.0** |
| 3 | `python -c "inspect.signature(Server.__init__) …"` | 2.x API? | handlers are constructor arguments (`on_list_tools`, `on_call_tool`); `mcp.Client(server)` connects in memory |
| 4 | Write the server; `uv run pytest -q tests/test_mcpserver.py` | | 3 failed: overview expected 3 services (there are 5: + mongo, redis), and 2.x results use `read_only_hint` / `is_error` → tests fixed |
| 5 | same | | **3 passed** |
| 6 | stdio client: `StdioServerParameters(command="uv", args=["run","python","-m","pagerless.mcpserver"])`, `list_tools`, `call_tool("cluster_overview")` | **Live**, separate process, real cluster | 8 tools; overview 8,779 chars: every service's pods, gateway 5xx ratio and p95, events; `is_error: False` |
| 7 | `uv run pytest -q` (all agent tests) | | 113 passed, 1 skipped |
| 8 | (user's OK) back up `claude_desktop_config.json`; add `mcpServers.pagerless` (absolute uv path, `--directory <repo>/pagerless`, explicit PATH), other settings untouched | Connect Claude Desktop | valid JSON; keys kept |
| 9 | stdio client with exactly that command, env and `cwd=/` | Start it the way Claude Desktop will | **failed**: `No module named pagerless.mcpserver.__main__`: the repo folder was on the 9.3 branch, which has no MCP server |
| 10 | `git checkout main`; same test | The app runs whatever branch the folder is on: keep the folder on `main`, do branch work in worktrees | **8 tools; `get_pods catalog` answered from the live cluster**; then: restart Claude Desktop and ask "What's broken in my cluster?" |

## 👀 What we observed, and what it means
- **One copy of every tool and filter**: the MCP server adds no tool code of its own except the overview, so the safety work from step 4.2 (no secrets, no exec, no chaos objects) applies automatically.
- **Read-only by design**: changes go through the guard (risk rules, lock, verify, revert), never through a chat.

## 💥 What broke and how we fixed it
| What broke | Why | Fix |
|---|---|---|
| Claude Desktop's command: `No module named pagerless.mcpserver.__main__` | The repo folder was checked out on a branch without the server | Keep the repo folder on `main`; branch work in worktrees |
| `'ToolAnnotations' object has no attribute 'readOnlyHint'` | mcp 2.x exposes snake_case attributes on results (`read_only_hint`, `is_error`); the wire format stays camelCase | Use the SDK's attribute names in tests |

## 🤔 Decisions made
- [ADR-0041](../decisions/0041-mcp-server.md): the agent's read-only tools + overview, no remediation, no `search_knowledge`, low-level server, stdio.

## ✅ Check your understanding
1. Why reuse `Toolbox.run` instead of calling kubectl from the MCP server?
2. Why is `search_knowledge` left out?
3. Why must a stdio MCP server never print to stdout?

<details><summary>Answers</summary>

1. It carries every filter (no chaos objects/events, no secrets, capped results) and the read-only identity; a second path would bypass them.
2. It spends Gemini quota for embeddings, and the client is already an LLM that can reason from the raw tools.
3. stdout IS the protocol channel; a stray print corrupts the JSON-RPC stream.
</details>

## 💼 Interview talking points
- "I exposed my agent's read-only Kubernetes/observability tools as an MCP server, reusing the exact tool implementations and their safety filters, so Claude Desktop can investigate the cluster but can't change it."

## ⏭ Next step
10.4 — Showcase.
