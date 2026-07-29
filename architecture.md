# Architecture — MCP-driven network automation

Two MCP servers, three generations of host, one LangGraph workflow, running entirely on private infrastructure.
Companion documents: [README.md](README.md) · [PROJECT.md](PROJECT.md) · [FILE_ARCHITECTURE.md](FILE_ARCHITECTURE.md)

---

## 1 · Where this sits in the AI stack

![The AI stack](ai_stack.svg)

Four ways to specialise a model for a domain — this project is a **tools** project:

```mermaid
%%{init: {'themeVariables': {'fontSize':'20px'}, 'flowchart': {'nodeSpacing':60,'rankSpacing':70,'padding':14}}}%%
flowchart LR
    P["Prompting<br/>instructions"] --> R["RAG<br/>retrieve knowledge"] --> T["<b>Tools</b><br/>act on the world"] --> F["Fine-tuning<br/>change behaviour"]

    classDef opt fill:transparent,stroke:#7dcfff,stroke-width:2px,color:#7dcfff
    classDef pick fill:transparent,stroke:#f7768e,stroke-width:3px,color:#f7768e
    class P,R,F opt
    class T pick
    linkStyle default stroke:#565f89,stroke-width:2px
```

---

## 2 · Tokens, models, parameters and context

Four terms are easy to confuse. They describe different things.

| Term | What it is | Fixed by | Typical value here |
|---|---|---|---|
| **Token** | a chunk of text, about 4 characters or three-quarters of a word — models read and write tokens, not words | the tokenizer | "configure OSPF on sw3" ≈ 5 tokens |
| **Model** | the trained network that turns a sequence of tokens into a prediction of the next one | training | gpt-oss:20b, qwen2.5:32b, Claude |
| **Parameters** | the learned weights inside the model — roughly, how much it knows and how well it reasons | training; fixed forever | 20B = twenty billion weights, ~13 GB on disk when quantized |
| **Context window** | how many tokens the model can see at once — prompt, tool schemas, tool results and prior turns all share it | architecture and runtime setting | 32K tokens configured for this system |

**Parameters and context are independent.** A 20B model may have a small window; a 7B model may have
a very large one. Parameters describe capability, context describes working memory. A large model
with a truncated window behaves like a capable engineer who keeps losing their notes.

### Everything shares one budget

Each turn, the following are concatenated into the context window:

```
standing rules (BASE_RULES)                      ~300 tokens
lab knowledge (contexts/cml_lab_context.md)      ~400 tokens
specification (specs/cml_mcp_test.md)            ~800 tokens
phase instruction (PHASES entry)                 ~200 tokens
tool schemas for this phase                      ~600-1500 tokens
tool results so far (configs, show output)       ~300-2000 tokens each
```

Tool results dominate. A few device configurations or `show running-config` outputs will exceed a
small window, and the oldest content — the standing rules and the phase instruction — is what gets
dropped first. The symptom is a model that appears to forget its instructions midway through a task.

Two design choices in this system address that directly: **per-phase tool scoping** keeps the schema
section small, and **server-side data handling** (`replace_in_node_config`, parsed neighbour tables
rather than raw screens) keeps large payloads out of the context entirely.

### Runtime setting

Local runtimes do not necessarily use a model's full advertised window. Ollama defaults to a few
thousand tokens unless told otherwise, so the context size is set explicitly:

```python
llm = ChatOllama(model=..., base_url=..., temperature=0, num_ctx=32768)
```

and in the hand-written host:

```python
ollama.chat(model=model, messages=messages, tools=tools,
            options={"num_ctx": 32768})
```

Context consumes GPU memory (the key–value cache), so the value is a trade-off against model size.
On a 24 GB card, 32K tokens alongside a 20B model is comfortable; larger windows spill into system
memory and slow inference considerably.

---

## 3 · System architecture, as built

```mermaid
%%{init: {'themeVariables': {'fontSize':'20px'}, 'flowchart': {'nodeSpacing':60,'rankSpacing':70,'padding':14}}}%%
flowchart TB
    U(["engineer · natural language"])

    subgraph HOSTS["HOSTS"]
        CC["Claude Code<br/>cloud brain"]
        LH["loop_host.py<br/>hand-written loop"]
        LG["lab_build_graph.py<br/>LangGraph workflow"]
    end

    subgraph BRAINS["BRAINS · swappable"]
        AN["Anthropic API"]
        OL["Ollama · local GPU<br/>gpt-oss · qwen"]
    end

    subgraph TOOLS["MCP SERVERS · 35 tools"]
        S1["cml-mcp<br/>22 tools · lab control plane"]
        S2["network-device-mcp<br/>13 tools · device data plane"]
    end

    subgraph NET["NETWORK"]
        CTRL["CML 2.8 controller"]
        DEV["IOS-XE · NX-OS devices"]
    end

    U --> CC & LH & LG
    CC --> AN
    LH --> OL
    LG --> OL
    CC --> S1 & S2
    LH --> S1 & S2
    LG --> S1 & S2
    S1 --> CTRL
    S2 --> DEV
    CTRL --> DEV

    classDef user fill:transparent,stroke:#9ece6a,stroke-width:3px,color:#9ece6a
    classDef host fill:transparent,stroke:#ff9e64,stroke-width:2px,color:#ff9e64
    classDef brain fill:transparent,stroke:#e0af68,stroke-width:2px,color:#e0af68
    classDef mcp fill:transparent,stroke:#7aa2f7,stroke-width:2px,color:#7aa2f7
    classDef net fill:transparent,stroke:#f7768e,stroke-width:2px,color:#f7768e
    class U user
    class CC,LH,LG host
    class AN,OL brain
    class S1,S2 mcp
    class CTRL,DEV net

    style HOSTS fill:transparent,stroke:#ff9e64,stroke-width:1px,color:#ff9e64
    style BRAINS fill:transparent,stroke:#e0af68,stroke-width:1px,color:#e0af68
    style TOOLS fill:transparent,stroke:#7aa2f7,stroke-width:1px,color:#7aa2f7
    style NET fill:transparent,stroke:#f7768e,stroke-width:1px,color:#f7768e
    linkStyle default stroke:#565f89,stroke-width:1.5px
```

**Why two servers, not one:** they sit on different credential and API boundaries — CML uses an admin JWT over REST, devices use SSH logins. One server per auth boundary keeps secrets and blast radius separated.

**Terminology:** the **host** is the application that owns the LLM loop; an **MCP client** is the 1:1 connection object inside it, one per server; a **server** provides tools. The host spawns each server as a child process and speaks JSON-RPC 2.0 over its stdin/stdout.

---

## 4 · The agent loop

```mermaid
%%{init: {'themeVariables': {'fontSize':'20px'}, 'sequence': {'actorFontSize':20,'messageFontSize':17,'noteFontSize':16,'actorMargin':70,'width':190,'height':50}}}%%
sequenceDiagram
    autonumber
    participant U as engineer
    participant H as host
    participant M as model
    participant T as MCP tool
    participant D as device

    Note over H,T: once per session · initialize → tools/list → schemas

    U->>H: "configure OSPF on sw3 and verify"
    H->>M: prompt + tool schemas for this phase only
    M-->>H: tool_call configure_ospf{...}
    H->>U: approval gate · y / n / a
    U-->>H: approve
    H->>T: tools/call over stdio
    T->>T: platforms/nxos.py renders commands
    T->>D: SSH config push
    D-->>T: echo
    T->>T: scan echo → rejected_lines
    T-->>H: structured result
    H->>M: tool result
    M-->>H: tool_call check_ospf_neighbors{...}
    H->>T: tools/call
    T->>D: show ip ospf neighbor
    D-->>T: raw table
    T->>T: parse → {neighbors, full_count, raw}
    T-->>H: structured result
    M-->>H: final answer
    H-->>U: "OSPF up — 2 adjacencies FULL"
```

---

## 5 · The workflow graph

Nine phases. Each is a graph node with a narrow instruction and **only the tools it needs**.

![The nine-phase workflow](workflow_phases.svg)

Two decisions make this reliable:

- **Per-phase tool scoping** — during `day0_bootstrap` the model cannot call `create_lab`, because that tool isn't bound for that phase. Constraints live in the system, not in the wording of a request.
- **Deterministic verification** — after every phase, *code* (not the model) calls read-only tools and prints the facts: topology, config sizes, boot states, interface tables, OSPF/BGP counts.

---

## 6 · Tool inventory

```mermaid
%%{init: {'themeVariables': {'fontSize':'20px'}, 'flowchart': {'nodeSpacing':60,'rankSpacing':70,'padding':14}}}%%
flowchart TB
    subgraph CML["cml-mcp · 22 tools"]
        CR["READ<br/>list_labs · get_lab · get_lab_topology<br/>check_lab_ready · get_node_config<br/>list_node_definitions"]
        CB["BUILD<br/>create_lab · add_node · add_link<br/>apply_day0_config · duplicate_lab"]
        CL["LIFECYCLE<br/>start_lab · stop_lab<br/>start_node · stop_node"]
        CC2["CONFIG<br/>update_node_config<br/>replace_in_node_config · extract_configs"]
        CD["DESTRUCTIVE<br/>wipe_node · set_node_ram<br/>delete_node · delete_lab"]
    end

    subgraph DEV["network-device-mcp · 13 tools"]
        DR["READ<br/>check_reachability · run_show<br/>get_running_config · verify_day0<br/>check_ospf_neighbors · check_bgp_neighbors"]
        DC["CONFIG<br/>send_config · configure_interface<br/>configure_acl · apply_acl · save_config"]
        DP["PROTOCOLS<br/>configure_ospf · configure_bgp"]
    end

    classDef read fill:transparent,stroke:#9ece6a,stroke-width:2px,color:#9ece6a
    classDef write fill:transparent,stroke:#7aa2f7,stroke-width:2px,color:#7aa2f7
    classDef life fill:transparent,stroke:#7dcfff,stroke-width:2px,color:#7dcfff
    classDef conf fill:transparent,stroke:#bb9af7,stroke-width:2px,color:#bb9af7
    classDef danger fill:transparent,stroke:#f7768e,stroke-width:3px,color:#f7768e
    class CR,DR read
    class CB write
    class CL life
    class CC2,DC,DP conf
    class CD danger

    style CML fill:transparent,stroke:#7aa2f7,stroke-width:1px,color:#7aa2f7
    style DEV fill:transparent,stroke:#bb9af7,stroke-width:1px,color:#bb9af7
```

---

## 7 · File map

```
mcp-servers/
│
├── README.md                          install and quick start
├── PROJECT.md                         repository map, call chains, requirements
├── architecture.md / .html            diagrams and design doctrine
├── FILE_ARCHITECTURE.md / .html       component-to-file map
├── TECHNICAL_OVERVIEW.md / .html      background, system, code, outcome
├── ai_stack.svg                       diagram · AI stack
├── workflow_phases.svg                diagram · nine-phase workflow
├── safety_layers.svg                  diagram · safety layers
├── lab_topology.svg                   diagram · machines and network
├── .gitignore                         blocks .env, .venv/, __pycache__/, *.log
│
├── cml-mcp/                           MCP SERVER 1 · lab control plane
│   ├── cml_mcp_server.py              22 tools · _resolve_lab · PROTECTED_LABS
│   ├── day0_templates.py              Jinja bootstrap templates (IOS-XE, NX-OS)
│   ├── test_cml.py                    raw controller connectivity check
│   ├── test_mcp_client.py             minimal MCP host for protocol testing
│   ├── .env                           CML_URL/USER/PASS, DAY0_* (never committed)
│   ├── .env.example                   credential template
│   ├── pyproject.toml · uv.lock       project definition
│   └── README.md                      server documentation and tool table
│
├── network-device-mcp/                MCP SERVER 2 · device data plane
│   ├── device_mcp_server.py           13 tools · _send_config_impl syntax guard
│   ├── platforms/
│   │   ├── __init__.py                PLATFORMS registry
│   │   ├── iosxe.py                   IOS-XE render_* and parse_*
│   │   └── nxos.py                    NX-OS render_* and parse_*
│   ├── test_device_client.py          minimal MCP host for this server
│   ├── .env                           DEVICE_USER/PASS (never committed)
│   ├── .env.example
│   ├── pyproject.toml · uv.lock
│   └── README.md
│
└── local-host/                        HOSTS · the application layer
    ├── hostio.py                      async terminal input (module, not a program)
    ├── loop_host.py                   hand-written ReAct loop
    ├── graph_host.py                  LangGraph prebuilt agent + interrupts
    ├── graph_host_2_2.py              custom StateGraph
    ├── graph_host_2_4.py              + SqliteSaver durable memory
    ├── lab_build_graph.py             nine-phase workflow graph
    ├── contexts/
    │   └── cml_lab_context.md         standing knowledge → system message
    ├── specs/
    │   └── cml_mcp_test.md            target network → phase instruction
    ├── conversations.sqlite           checkpointed threads (git-ignored)
    ├── pyproject.toml · uv.lock
    └── README.md
```


```mermaid
%%{init: {'themeVariables': {'fontSize':'20px'}, 'flowchart': {'nodeSpacing':60,'rankSpacing':70,'padding':14}}}%%
flowchart TB
    subgraph H["local-host/ · the application layer"]
        HIO["hostio.py<br/>async terminal input"]
        LH2["loop_host.py<br/>hand-written ReAct loop"]
        GH["graph_host.py → _2_2 → _2_4<br/>LangGraph progression"]
        LBG["lab_build_graph.py<br/>9-phase workflow"]
        CTX["contexts/*.md<br/>lab knowledge"]
        SPC["specs/*.md<br/>target network"]
    end

    subgraph C["cml-mcp/ · lab control plane"]
        CS["cml_mcp_server.py<br/>22 tools · _resolve_lab · PROTECTED_LABS"]
        DT["day0_templates.py<br/>Jinja · IOS-XE + NX-OS"]
    end

    subgraph N["network-device-mcp/ · device data plane"]
        DS["device_mcp_server.py<br/>13 tools · _send_config_impl guard"]
        PI["platforms/__init__.py<br/>registry"]
        PX["platforms/iosxe.py"]
        PN["platforms/nxos.py"]
    end

    HIO --> LH2 & GH & LBG
    CTX --> LH2 & GH
    SPC --> LBG
    LH2 & GH & LBG --> CS & DS
    CS --> DT
    DS --> PI --> PX & PN

    classDef host fill:transparent,stroke:#ff9e64,stroke-width:2px,color:#ff9e64
    classDef data fill:transparent,stroke:#e0af68,stroke-width:2px,color:#e0af68
    classDef cml fill:transparent,stroke:#7aa2f7,stroke-width:2px,color:#7aa2f7
    classDef dev fill:transparent,stroke:#bb9af7,stroke-width:2px,color:#bb9af7
    class HIO,LH2,GH,LBG host
    class CTX,SPC data
    class CS,DT cml
    class DS,PI,PX,PN dev

    style H fill:transparent,stroke:#ff9e64,stroke-width:1px,color:#ff9e64
    style C fill:transparent,stroke:#7aa2f7,stroke-width:1px,color:#7aa2f7
    style N fill:transparent,stroke:#bb9af7,stroke-width:1px,color:#bb9af7
    linkStyle default stroke:#565f89,stroke-width:1.5px
```

Full per-file breakdown: **[FILE_ARCHITECTURE.md](FILE_ARCHITECTURE.md)**

---

## 8 · Execution walkthrough

What follows is a step-by-step trace of one command — which file runs, which function executes, and
what it produces.

```bash
uv run loop_host.py --model gpt-oss:20b --context contexts/cml_lab_context.md
```

### Step 1 · Imports — `loop_host.py`

```python
from hostio import ask, read_message      # terminal input helpers
from fastmcp import Client                # the MCP client class
from fastmcp.client.transports import StdioTransport
from ollama import Client as OllamaClient # the local model
```

`hostio.py` is a **module, not a program** — it has no `if __name__ == "__main__":` block, so it
cannot be run on its own. It exists to be imported. `loop_host.py` is the entry point.

### Step 2 · Server definitions — `loop_host.py`

```python
SERVERS = {
    "cml":    ("/home/sushil/mcp-servers/cml-mcp", "cml_mcp_server.py"),
    "netdev": ("/home/sushil/mcp-servers/network-device-mcp", "device_mcp_server.py"),
}
```

This is the only place the two servers are named. Everything downstream is generic.

### Step 3 · Spawn the servers — one MCP client per server

```python
clients = {
    name: Client(StdioTransport(command="uv",
                 args=["--directory", directory, "run", script]))
    for name, (directory, script) in SERVERS.items()
}
async with clients["cml"], clients["netdev"]:
```

Entering that context manager performs four actions per server: launch the script as a child
process, connect to its stdin and stdout, send the `initialize` handshake, and hold the pipe open
for the session. The result is one host process with two children:

```
loop_host.py                      the program in your terminal
  ├── cml_mcp_server.py           child · talks to CML over HTTPS
  └── device_mcp_server.py        child · talks to devices over SSH
```

### Step 4 · Collect and merge the tool catalogues

```python
for name, c in clients.items():
    tools = await c.list_tools()              # tools/list over JSON-RPC
    for t in tools:
        routing[t.name] = c                   # remember which client owns this tool
    ollama_tools += to_ollama_tools(tools)    # convert schema to the model's format
```

`routing` is the key structure — the host's dispatch table:

| Tool name | Owning client |
|---|---|
| `list_labs`, `apply_day0_config`, … | cml |
| `configure_ospf`, `check_bgp_neighbors`, … | netdev |

### Step 5 · The loop

```python
user = await read_message()                   # hostio.py handles typing and paste
messages.append({"role": "user", "content": user})

resp = ollama.chat(model=model, messages=messages, tools=ollama_tools)
```

If the reply contains tool calls:

```python
if name not in READ_TOOLS:
    decision = await ask_approval(writes)          # hostio.ask() under the hood
res = await routing[name].call_tool(name, fargs)   # routed to the correct child
messages.append({"role": "tool", "name": name, "content": ...})
```

…then back to `ollama.chat` with the result appended, repeating until the model stops requesting
tools or the step cap is reached.

### Which file does what

| File | Runs as | Role |
|---|---|---|
| `hostio.py` | imported module | reads input; provides `read_message()` and `ask()` |
| `loop_host.py` | the program | HOST: spawns servers, holds two MCP clients, merges tools, runs the loop, gates writes, routes calls |
| `cml_mcp_server.py` | child process | SERVER: 22 tools → virl2_client → CML controller |
| `device_mcp_server.py` | child process | SERVER: 13 tools → Netmiko → devices |
| `contexts/cml_lab_context.md` | read as text | appended to the system prompt |

### The three MCP roles, located in the code

| Role | Where it lives |
|---|---|
| Host | `loop_host.py` — the application: model loop, gates, interface |
| Client | the two `Client(...)` objects **inside** `loop_host.py`, one per server |
| Server | `cml_mcp_server.py` and `device_mcp_server.py` — separate processes |

A host contains clients. Swapping `loop_host.py` for `lab_build_graph.py` changes the host while the
servers remain untouched — which is the practical benefit of the protocol.

### The same trace for the workflow host

`lab_build_graph.py` follows the identical five steps, with three differences:

| Step | `loop_host.py` | `lab_build_graph.py` |
|---|---|---|
| 3 · spawn | `Client(StdioTransport(...))` per server | `MultiServerMCPClient(MCP_CONFIG)` with persistent sessions |
| 4 · catalogue | manual schema conversion and a routing table | `load_mcp_tools()` returns ready-to-bind tools; binding is per phase |
| 5 · loop | one hand-written `while` loop | a compiled graph whose nodes are phases, with a verify-to-fix retry edge |

### One practical consequence

Because the servers are child processes started when the host launches, **editing a server file has
no effect until the host is restarted**. The running child keeps the code it was started with. This
accounts for several apparent bugs during development that were in fact stale processes.

---

## 9 · Process model

```mermaid
%%{init: {'themeVariables': {'fontSize':'20px'}, 'flowchart': {'nodeSpacing':60,'rankSpacing':70,'padding':14}}}%%
flowchart LR
    subgraph W["W11 · 192.168.89.102"]
        OLL["ollama serve :11434"]
    end
    subgraph U["UbuntuPro · 192.168.89.98"]
        HP["host process"]
        C1["child · cml_mcp_server.py"]
        C2["child · device_mcp_server.py"]
    end
    subgraph CM["CML VM · 192.168.89.100"]
        CTL["controller + lab VMs"]
    end

    HP -->|"HTTP /api/chat"| OLL
    HP -->|"stdio JSON-RPC"| C1
    HP -->|"stdio JSON-RPC"| C2
    C1 -->|"HTTPS /api/v0 · JWT"| CTL
    C2 -->|"SSH :22"| CTL

    classDef w fill:transparent,stroke:#e0af68,stroke-width:2px,color:#e0af68
    classDef u fill:transparent,stroke:#ff9e64,stroke-width:2px,color:#ff9e64
    classDef c fill:transparent,stroke:#7aa2f7,stroke-width:2px,color:#7aa2f7
    class OLL w
    class HP,C1,C2 u
    class CTL c

    style W fill:transparent,stroke:#e0af68,stroke-width:1px,color:#e0af68
    style U fill:transparent,stroke:#ff9e64,stroke-width:1px,color:#ff9e64
    style CM fill:transparent,stroke:#7aa2f7,stroke-width:1px,color:#7aa2f7

    linkStyle 0 stroke:#e0af68,stroke-width:2px
    linkStyle 1 stroke:#9ece6a,stroke-width:2px
    linkStyle 2 stroke:#9ece6a,stroke-width:2px
    linkStyle 3 stroke:#7aa2f7,stroke-width:2px
    linkStyle 4 stroke:#f7768e,stroke-width:2px
```

- Servers are **child processes** of the host, launched with `uv run` so each uses its own virtual environment. Editing a server file has no effect until the host restarts — the running process keeps its old code.
- stdio transport requires host and server on the same machine; a remote server would use HTTP/SSE.
- The host holds **no credentials**; each server loads only its own `.env`, from its own directory.

---

## 10 · AI orchestration

Orchestration is the layer that decides **what runs when**: the order of steps, the routing between
model, tools and human, the retry policy, and which capabilities are available at each stage. The
model contributes a decision at each step; orchestration governs everything around it.

```mermaid
%%{init: {'themeVariables': {'fontSize':'21px'}, 'flowchart': {'nodeSpacing':55,'rankSpacing':70,'padding':18}}}%%
flowchart TB
    A["APPLICATION<br/>user interface, input handling"]
    O["ORCHESTRATION<br/>sequence · routing · retries<br/>approvals · tool availability"]
    M["MODEL<br/>chooses the next action"]
    T["TOOLS<br/>two MCP servers"]

    A --> O
    O <--> M
    O --> T
    T --> O

    classDef app fill:transparent,stroke:#ff9e64,stroke-width:2.5px,color:#ff9e64
    classDef orc fill:transparent,stroke:#bb9af7,stroke-width:3.5px,color:#bb9af7
    classDef mod fill:transparent,stroke:#e0af68,stroke-width:2.5px,color:#e0af68
    classDef tls fill:transparent,stroke:#7aa2f7,stroke-width:2.5px,color:#7aa2f7
    class A app
    class O orc
    class M mod
    class T tls
    linkStyle default stroke:#565f89,stroke-width:2.5px
```

### Implemented twice

| Approach | File | What it provides |
|---|---|---|
| Hand-written loop | `local-host/loop_host.py` | sequencing, tool routing across two servers, approval gate, step cap |
| Graph orchestration | `local-host/lab_build_graph.py` | explicit phase order, conditional branching, retry loop, per-phase tool scoping, durable state |

### What orchestration decides, with the code that decides it

**Sequence** — the phase order is declared, not improvised:

```python
g.add_edge(START, selected[0])
for a, b in zip(selected, selected[1:]):
    g.add_edge(a, b)
```

**Branching and retries** — a pure rule, evaluated without the model:

```python
def route_after_verify(state):
    if state.get("aborted") or state["verified"] or state["fix_count"] >= MAX_FIX:
        return "report"
    return "fix"

g.add_conditional_edges("verify", route_after_verify, {"fix": "fix", "report": "report"})
g.add_edge("fix", "verify")        # verify -> fix -> verify, capped at three attempts
```

**Routing** — in the hand-written host, choosing which MCP server owns a call:

```python
res = await routing[name].call_tool(name, fargs)
```

**Capability control** — which tools exist at this step:

```python
subset = [tools_by_name[n] for n in allowed if n in tools_by_name]
llm_with_tools = llm.bind_tools(subset)
```

**Human-in-the-loop** — approval is an orchestration decision, not a model decision:

```python
approved, reason = await gate(calls)
```

### Why it matters here

A single open-ended request to a small model produced unreliable multi-step builds. The same model,
driven by an orchestrator that fixes the order, narrows the tools per step, verifies in code and
retries on failure, completed the full build. The capability came from the orchestration layer, not
from a better prompt or a larger model.

---

## 11 · Prompt engineering

Every turn, the host assembles one message list from five sources and sends it to the model. Those
sources live in different files because they change at different rates — but they all land in the
same context window, in a defined order.

```mermaid
%%{init: {'themeVariables': {'fontSize':'22px'}, 'flowchart': {'nodeSpacing':50,'rankSpacing':70,'padding':18}}}%%
flowchart TB
    R["standing rules<br/>BASE_RULES / SYSTEM_PROMPT<br/>changes rarely"]
    C["lab knowledge<br/>contexts/cml_lab_context.md<br/>changes when the lab changes"]
    S["target network<br/>specs/cml_mcp_test.md<br/>changes per build"]
    I["phase instruction<br/>PHASES table entry<br/>changes every phase"]
    T["tool descriptions<br/>docstrings on each mcp.tool<br/>only this phase's tools"]
    H["conversation so far<br/>assistant replies + tool results"]

    R --> CTX
    C --> CTX
    S --> CTX
    I --> CTX
    T --> CTX
    H --> CTX

    CTX["CONTEXT WINDOW<br/>system message · user message<br/>tool schemas · prior turns"]
    CTX --> M["model decides the next tool call"]

    classDef rules fill:transparent,stroke:#e0af68,stroke-width:2.5px,color:#e0af68
    classDef data fill:transparent,stroke:#7dcfff,stroke-width:2.5px,color:#7dcfff
    classDef tool fill:transparent,stroke:#7aa2f7,stroke-width:2.5px,color:#7aa2f7
    classDef ctx fill:transparent,stroke:#bb9af7,stroke-width:3.5px,color:#bb9af7
    classDef out fill:transparent,stroke:#9ece6a,stroke-width:3px,color:#9ece6a
    class R,I rules
    class C,S,H data
    class T tool
    class CTX ctx
    class M out
    linkStyle default stroke:#565f89,stroke-width:2px
```

### Techniques used, and where they live

| Technique | Purpose | Location |
|---|---|---|
| Role / system prompt | establishes the agent's job and standing rules | `BASE_RULES` in `lab_build_graph.py`; `SYSTEM_PROMPT` in the other hosts |
| Constraint prompting | forbids known failure behaviours ("copy values verbatim", "never invent arguments") | same constants |
| Task decomposition | one narrow instruction per phase instead of one large task | the `instruction` key of each `PHASES` entry |
| Tool descriptions | tells the model what a tool does and when to use it | docstrings under every `@mcp.tool()` in both servers |
| Context injection | supplies device inventory and operational rules without repeating them per request | `contexts/*.md`, loaded via `--context` |
| Structured output | makes a reply machine-readable | the verify phase ends `VERDICT: PASS` or `VERDICT: FAIL`, parsed in `make_phase_node()` |
| Negative instruction | closes an escape hatch the model was taking | "An existing lab is NOT a reason to stop — resume at step 3" |
| Tool scoping | removes irrelevant options entirely | `tools` key of each `PHASES` entry, bound with `llm.bind_tools(subset)` |

### Examples of instruction changes and the failures they fixed

| Rule added | Behaviour it corrected |
|---|---|
| copy user-specified values verbatim | ACL renamed and its rules rewritten by the model |
| do not pass username, password, domain, ntp or dns | invented credentials overwrote the configured defaults |
| refer to the lab by title, never by UUID | 36-character identifiers were mis-copied |
| never repeat a failed call with identical arguments | the same rejected command pushed sixteen times |
| do only what this phase asks | the bootstrap phase began re-creating the lab |
| an existing lab means resume, not stop | the build phase exited on finding its own lab |
| host is the management IP, never a device name | several turns wasted guessing identifiers |


### Standing context versus per-task specification

Two different files feed the model, with different lifetimes:

| File | Kind of knowledge | Slot it occupies | Changes when |
|---|---|---|---|
| `contexts/cml_lab_context.md` | standing — what exists, what is forbidden | appended to the **system message**, present in every turn | the lab or the operating rules change |
| `specs/cml_mcp_test.md` | per task — what to build this time | prefixed to the **phase instruction** in the user message | a different network is required |

The context file is loaded with `--context` and concatenated into the system prompt:

```python
system += "\n\n# Lab context\n" + ctx.read_text()
```

This is why a request such as "check OSPF on sw3" resolves without an address being supplied — the
inventory reached the model through the system message rather than the request.

Which hosts load it:

| Host | Standing context | Task specification |
|---|---|---|
| `loop_host.py` | `--context` | supplied in conversation |
| `graph_host.py`, `graph_host_2_2.py`, `graph_host_2_4.py` | `--context` | supplied in conversation |
| `lab_build_graph.py` | `--context` | `--spec` |

The context file also carries operating rules that no specification contains — never modify
Loopback0 on a running device, never save configuration without instruction, never apply an ACL to a
management interface. Those belong to the environment rather than to any single build, which is why
they live in the standing context.

### The limit of prompting

Instructions steer behaviour; they do not enforce it. When a model repeatedly sent IOS-XE syntax to
an NX-OS device, additional wording did not stop it — a syntax guard inside the tool did. The same
applies to phase discipline: the reliable fix was not a better sentence but removing the unwanted
tools from that phase's tool set.

**Prompting sets intent; code sets limits. Anything that must never happen belongs in code.**

---

## 12 · Safety design

![Safety layers](safety_layers.svg)

| Layer | Mechanism | Example |
|---|---|---|
| tool design | dangerous sequences are atomic | `set_node_ram` embeds stop-check → extract → verify → wipe → patch |
| tool design | bulk data stays server-side | `replace_in_node_config` edits a 15 KB config without it entering the model's context |
| tool design | human-readable identifiers | every lab tool accepts a **title**, because models mis-copy 36-char UUIDs |
| server guard | platform syntax | IOS-XE commands are refused before an SSH session to an NX-OS device is opened |
| server guard | protected resources | `PROTECTED_LABS` blocks deletion regardless of prompt or `confirm=true` |
| host gate | approval on writes | every config change shown as `[WRITE] tool(args)` before it runs |
| host gate | runaway detection | identical failing write 3× → auto-denied with a corrective message |
| everywhere | errors as data | tools return `{"error": …, "available": […]}` so the model self-corrects |

**Honest boundary:** MCP is a *convenience* boundary, not a security boundary. An agent with shell access on the same machine can read the `.env` files directly. Real credential isolation needs an OS boundary — a separate user, or a secrets manager.

---

## 13 · Design doctrine — earned, not assumed

1. **Encode dangerous sequences as one tool.** If steps must not be reordered, they must not be separate tools.
2. **Never make a model handle opaque identifiers.** UUIDs get mangled; accept names and resolve server-side.
3. **Never name a tool parameter `config`.** LangChain reserves that keyword and silently drops the value.
4. **Tools must never raise.** A crash teaches the model nothing; a structured error with the valid options teaches it everything.
5. **Keep bulk data out of the model.** Server-side find/replace beats full-text round-trips — otherwise the agent will route around the tool entirely.
6. **Scope tools per phase.** The cheapest way to stop a small model wandering is to not give it the option.
7. **Verify in code, not in prose.** A model can claim success; a `show` command run by your own code cannot.
8. **Docstrings are the agent-facing API.** Usage order, warnings and refusal rules belong there.
9. **Reads may repeat; writes may not.** Polling is legitimate — a runaway guard that blocks it breaks boot waits.
10. **Restart after editing a server.** The running child process keeps its old code — the most common false bug in this project.

---

## 14 · Measured results

Identical tasks, identical tools, different brains:

| Brain | Outcome |
|---|---|
| Claude (Claude Code) | drove the whole multi-phase build reliably |
| gpt-oss:20b (local) | executes single tools well; on long builds forgets phase boundaries, mangles UUIDs, occasionally emits invalid JSON — workable **with** the guard rails above |
| qwen3-coder:30b | emitted tool calls as plain text rather than structured calls — unreliable |
| deepseek-coder-v2:16b | no tool-calling support |

**Final build achieved on local inference:** empty controller → 5-node topology → day-0 bootstrap → boot → six point-to-point interfaces → **6 OSPF adjacencies FULL** → **6 eBGP sessions Established over loopback peering**, with a human approving every write.

**Conclusion:** on-prem agentic network automation is viable today, provided the system is engineered for a weaker brain — small phases, few tools per phase, human-readable identifiers, deterministic verification, and guards that make wrong actions impossible rather than merely discouraged.
