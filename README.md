# MCP Demo: Learn Model Context Protocol by Running It

A minimal, runnable example of the [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) — an open standard (introduced by Anthropic) that lets AI applications connect to external tools and data through a unified interface.

This repo is intentionally small: one **MCP Host**, one **MCP Client** (inside the host), and one **MCP Server**. Run it locally on Ubuntu (or any OS with Python) and watch JSON-RPC messages flow over **stdio** between a spawned subprocess and your AI orchestrator.

## What You Will Learn

- What MCP is and why it exists beyond the famous *N × M* integration problem
- How **Host → Client → Server** connect and who talks to the LLM
- What **stdio** and **HTTP/SSE** transports are used for
- How tool discovery and execution work end-to-end in a real script

For the full explanation — architecture diagrams, Q&A, LangChain comparison, known flaws, and side-project ideas — see **[docs/MCP_DEEP_DIVE.md](docs/MCP_DEEP_DIVE.md)**.

To watch JSON-RPC flow over OS pipes with `ps`, `lsof`, and `strace`, see **[docs/DEBUGGING_TRACING.md](docs/DEBUGGING_TRACING.md)**.

## What Is MCP?

MCP is a standardized framework — often described as a "USB-C for AI" — that lets LLMs and AI apps securely reach databases, file systems, APIs, and dev tools without writing a custom integration for every pair of app and tool.

It uses a **client–server** model on top of **JSON-RPC 2.0**, with three roles:

| Role | What it is | In this repo |
|------|------------|--------------|
| **MCP Host** | The app that owns the LLM and orchestrates the user session | `ai_host.py` |
| **MCP Client** | A library inside the host; one client ↔ one server session | `mcp.client.stdio` + `ClientSession` |
| **MCP Server** | A standalone process exposing tools, resources, and prompts | `org_chart_server.py` |

**Server primitives:**

- **Resources** — read-only context (schemas, docs, files)
- **Tools** — executable actions the model can call
- **Prompts** — reusable workflow templates

## Architecture (This Demo)

```
┌─────────────────────────────────────────────────────────┐
│  MCP HOST  (ai_host.py)                                 │
│                                                         │
│   User prompt ──► Gemini API ◄──► Host orchestrator     │
│                          │                              │
│                          ▼                              │
│                   MCP Client (ClientSession)            │
└──────────────────────────┼──────────────────────────────┘
                           │  stdin / stdout (JSON-RPC)
                           ▼
                  ┌─────────────────┐
                  │  MCP Server     │  org_chart_server.py
                  │  tool:          │
                  │  get_manager()  │
                  └────────┬────────┘
                           ▼
                    Mock org-chart DB
```

**Key point:** The LLM is only connected to the **Host**. The MCP Client never talks to the LLM directly — the Host forwards prompts, injects tool schemas, intercepts tool calls, and routes execution to the server.

## Quick Start

### Prerequisites

- Python 3.10+
- A [Google AI Studio](https://aistudio.google.com/) API key (Gemini)

### Install

```bash
pip install google-genai mcp
```

Optional: freeze dependencies for reproducibility:

```bash
pip freeze > requirements.txt
```

### Configure

```bash
export GEMINI_API_KEY="your_key_here"
```

### Run

```bash
python ai_host.py
```

### Expected output

You should see numbered steps in the terminal:

1. **Boot** — Host spawns `org_chart_server.py` as a child process
2. **Handshake** — Client sends `initialize`; server responds with capabilities
3. **Discovery** — Client calls `tools/list`; server exposes `get_manager`
4. **LLM** — Gemini receives the prompt and requests `get_manager(employee_name="Shuaib")`
5. **Execute** — Host routes the call through the client; server returns `"Alice (VP of Engineering)"`
6. **Teardown** — Subprocess exits cleanly

The server uses a mock HR database:

```python
{"shuaib": "Alice (VP of Engineering)", "alice": "Bob (CEO)"}
```

## Project Files

| File | Role |
|------|------|
| `ai_host.py` | MCP Host: spawns server, discovers tools, calls Gemini, executes MCP tools |
| `org_chart_server.py` | MCP Server: exposes `get_manager` via FastMCP |
| `docs/MCP_DEEP_DIVE.md` | Full tutorial: workflow, transports, comparisons, flaws, FAQ |
| `docs/DEBUGGING_TRACING.md` | OS-level debugging: process tree, pipes, strace captures |

## Why MCP Matters (Short Answer)

Even for a single agent (`1 × 1`), MCP separates **tool execution** from **model orchestration**:

- Tools run in isolated processes — swap or update a server without redeploying your LLM app
- Capabilities are **discovered at runtime** — schema changes don't require hardcoding in the host
- The same server works across any MCP-compatible host (Cursor, Claude Desktop, custom backends)

The classic **N × M** argument still applies at scale: *M* AI apps plus *N* tools used to mean *M × N* bespoke integrations; MCP reduces that to *M + N*.

## Next Steps

- Read the **[Deep Dive](docs/MCP_DEEP_DIVE.md)** for step-by-step JSON-RPC flow, stdio vs SSE, and Host/Client/LLM responsibilities
- Replace the mock DB in `org_chart_server.py` with a real data source
- Add a second server and a second client session in the host (1 client : 1 server)
- Experiment with remote transport (HTTP + SSE) for cloud-hosted servers

## License

Use and adapt freely for learning. No warranty.
