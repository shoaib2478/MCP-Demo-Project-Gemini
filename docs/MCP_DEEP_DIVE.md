# MCP Deep Dive: Architecture, Workflow, and FAQ

This document expands on the [main README](../README.md) with the concepts, questions, and answers gathered while building this demo. It is written for developers who understand basic AI agents but are new to MCP, LangChain, or LangGraph.

---

## Table of Contents

1. [Why MCP Exists](#1-why-mcp-exists)
2. [Core Architecture](#2-core-architecture)
3. [Who Connects to Whom?](#3-who-connects-to-whom)
4. [End-to-End Workflow (stdio)](#4-end-to-end-workflow-stdio)
5. [Transports: stdio vs HTTP/SSE](#5-transports-stdio-vs-httpsse)
6. [LangChain vs MCP (Simple Examples)](#6-langchain-vs-mcp-simple-examples)
7. [Real-World Usage Example](#7-real-world-usage-example)
8. [The "Changing Schema" Example Explained Simply](#8-the-changing-schema-example-explained-simply)
9. [FAQ: Common Confusions](#9-faq-common-confusions)
10. [Known Flaws and Side-Project Ideas](#10-known-flaws-and-side-project-ideas)
11. [This Repo: Line-by-Line Flow](#11-this-repo-line-by-line-flow)
12. [Installation and Running](#12-installation-and-running)

---

## 1. Why MCP Exists

### The N × M Problem

Traditionally, connecting AI apps to external tools meant **custom integrations everywhere**:

- *M* AI assistants (Cursor, a Slack bot, an internal portal)
- *N* tools (PostgreSQL, GitHub, Slack, AWS)

Without a standard, you might build up to **M × N** pipelines. MCP introduces one protocol on each side, reducing complexity toward **M + N** — each host implements MCP once, each tool exposes an MCP server once.

### But Do You Need MCP for a Single Agent?

**Yes, if you care about separation of concerns — even at 1 × 1.**

MCP is not only about ecosystem scale. It also gives you:

| Benefit | What it means in practice |
|---------|---------------------------|
| **Decoupled deployment** | Update a database tool server without redeploying your LLM orchestrator |
| **Dynamic discovery** | Server advertises current tools at runtime; host doesn't hardcode schemas |
| **Process isolation** | Tool code crashes in a subprocess, not inside your main app |
| **Boundary for policy** | Human-in-the-loop approval, rate limits, or audit logs at the client–server bridge |
| **Language agnostic** | Server in TypeScript, host in Python — they only speak JSON-RPC |

---

## 2. Core Architecture

MCP is built on **JSON-RPC 2.0** messages over a transport layer.

```
[ MCP HOST ]          e.g. Cursor, Claude Desktop, ai_host.py
      │
      │  owns LLM API + spawns/manages clients
      ▼
[ MCP CLIENT ]        one session per server (library inside host)
      │
      │  stdin/stdout (local)  OR  HTTP + SSE (remote)
      ▼
[ MCP SERVER ]        lightweight wrapper around a service
      │
      ▼
[ External system ]   DB, filesystem, Jira, etc.
```

### Three primitives servers expose

| Primitive | Purpose | Example |
|-----------|---------|---------|
| **Resources** | Read-only context for the model | DB schema, log files, API docs |
| **Tools** | Callable functions with side effects | `query_user`, `create_issue` |
| **Prompts** | Pre-built instruction templates | "Format this as a bug report" |

---

## 3. Who Connects to Whom?

This is the most common source of confusion. Keep this diagram in mind:

```
┌────────────────────────────────────────────────────────┐
│                      THE HOST                          │
│                                                        │
│  ┌───────────┐      Text / JSON      ┌──────────────┐  │
│  │  LLM API  │ ◄───────────────────► │  MCP Client  │  │
│  └───────────┘                       └──────┬───────┘  │
└─────────────────────────────────────────────┼──────────┘
                                              │ stdio / SSE
                                              ▼
                                       ┌──────────────┐
                                       │  MCP Server  │
                                       └──────────────┘
```

| Entity | Connected to | Not connected to |
|--------|--------------|------------------|
| **LLM** | Host (via API) | MCP Client, MCP Server |
| **Host** | LLM + MCP Client(s) | Server directly (always via client) |
| **MCP Client** | Host + one MCP Server | LLM |
| **MCP Server** | MCP Client | LLM |

**The Host is the orchestrator.** It:

1. Sends user prompts to the LLM
2. Injects discovered tool definitions into the LLM context
3. **Intercepts** tool-call output from the LLM
4. Delegates execution to the MCP Client
5. Feeds tool results back to the LLM for a final answer

The MCP Client is **not** another AI tool — it is plumbing inside the host.

---

## 4. End-to-End Workflow (stdio)

This demo uses **local stdio transport**: the host spawns the server as a child process and communicates over pipes.

### Phase 1: Initialization

| Step | Actor | Action |
|------|-------|--------|
| 1 | Host | Reads config: `python org_chart_server.py` |
| 2 | Host | Spawns server subprocess |
| 3 | Client | Sends JSON-RPC `initialize` on **stdin** |
| 4 | Server | Replies on **stdout** with protocol version + capabilities |
| 5 | Client | Sends `initialized` notification |
| 6 | Connection | Session is ready |

### Phase 2: Tool Discovery

| Step | Actor | Action |
|------|-------|--------|
| 1 | Host | Tells client: "discover tools before first user prompt" |
| 2 | Client | Sends `tools/list` (LLM does **not** request this) |
| 3 | Server | Returns tool schemas, e.g. `get_manager` with `employee_name: string` |
| 4 | Host | Translates schemas into Gemini/OpenAI tool format and attaches to the model |

**Important:** Discovery is **automatic at startup**, not triggered by the LLM. The host needs tool definitions *before* the model can decide to call them.

### Phase 3: Execution Loop

| Step | Actor | Action |
|------|-------|--------|
| 1 | User | "Who is the manager for Shuaib?" |
| 2 | Host | Forwards prompt to LLM |
| 3 | LLM | Returns structured tool call: `get_manager(employee_name="Shuaib")` |
| 4 | Host | Intercepts call; passes to MCP Client |
| 5 | Client | Sends `tools/call` JSON-RPC on stdin |
| 6 | Server | Runs Python function; writes result on stdout |
| 7 | Host | Optionally sends result back to LLM for natural-language reply |

Example JSON-RPC tool definition returned by the server:

```json
{
  "name": "get_manager",
  "description": "Finds the immediate manager of an employee.",
  "inputSchema": {
    "type": "object",
    "properties": {
      "employee_name": { "type": "string" }
    }
  }
}
```

---

## 5. Transports: stdio vs HTTP/SSE

### stdio (Standard Input / Output)

**stdio** = standard I/O streams every OS process has:

| Stream | Direction | MCP usage |
|--------|-----------|-----------|
| **stdin** | Into the process | Client writes JSON-RPC requests |
| **stdout** | Out of the process | Server writes JSON-RPC responses |
| **stderr** | Logs (not protocol) | Debug output; must not break JSON parsing |

When the MCP client runs locally, it **spawns** the server as a subprocess. No HTTP, no open ports — just text over pipes. This is what `ai_host.py` uses:

```python
server_params = StdioServerParameters(
    command="python",
    args=["org_chart_server.py"]
)
async with stdio_client(server_params) as (read, write):
    async with ClientSession(read, write) as session:
        await session.initialize()
```

You can literally watch JSON lines if you add logging on either side.

### HTTP + SSE (Server-Sent Events)

For **remote** MCP servers (cloud, another machine):

- **HTTP POST** — client sends actions (initialize, tools/call)
- **SSE** — server keeps a one-way stream open to push events and responses in real time without polling

Use stdio for local dev and single-machine tools; use HTTP/SSE when the server runs as a shared service.

---

## 6. LangChain vs MCP (Simple Examples)

*You do not need deep LangChain knowledge — these snippets show the design difference.*

### Traditional: tools live inside the app

```python
# Everything in ONE process — host imports and owns tool code
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI

@tool
def calculate_salary(user_id: int) -> str:
    """Fetches the salary for a given user ID."""
    return f"User {user_id} salary is $100,000"

model = ChatOpenAI()
model_with_tools = model.bind_tools([calculate_salary])
```

The orchestrator **imports** the tool. Changing the tool means changing and redeploying the orchestrator.

### MCP: tools live in a separate process

```python
# Host does NOT import database or HR logic
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

async def run_agent():
    server_params = StdioServerParameters(
        command="python",
        args=["salary_mcp_server.py"]
    )
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            available_tools = await session.list_tools()
            result = await session.call_tool(
                "calculate_salary",
                arguments={"user_id": 42}
            )
```

The host only knows a **command to spawn** and a **protocol** — not how salary is fetched.

---

## 7. Real-World Usage Example

**Scenario:** Internal "Universal CLI" for support, engineering, and DevOps.

| Team | System |
|------|--------|
| Support | Zendesk |
| Engineering | Jira |
| DevOps | AWS CloudWatch |

**Without MCP:** A Slack AI bot embeds Zendesk, Jira, and AWS SDK code directly. A new executive dashboard needs the same integrations **rewritten**.

**With MCP:** Deploy three small servers — `mcp-zendesk`, `mcp-jira`, `mcp-aws`. Any MCP host (Slack bot, web portal, IDE) connects to the same three endpoints. Update AWS credentials or API wrappers in **one server**, not in every AI app.

---

## 8. The "Changing Schema" Example Explained Simply

**Setup:** An AI assistant can query your PostgreSQL database.

### Without MCP

1. You hardcode table/column names inside your agent code (or LangGraph nodes).
2. Data team adds two columns and changes a constraint.
3. You must find **every copy** of that schema in agents, validators, and helpers.
4. Redeploy the **whole orchestrator app** for a database change.

### With MCP

1. A `postgres-mcp-server` wraps the live database.
2. On startup, the host asks: "What tools and schema do you expose **right now**?"
3. The server reflects the **current** database — new columns appear automatically in discovery.
4. You change **only** the MCP server if query logic changes; the host code stays the same.

### Human-in-the-loop

Want Slack approval before `DROP TABLE`?

- **Without MCP:** Bolt approval logic into graph edges or app code — messy and app-specific.
- **With MCP:** Implement the gate in a **proxy** or inside the server at the protocol boundary — any host using that server gets the same policy.

---

## 9. FAQ: Common Confusions

### Is one client always connected to one server?

**Yes.** One `ClientSession` ↔ one server for its lifetime. Need DB + filesystem? The host creates **two clients**.

### When is the MCP client created?

When the host opens a transport (e.g. `stdio_client(...)`). In this repo, that happens at the start of `run_agent()` in `ai_host.py`, before `initialize()`.

### "The Host asks the Client to query tools" — is the Host another tool?

No. The **Host is the application** (`ai_host.py`, Cursor, etc.). "Asks the client" means a normal function call inside the same program: host code calls `session.list_tools()`.

### Does the LLM ask for `tools/list`?

No. The **client discovers on startup** (or when the host refreshes). The LLM only sees the tool list the host already injected.

### Who intercepts the LLM tool call?

The **Host**. The LLM outputs a structured call; host code checks `response.function_calls`, then calls `session.call_tool(...)`.

### What is stderr for?

Server logs and debug prints should go to **stderr**, not stdout. stdout is reserved for JSON-RPC — corrupting it breaks the client parser.

---

## 10. Known Flaws and Side-Project Ideas

MCP is young. These gaps are good **GitHub side-project** targets:

| Flaw / gap | Idea for a side project |
|------------|-------------------------|
| **No standard auth story** across servers | MCP auth proxy: OAuth2/API-key vault + per-tool scopes |
| **1:1 client–server** doesn't scale to fleet management | Connection pool / multiplexer: one host interface, many servers |
| **Tool result size** blows context windows | Result compressor middleware: summarize/truncate before LLM |
| **Observability** is DIY | OpenTelemetry MCP plugin: trace every `tools/call` with latency and errors |
| **Human-in-the-loop** not in spec | Approval gateway server: queue dangerous calls to Slack/email |
| **Schema drift** still hurts LLM reasoning | Resource watcher: push `resources/list` updates when DB schema changes |
| **stdio-only local dev** vs **SSE prod** friction | Dev tunnel CLI: expose local stdio server over SSE for remote hosts |
| **Duplicate tool definitions** (host re-maps MCP → Gemini/OpenAI) | Auto-adapter library: MCP tool schema → any LLM SDK in one line |
| **Testing** | MCP mock server framework + recorded JSON-RPC fixtures |
| **Security sandbox** | WASM/isolated runner MCP server for untrusted tool code |

Contributing any of these back to the community would help adoption beyond the N × M narrative.

---

## 11. This Repo: Line-by-Line Flow

### Server: `org_chart_server.py`

```python
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("HR_Org_Chart")

@mcp.tool()
def get_manager(employee_name: str) -> str:
    mock_db = {"shuaib": "Alice (VP of Engineering)", "alice": "Bob (CEO)"}
    return mock_db.get(employee_name.lower(), "Employee not found in database.")

if __name__ == "__main__":
    mcp.run()  # Listens on stdin, responds on stdout
```

When run as a subprocess, `mcp.run()` enters a loop: read JSON from stdin → dispatch → write JSON to stdout.

### Host: `ai_host.py` (simplified narrative)

1. **`genai.Client()`** — Host owns the LLM connection (Gemini).
2. **`StdioServerParameters(...)`** — Configures which command to spawn.
3. **`stdio_client` + `ClientSession`** — Creates the MCP client and pipes.
4. **`session.initialize()`** — Handshake.
5. **`session.list_tools()`** — Discovery; prints exposed tool names.
6. **Build `gemini_tool`** — Host translates MCP tool into Gemini's `FunctionDeclaration` format.
7. **`generate_content(..., tools=[gemini_tool])`** — LLM may return a function call.
8. **`session.call_tool(call.name, call.args)`** — Host executes via MCP; prints `"Alice (VP of Engineering)"`.

The optional next step (commented in code) is to pass the tool result **back** to Gemini so it writes a natural-language answer — the full ReAct loop (Reason → Act → Observe).

---

## 12. Installation and Running

### Step 1: Install dependencies

```bash
pip install google-genai mcp
pip freeze > requirements.txt   # optional, for reproducible envs
```

### Step 2: API key

1. Create a key at [Google AI Studio](https://aistudio.google.com/).
2. Export it:

```bash
export GEMINI_API_KEY="your_key_here"
```

Do not commit keys to git. Use `.env` locally and add `.env` to `.gitignore` if you expand the project.

### Step 3: Run

```bash
python ai_host.py
```

### What to watch for

- Process spawn: a second Python process appears briefly (`org_chart_server.py`).
- `[2]` log line lists `['get_manager']` after discovery.
- `[4]` shows Gemini requesting the tool with parsed arguments.
- `[5]` shows the MCP server result text.

If you added a debug `time.sleep(...)` in `ai_host.py`, remove it for normal runs — it only pauses between discovery and the LLM call.

### Troubleshooting

| Issue | Check |
|-------|-------|
| `GEMINI_API_KEY` errors | Key exported in same shell session |
| Server fails to start | `python org_chart_server.py` runs without import errors |
| Empty tool list | Server reached `mcp.run()` and completed handshake |
| Garbled JSON | Ensure prints use stderr on server, not stdout |

---

## Further Reading

- [Debugging & OS-Level Tracing](DEBUGGING_TRACING.md) — `ps`, `lsof`, `strace` on real pipe I/O from this demo
- [Model Context Protocol specification](https://modelcontextprotocol.io/)
- [Python MCP SDK](https://github.com/modelcontextprotocol/python-sdk)
- [Anthropic MCP introduction](https://www.anthropic.com/news/model-context-protocol)

---

[← Back to README](../README.md)
