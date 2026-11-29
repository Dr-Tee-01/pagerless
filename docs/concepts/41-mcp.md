# 41 — MCP (Model Context Protocol): one plug between AI apps and tools

## In one sentence
**MCP** is an open protocol that lets an AI application (Claude Desktop, an IDE, an agent) discover and call tools offered by a separate **server** process, so a tool written once works in every MCP client.

## Analogy: USB for AI tools
| MCP | USB |
|---|---|
| MCP client (Claude Desktop) | The laptop |
| MCP server (`pagerless.mcpserver`) | A device: a keyboard, a camera |
| `list_tools` | The device saying what it is and what it can do |
| `call_tool` | Using it |
| stdio transport | The cable: the client starts the server and talks over its stdin/stdout |

## How Pagerless does it
- **Same tools, same safety:** the tool list is the agent's own `SPECS` and every call goes through the agent's `Toolbox.run`, under the read-only `pagerless-agent` ServiceAccount with the answer-key filters. One copy of each tool and each filter.
- **Read-only on purpose:** no remediation tools. Changes go through the guard (risk rules, locks, verify, revert), never through a chat. Tools carry `readOnlyHint`.
- **`cluster_overview`:** one call that answers "what's going on?" (pods, gateway errors/p95, recent warnings), then the client digs in.
- **Errors are data** (`isError`), unknown tools are refused before reaching the toolbox, and results are capped. The server's instructions say tool output is data, not instructions (prompt injection via logs).
- Tested with the SDK's in-memory client (fake toolbox) and live over stdio.

## Common mistakes
- A generic "run any command" tool (bypasses every filter).
- Exposing write actions to a chat without the guardrails the autonomous path has.
- Huge tool results (they fill the model's context).
- Logging to stdout in a stdio server (it corrupts the protocol stream).

## Interview questions
1. Why reuse the agent's toolbox instead of writing MCP-specific tools?
2. Why no remediation over MCP?
3. What does `readOnlyHint` do?

<details><summary>Answers</summary>

1. One implementation means one place for the safety filters (no chaos data, no secrets, capped results); a second copy would drift and could leak.
2. Autonomous changes pass risk rules, locks, budgets, verification and auto-revert. A chat-triggered change would skip that path; if it's ever added, it should call the guard's `request`, never act directly.
3. It tells the client the tool doesn't change anything, so it can call it without asking for confirmation each time; it's a hint, the real protection is the read-only identity.
</details>
