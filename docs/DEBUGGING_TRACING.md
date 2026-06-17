# Debugging & OS-Level Tracing: MCP over stdio

This guide shows how to **see MCP working at the operating system level** on Linux. Local MCP uses **anonymous pipes**, not network sockets — so `netstat`, `ss`, and `tcpdump` show nothing useful. Instead you inspect **process trees**, **file descriptors**, and **read/write syscalls**.

Captured on Ubuntu while running `ai_host.py` from this repo. PIDs in examples are from a real session; yours will differ.

Related docs: [README](../README.md) · [MCP Deep Dive](MCP_DEEP_DIVE.md)

---

## Table of Contents

1. [What You Are Looking For](#1-what-you-are-looking-for)
2. [Prerequisites: Keep Processes Alive](#2-prerequisites-keep-processes-alive)
3. [Step A: Run the Host](#3-step-a-run-the-host)
4. [Step B: Process Tree (Parent → Child)](#4-step-b-process-tree-parent--child)
5. [Step C: File Descriptors and Pipes](#5-step-c-file-descriptors-and-pipes)
6. [Step D: strace — Raw JSON-RPC on the Pipe](#6-step-d-strace--raw-json-rpc-on-the-pipe)
7. [End-to-End Timeline (One Tool Call)](#7-end-to-end-timeline-one-tool-call)
8. [Parent vs Child: Where to Attach strace](#8-parent-vs-child-where-to-attach-strace)
9. [Quick Reference](#9-quick-reference)

---

## 1. What You Are Looking For

```
┌─────────────────────────────────────────────────────────────┐
│  ai_host.py (MCP Client / Host)          PID 66054          │
│                                                             │
│   FD 0,1,2  → terminal (/dev/pts/6)                         │
│   FD 7 (w)  ──pipe──►  server stdin                         │
│   FD 8 (r)  ◄──pipe──  server stdout                        │
│   FD 9      → Gemini API (TLS socket)  ← NOT MCP            │
└──────────────────────────┬──────────────────────────────────┘
                           │ anonymous FIFO pipes (in memory)
                           ▼
┌─────────────────────────────────────────────────────────────┐
│  org_chart_server.py (MCP Server)        PID 66055          │
│                                                             │
│   FD 0 (r)  ◄── JSON-RPC requests                           │
│   FD 1 (w)  ──► JSON-RPC responses                          │
│   FD 2      → stderr (logs only; must not break stdout)     │
└─────────────────────────────────────────────────────────────┘
```

**MCP stdio transport = JSON lines over pipe file descriptors.** No HTTP, no port, no `/tmp` socket file.

---

## 2. Prerequisites: Keep Processes Alive

`ai_host.py` finishes in seconds. To inspect pipes while processes run, pause after the handshake:

```python
# Temporary — remove when done debugging
time.sleep(30)
# or
input("Press Enter to exit...")
```

Place this after `session.initialize()` / `list_tools()` so both parent and child stay up.

---

## 3. Step A: Run the Host

**Terminal 1:**

```bash
export GEMINI_API_KEY="your_key"
python ai_host.py
```

---

## 4. Step B: Process Tree (Parent → Child)

**Terminal 2** — forest view shows who spawned whom:

```bash
ps f -e -o pid,ppid,cmd | grep python
```

**Actual output** (filtered to this demo):

```
  PID  PPID  CMD
66054 64880  |       |   \_ python ai_host.py
66055 66054  |       |       \_ python org_chart_server.py
```

| Observation | Meaning |
|-------------|---------|
| `66055` has PPID `66054` | Server is a **direct child** of the host |
| Two `python` lines, indented | MCP client used **fork + exec** (via `stdio_client`) to start the server |
| Child exits when host tears down session | Normal — session scope owns the subprocess lifetime |

This confirms the architecture in [MCP Deep Dive](MCP_DEEP_DIVE.md): the host spawns the server; they are separate OS processes.

---

## 5. Step C: File Descriptors and Pipes

### Host (parent) — MCP client side

```bash
lsof -p 66054
```

**Relevant lines** (MCP pipes + terminal; FD numbers may vary by SDK version):

```
python  66054  ...  0u  CHR  136,6  ...  /dev/pts/6    ← stdin  (terminal)
python  66054  ...  1u  CHR  136,6  ...  /dev/pts/6    ← stdout (your prints)
python  66054  ...  2u  CHR  136,6  ...  /dev/pts/6    ← stderr
python  66054  ...  6u  a_inode  ...  [pidfd:66055]    ← handle to child process
python  66054  ...  7w  FIFO   0,15  ...  pipe           ← writes JSON-RPC **to** server
python  66054  ...  8r  FIFO   0,15  ...  pipe           ← reads JSON-RPC **from** server
```

| FD | Type | Role in MCP |
|----|------|-------------|
| `7w` | FIFO, write | Client → server (requests: `initialize`, `tools/list`, `tools/call`) |
| `8r` | FIFO, read | Server → client (responses) |
| `6` pidfd | Process control | Client manages child lifecycle |

### Server (child) — MCP server side

```bash
lsof -p 66055
```

**Expected pattern:**

```
python  66055  ...  0r  FIFO  ...  pipe    ← stdin:  reads JSON-RPC from client
python  66055  ...  1w  FIFO  ...  pipe    ← stdout: writes JSON-RPC to client
python  66055  ...  2u  CHR  ...  /dev/pts/6   ← stderr (optional; may inherit terminal)
```

| FD | POSIX name | MCP usage |
|----|------------|-----------|
| `0` | stdin | Server **reads** requests |
| `1` | stdout | Server **writes** responses — must stay clean JSON only |
| `2` | stderr | Debug logs — safe for `print(..., file=sys.stderr)` |

**Rule:** Never print debug text to stdout in the server; it corrupts the JSON-RPC stream.

---

## 6. Step D: strace — Raw JSON-RPC on the Pipe

Attach to the **host** to see MCP client writes/reads on the pipe FDs:

```bash
sudo strace -p 66054 -e trace=read,write -s 2000
```

Use `-s 2000` so full JSON payloads are not truncated.

### What to ignore

When strace runs on the host during the Gemini call, you also see:

- `read(9, ...)` / `write(9, ...)` — **TLS traffic to `generativelanguage.googleapis.com`** (LLM API, not MCP)
- Reads of `/etc/nsswitch.conf`, `/etc/resolv.conf`, `/etc/hosts` — DNS setup before HTTPS

Filter mentally: **MCP = `write(7, ...)` and `read(8, ...)`** on the host, or **`read(0, ...)` / `write(1, ...)`** on the child.

### MCP-relevant strace (actual capture, cleaned)

**1. Host prints to your terminal** (FD 1 = `/dev/pts/6`, not MCP):

```
write(1, "\n[3] Sending Prompt to Gemini: 'Who is the manager for Shuaib? Keep your answer brief.'", 87)
```

**2. Gemini returns a tool call — host logs it:**

```
write(1, "[4] Gemini reasoning paused. It requested tool execution: get_manager({'employee_name': 'Shuaib'})\n", 99)
```

**3. MCP Client sends `tools/call` over the pipe (FD 7):**

```
write(7, "{\"method\":\"tools/call\",\"params\":{\"name\":\"get_manager\",\"arguments\":{\"employee_name\":\"Shuaib\"}},\"jsonrpc\":\"2.0\",\"id\":2}\n", 118)
```

Formatted payload:

```json
{
  "method": "tools/call",
  "params": {
    "name": "get_manager",
    "arguments": { "employee_name": "Shuaib" }
  },
  "jsonrpc": "2.0",
  "id": 2
}
```

**4. MCP Server responds on the pipe (host reads FD 8):**

```
read(8, "{\"jsonrpc\":\"2.0\",\"id\":2,\"result\":{\"content\":[{\"type\":\"text\",\"text\":\"Alice (VP of Engineering)\"}],\"structuredContent\":{\"result\":\"Alice (VP of Engineering)\"},\"isError\":false}}\n", 262144) = 174
```

**5. Host prints result and exits:**

```
write(1, "[5] MCP Server returned data: Alice (VP of Engineering)\n", 56)
write(1, "\n[6] Task Complete. Tearing down subprocess.", 44)
--- SIGCHLD {si_pid=66055, si_status=0, ...} ---
read(8, "", 262144) = 0
+++ exited with 0 +++
```

`SIGCHLD` + `read(8) = 0` means the server closed its stdout end of the pipe and the child exited cleanly (`si_status=0`).

### strace on the server (alternative view)

Attach to the **child** to see the same exchange from the server’s perspective:

```bash
sudo strace -p 66055 -e trace=read,write -s 2000
```

You should see symmetric calls:

```
read(0,  "{\"method\":\"tools/call\", ...}\n", ...)     ← request arrives on stdin
write(1, "{\"jsonrpc\":\"2.0\",\"id\":2,\"result\":...}\n", ...)  ← response on stdout
```

---

## 7. End-to-End Timeline (One Tool Call)

| Order | Layer | What happens |
|-------|-------|--------------|
| 1 | Host → Terminal | `[3]` prompt sent to Gemini (HTTP/TLS on FD 9) |
| 2 | Gemini → Host | Model returns function call `get_manager(employee_name="Shuaib")` |
| 3 | Host → Terminal | `[4]` log line |
| 4 | **MCP Client → Server** | `write(7, ...)` JSON-RPC `tools/call` |
| 5 | **Server** | Runs `get_manager()` in `org_chart_server.py` |
| 6 | **Server → MCP Client** | `read(8, ...)` JSON-RPC result with `"Alice (VP of Engineering)"` |
| 7 | Host → Terminal | `[5]` and `[6]` log lines |
| 8 | OS | Child exits; host receives `SIGCHLD` |

The LLM never touches the pipe. Only the **host’s MCP client library** reads and writes FD 7/8 (parent) or the server reads/writes FD 0/1 (child).

---

## 8. Parent vs Child: Where to Attach strace

| Attach to | Best for seeing |
|-----------|-----------------|
| **Parent** (`ai_host.py`) | Client-side `tools/call` write + result read; also Gemini TLS noise on another FD |
| **Child** (`org_chart_server.py`) | Server stdin/stdout only — **cleanest MCP view**, no HTTPS |

For learning MCP transport, **strace the child** first. Use the parent when you want to correlate Gemini tool decisions with pipe I/O in one trace.

---

## 9. Quick Reference

```bash
# 1. Process tree
ps f -e -o pid,ppid,cmd | grep python

# 2. Pipes on host (replace PID)
lsof -p <host_pid> | grep -E 'FIFO|pipe'

# 3. Pipes on server
lsof -p <server_pid> | grep FIFO

# 4. Spy on JSON-RPC (server — clearest)
sudo strace -p <server_pid> -e trace=read,write -s 2000

# 5. Spy on JSON-RPC (host — includes Gemini traffic)
sudo strace -p <host_pid> -e trace=read,write -s 2000
```

### Common mistakes

| Mistake | Why it fails |
|---------|--------------|
| Using `netstat` / `ss` for local MCP | stdio uses **pipes**, not TCP ports |
| `print()` debug on server stdout | Breaks JSON-RPC; use **stderr** |
| strace without `-s 2000` | JSON payloads get truncated |
| Script exits before inspection | Add `sleep` or `input()` after handshake |

---

[← MCP Deep Dive](MCP_DEEP_DIVE.md) · [README](../README.md)
