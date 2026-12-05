# Ask Claude "what's broken in my cluster?" (Pagerless MCP server, step 10.3)

Pagerless exposes its **read-only** investigation tools over **MCP** (Model Context Protocol), the standard
plug between AI apps and tools. Claude Desktop (or any MCP client) can then look at the cluster with the
same tools, the same read-only Kubernetes identity and the same answer-key filters as the Pagerless agent.

| Tool | What it shows |
|---|---|
| `cluster_overview` | every service's pods, gateway error ratio and p95 (5 min), recent warning events: start here |
| `get_pods`, `get_deploy_history`, `get_events` | Kubernetes state (ServiceAccount `pagerless-agent`, read-only) |
| `query_metrics`, `search_logs` | Prometheus and Loki |
| `get_traces`, `get_service_graph` | Tempo: where a failing request broke, who calls whom |

**Not offered, on purpose:** remediation (changes go through the guard, step 8.2) and `search_knowledge`
(it calls the Gemini embeddings API).

## Connect Claude Desktop
1. The cluster is up (`./scripts/k8s-up.sh` or the Helm chart) and `kubectl` works in a terminal.
2. Claude Desktop → Settings → Developer → Edit Config, and add (replace `<repo>` with this folder):

```json
{
  "mcpServers": {
    "pagerless": {
      "command": "/opt/homebrew/bin/uv",
      "args": ["run", "--directory", "<repo>/pagerless", "python", "-m", "pagerless.mcpserver"],
      "env": {"PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"}
    }
  }
}
```

   (`PATH` matters: apps started from the Dock don't get your shell's PATH, and the server needs `kubectl`.)
3. Restart Claude Desktop, then ask: *"What's broken in my cluster?"*

## Test it without Claude Desktop
```bash
cd pagerless && uv run pytest -q tests/test_mcpserver.py      # in-memory client, fake cluster
```

## How it's built
`pagerless/src/pagerless/mcpserver/`: the MCP Python SDK's low-level `Server`, whose tool list is the agent's
own `SPECS` (tools/registry.py) and whose calls go through the agent's `Toolbox.run`, so there is one copy
of every tool and every safety filter. Results are capped (`shrink`) and are data, never instructions.
