# File-level architecture — every component and the file that implements it

A map from *concept* → *file* → *function*. Use it to answer "where does that actually live in your code?"

---

## 1. Master view — which file plays which role

```mermaid
%%{init: {'themeVariables': {'fontSize':'20px'}, 'flowchart': {'nodeSpacing':70,'rankSpacing':80,'padding':16}}}%%
flowchart TB
    U(["engineer types a request"])

    L1["LAYER 1 — HOST FILES<br/>hostio.py — terminal input<br/>loop_host.py — hand-written loop<br/>graph_host.py / _2_2 / _2_4 — LangGraph<br/>lab_build_graph.py — 9-phase workflow"]

    L2["LAYER 2 — INPUT DATA<br/>contexts/cml_lab_context.md — lab knowledge<br/>specs/cml_mcp_test.md — target network"]

    L3["LAYER 3 — BRAIN<br/>Ollama 192.168.89.102:11434<br/>Anthropic API (Claude Code only)"]

    S1["cml-mcp/cml_mcp_server.py<br/>22 tools<br/>+ day0_templates.py"]
    S2["network-device-mcp/device_mcp_server.py<br/>13 tools<br/>+ platforms/iosxe.py · nxos.py"]

    T1["virl2_client<br/>HTTPS + JWT"]
    T2["Netmiko<br/>SSH :22"]

    I1["CML 2.8 controller<br/>192.168.89.100"]
    I2["r1 · r2 IOS-XE<br/>sw3 NX-OS"]

    U --> L1
    L2 --> L1
    L1 <--> L3
    L1 -->|"stdio JSON-RPC"| S1
    L1 -->|"stdio JSON-RPC"| S2
    S1 --> T1 --> I1
    S2 --> T2 --> I2
    I1 --> I2

    classDef user fill:transparent,stroke:#9ece6a,stroke-width:3px,color:#9ece6a
    classDef host fill:transparent,stroke:#ff9e64,stroke-width:2px,color:#ff9e64
    classDef data fill:transparent,stroke:#e0af68,stroke-width:2px,color:#e0af68
    classDef brain fill:transparent,stroke:#e0af68,stroke-width:2px,color:#e0af68
    classDef mcp fill:transparent,stroke:#7aa2f7,stroke-width:2px,color:#7aa2f7
    classDef lib fill:transparent,stroke:#7dcfff,stroke-width:2px,color:#7dcfff
    classDef infra fill:transparent,stroke:#f7768e,stroke-width:2px,color:#f7768e
    class U user
    class L1 host
    class L2 data
    class L3 brain
    class S1,S2 mcp
    class T1,T2 lib
    class I1,I2 infra
    linkStyle default stroke:#565f89,stroke-width:2px
```

## 1b. The file tree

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
%%{init: {'themeVariables': {'fontSize':'19px'}, 'flowchart': {'nodeSpacing':22,'rankSpacing':90,'padding':12}}}%%
flowchart LR
    ROOT["mcp-servers/"]

    ROOT --> DOCS["docs"]
    DOCS --> D1["README.md"]
    DOCS --> D2["PROJECT.md"]
    DOCS --> D3["architecture.md / .html"]
    DOCS --> D4["FILE_ARCHITECTURE.md"]

    ROOT --> CML["cml-mcp/"]
    CML --> C1["cml_mcp_server.py"]
    CML --> C2["day0_templates.py"]
    CML --> C3["test_cml.py"]
    CML --> C4["test_mcp_client.py"]
    CML --> C5[".env / .env.example"]

    ROOT --> NET["network-device-mcp/"]
    NET --> N1["device_mcp_server.py"]
    NET --> N2["platforms/__init__.py"]
    NET --> N3["platforms/iosxe.py"]
    NET --> N4["platforms/nxos.py"]
    NET --> N5["test_device_client.py"]
    NET --> N6[".env / .env.example"]

    ROOT --> LOC["local-host/"]
    LOC --> H1["hostio.py"]
    LOC --> H2["loop_host.py"]
    LOC --> H3["graph_host.py"]
    LOC --> H4["graph_host_2_2.py"]
    LOC --> H5["graph_host_2_4.py"]
    LOC --> H6["lab_build_graph.py"]
    LOC --> H7["contexts/cml_lab_context.md"]
    LOC --> H8["specs/cml_mcp_test.md"]
    LOC --> H9["conversations.sqlite"]

    classDef root fill:transparent,stroke:#9ece6a,stroke-width:3px,color:#9ece6a
    classDef dir fill:transparent,stroke:#7dcfff,stroke-width:2px,color:#7dcfff
    classDef cmlf fill:transparent,stroke:#7aa2f7,stroke-width:2px,color:#7aa2f7
    classDef netf fill:transparent,stroke:#bb9af7,stroke-width:2px,color:#bb9af7
    classDef hostf fill:transparent,stroke:#ff9e64,stroke-width:2px,color:#ff9e64
    classDef docf fill:transparent,stroke:#e0af68,stroke-width:2px,color:#e0af68
    class ROOT root
    class DOCS,CML,NET,LOC dir
    class C1,C2,C3,C4,C5 cmlf
    class N1,N2,N3,N4,N5,N6 netf
    class H1,H2,H3,H4,H5,H6,H7,H8,H9 hostf
    class D1,D2,D3,D4 docf
    linkStyle default stroke:#565f89,stroke-width:1.5px
```

---

## 2. Layer 1 — the hosts, file by file

### 2.1 `local-host/hostio.py` — terminal input (shared by all hosts)

| Element | Purpose |
|---|---|
| `PromptSession(multiline=True, key_bindings=_kb)` | prompt_toolkit session: history, line editing |
| `@_kb.add("enter")` → `_submit` | plain Enter **sends** the message |
| `@_kb.add("escape","enter")` / `@_kb.add("c-j")` → `_newline` | Alt+Enter / Ctrl+J insert a newline |
| `async read_message()` | returns one (possibly multi-line) message; `None` on exit/EOF |
| `async ask(prompt)` | single-line question used by approval gates |
| `FileHistory(~/.mcp_host_history)` | history survives restarts |

Both functions are **async** because the hosts run inside an asyncio event loop — the sync prompt_toolkit API would try to start a second loop and crash.

### 2.2 `local-host/loop_host.py` — the hand-written host

| Element | Role in the architecture |
|---|---|
| `SERVERS` dict | which server scripts to spawn, and from which project directory |
| `Client(StdioTransport(command="uv", args=[...]))` | **one MCP client per server** — each server runs in its own uv environment |
| `to_ollama_tools()` | converts MCP tool schemas → Ollama function-calling format |
| `routing` dict | tool name → owning client (this is the host's job: routing) |
| `messages` list | the conversation = the model's short-term memory |
| main `while` loop | the ReAct loop: model → tool calls → results → model |
| `MAX_STEPS_PER_TURN` | stops an endless turn |
| `READ_TOOLS` set | reads auto-run; writes go to the gate |
| `ask_approval()` | y / n / a human gate |
| `history` deque + `REPEAT_LIMIT` | runaway guard: same failing write 3× is auto-denied |
| `parse_text_tool_calls()` | fallback for models that emit tool calls as XML text instead of structured calls |
| `SYSTEM_PROMPT` | behaviour rules (copy values verbatim, verify, never re-push after a structured tool) |

### 2.3 `local-host/graph_host.py` — LangGraph, prebuilt agent

| Element | Role |
|---|---|
| `MultiServerMCPClient(MCP_CONFIG)` + `client.session(...)` | persistent sessions — servers spawn **once**, not per tool call |
| `load_mcp_tools(session)` | MCP tools arrive already in LangChain form (no manual schema conversion) |
| `ChatOllama(model=..., base_url=..., temperature=0)` | the brain |
| `create_react_agent(llm, tools, prompt=..., checkpointer=..., interrupt_before=["tools"])` | the whole agent loop in one call, **paused before every tool batch** |
| `MemorySaver()` | in-RAM checkpointer (required for interrupts) |
| `gate()` | inspects the pending batch; auto-approves reads, asks on writes |
| `agent.aupdate_state(..., as_node="tools")` | injects a denial back as a tool result so the model reacts instead of crashing |

### 2.4 `local-host/graph_host_2_2.py` — the hand-built graph

| Element | Role |
|---|---|
| `class State(TypedDict)` with `Annotated[list, add_messages]` | graph state; the reducer appends messages instead of replacing |
| `agent_node()` | calls the LLM, returns its message |
| `tools_node()` | runs the requested tools **through the gate** |
| `route()` | conditional edge: tool calls present → `tools`, else → `END` |
| `StateGraph` + `add_edge` / `add_conditional_edges` / `compile()` | the explicit topology |

### 2.5 `local-host/graph_host_2_4.py` — durable memory

Same as 2.2, plus:

| Element | Role |
|---|---|
| `AsyncSqliteSaver.from_conn_string(args.db)` | checkpoints written to `conversations.sqlite` |
| `g.compile(checkpointer=saver)` | the graph persists every step |
| `--thread` | memory key; the same thread resumes the same conversation after a restart |
| `agent.aget_state(config)` | used to detect a fresh thread and seed the system prompt once |

### 2.6 `local-host/lab_build_graph.py` — the workflow graph (capstone)

| Element | Role |
|---|---|
| `PHASES` list of dicts | **the whole workflow definition**: name, instruction, allowed tools, step budget, summary type |
| `FIX_PHASE` | the remediation node used by the verify→fix loop |
| `class BuildState(TypedDict)` | messages, spec, phase, fix_count, verified, aborted |
| `parse_spec()` | extracts lab title + device list (name, mgmt IP, platform) from the spec markdown |
| `summarize()` | after each phase, calls read-only tools **directly in code** and prints facts |
| `make_runner()` → `run_phase()` | the sub-agent; binds **only that phase's tools** via `llm.bind_tools(subset)` |
| `gate()` inside the runner | approval + runaway guard (reads exempt, so polling works) |
| `make_phase_node()` | turns a PHASES entry into a graph node |
| `route_after_verify()` | PASS → report; FAIL → fix (up to `MAX_FIX`) |
| `--phases`, `--list-phases` | run any subset of the pipeline |
| `aborted` flag | one abort skips every remaining phase |

---

## 3. Layer 4 — MCP server 1: `cml-mcp/cml_mcp_server.py`

### 3.1 Infrastructure inside the file

| Element | Purpose |
|---|---|
| `mcp = FastMCP("cml")` | the server object; `mcp.run()` serves JSON-RPC on stdio |
| `cml()` | lazy singleton — connects to CML on first tool call, caches the JWT |
| `_resolve_lab(lab_ref)` | accepts a lab **title or** id; returns the Lab object |
| `_norm(s)` | normalises typographic hyphens / non-breaking spaces before matching titles |
| `_get_or_create_interface()` | finds an interface by label, creating slots on demand; returns the real names on failure |
| `PROTECTED_LABS` | names `delete_lab` refuses to delete |
| `load_dotenv(Path(__file__).parent/".env")` | credentials from the server's own directory |
| `logging.basicConfig(filename=...)` | INFO log to file; stdout stays clean for the protocol |

### 3.2 The 22 tools

| # | Tool | Group | Notes |
|---|---|---|---|
| 1 | `list_labs` | read | id, title, state, node count |
| 2 | `get_lab` | read | node detail: type, state, ram, cpus |
| 3 | `get_lab_topology` | read | nodes + interfaces + every link |
| 4 | `check_lab_ready` | read | per-node boot state (non-blocking; poll it) |
| 5 | `get_node_config` | read | day-0 config text |
| 6 | `list_node_definitions` | read | valid node types on this controller |
| 7 | `create_lab` | build | |
| 8 | `add_node` | build | label, node_definition, x/y |
| 9 | `add_link` | build | full interface labels; creates interfaces on demand |
| 10 | `apply_day0_config` | build | calls `day0_templates.render_day0()` |
| 11 | `duplicate_lab` | build | download → import |
| 12 | `start_lab` | lifecycle | `wait=False` |
| 13 | `stop_lab` | lifecycle | |
| 14 | `start_node` | lifecycle | single node |
| 15 | `stop_node` | lifecycle | single node |
| 16 | `update_node_config` | config | full replacement; parameter is **`config_text`** (never `config` — reserved by LangChain) |
| 17 | `replace_in_node_config` | config | server-side find/replace so large configs never pass through the model |
| 18 | `extract_configs` | config | pull running configs into the lab definition |
| 19 | `wipe_node` | destructive | confirm-gated |
| 20 | `set_node_ram` | destructive | atomic: stop-check → extract → verify → wipe → patch |
| 21 | `delete_node` | destructive | |
| 22 | `delete_lab` | destructive | confirm-gated **and** blocked by `PROTECTED_LABS` |

### 3.3 `cml-mcp/day0_templates.py`

| Element | Purpose |
|---|---|
| `IOSXE_DAY0` (Jinja Template) | hostname, aaa, local user, SSH, `ip http server`/`secure-server`, `restconf`, `netconf-yang`, Loopback0, Gi1 mgmt IP, default route, NTP, vty |
| `NXOS_DAY0` (Jinja Template) | hostname, `feature nxapi/netconf/restconf/scp/sftp`, user with **type-5 hash**, mgmt0 in the management VRF, VRF default route, loopback0, nxapi, netconf timeouts |
| `render_day0(...)` | fills the template; splits `mgmt_cidr` into address + mask/prefix with `ipaddress`; raises a clear error if the NX-OS hash is missing |

---

## 4. Layer 4 — MCP server 2: `network-device-mcp/device_mcp_server.py`

### 4.1 Infrastructure inside the file

| Element | Purpose |
|---|---|
| `mcp = FastMCP("netdev")` | the server |
| `_connect(host, platform)` | opens a Netmiko session; returns `(conn, None)` or `(None, error_dict)`; reports missing credentials clearly |
| `_send_config_impl()` | **single choke point for all config**: platform-syntax guard → push → scan echo → `rejected_lines` |
| `_run_show_impl()` | shared read path |
| platform-syntax guard | refuses IOS-XE syntax to NX-OS (`exit-address-family`, ` mask `, `bgp router-id`) and NX-OS syntax to IOS-XE (`feature `, `vrf context`) |
| `_err_markers` | `% `, error, invalid, overlap, cannot, failed, denied — deliberately broad |
| `PLATFORMS` (imported) | the driver registry |

### 4.2 The 13 tools

| # | Tool | Group | Calls |
|---|---|---|---|
| 1 | `check_reachability` | read | raw TCP :22 probe (no credentials needed) |
| 2 | `run_show` | read | `_run_show_impl`; refuses non-`show` commands |
| 3 | `get_running_config` | read | full or `| section` filtered |
| 4 | `verify_day0` | read | SSH login, hostname, Loopback0, restconf/netconf(/nxapi) |
| 5 | `check_ospf_neighbors` | read | `drv.SHOW_OSPF_NEIGHBORS` + `drv.parse_ospf_neighbors`; returns parsed **and** raw |
| 6 | `check_bgp_neighbors` | read | `drv.SHOW_BGP_SUMMARY` + `drv.parse_bgp_summary` |
| 7 | `send_config` | write | free-form escape hatch (guarded) |
| 8 | `configure_interface` | write | `drv.render_interface` → push → self-verify |
| 9 | `configure_ospf` | write | `drv.render_ospf` |
| 10 | `configure_bgp` | write | `drv.render_bgp` (supports `update_source`, `ebgp_multihop`) |
| 11 | `configure_acl` | write | standard/extended; `replace=true` = atomic redefine; self-verifies |
| 12 | `apply_acl` | write | bind ACL to an interface in/out |
| 13 | `save_config` | write | `copy run start` — only after verification |

### 4.3 `platforms/` — the vendor abstraction

`platforms/__init__.py`
```python
PLATFORMS = {"ios-xe": iosxe, "nxos": nxos}
```

Both modules expose the **same names**, so `device_mcp_server.py` never contains vendor syntax:

| Symbol | `iosxe.py` | `nxos.py` |
|---|---|---|
| `NETMIKO_DEVICE_TYPE` | `cisco_xe` | `cisco_nxos` |
| `SHOW_OSPF_NEIGHBORS` / `SHOW_BGP_SUMMARY` | `show ip ospf neighbor` / `show ip bgp summary` | same strings, different parsers |
| `config_section_command()` | `| section X` | `| section 'X'` |
| `render_interface()` | interface, description, `ip address A M`, `no shutdown` | **+ `no switchport`** on Ethernet ports |
| `render_ospf()` | `router ospf N` / `ip ospf N area A` | **`feature ospf`** / `ip router ospf N area A` |
| `render_bgp()` | `bgp router-id`, `network X mask Y`, `neighbor X activate`, `exit-address-family` | **`feature bgp`**, `router-id`, CIDR `network`, nested per-neighbor `address-family` |
| `parse_ospf_neighbors()` | regex handling `FULL/DR` **and** p2p `FULL/ -` | same |
| `parse_bgp_summary()` | Established = last column is a number | same |

---

## 5. Complete call chains — file by file

### 5.1 A read: *"show me the CML labs"*

```mermaid
%%{init: {'themeVariables': {'fontSize':'20px'}, 'sequence': {'actorFontSize':20,'messageFontSize':17,'noteFontSize':16,'actorMargin':75,'width':200,'height':52}}}%%
sequenceDiagram
    participant U as user
    participant HIO as hostio.py
    participant H as loop_host.py
    participant O as Ollama
    participant S as cml_mcp_server.py
    participant V as virl2_client
    participant C as CML

    U->>HIO: types the request
    HIO-->>H: read_message() returns the text
    H->>O: messages + tool schemas (to_ollama_tools)
    O-->>H: tool_call list_labs{}
    H->>H: name in READ_TOOLS -> no gate
    H->>S: tools/call list_labs (stdio JSON-RPC)
    S->>V: cml().all_labs()
    V->>C: GET /api/v0/labs  (Bearer JWT)
    C-->>V: lab list
    V-->>S: Lab objects
    S-->>H: [{id,title,state,node_count}, ...]
    H->>O: tool result
    O-->>H: final answer
    H-->>U: printed table
```

### 5.2 A write: *"configure OSPF on sw3"*

```mermaid
%%{init: {'themeVariables': {'fontSize':'20px'}, 'sequence': {'actorFontSize':20,'messageFontSize':17,'noteFontSize':16,'actorMargin':75,'width':200,'height':52}}}%%
sequenceDiagram
    participant H as lab_build_graph.py
    participant O as Ollama
    participant D as device_mcp_server.py
    participant NX as platforms/nxos.py
    participant N as Netmiko
    participant SW as sw3

    H->>O: phase instruction + ONLY day2_ospf tools
    O-->>H: configure_ospf{host,platform:nxos,...}
    H->>H: gate() -> not a READ tool -> ask human
    Note over H: "approve? [y/n/a]" -> y
    H->>D: tools/call configure_ospf
    D->>NX: render_ospf(1,"10.1.0.193","0",[...])
    NX-->>D: ["feature ospf","router ospf 1","  router-id ...", ...]
    D->>D: _send_config_impl -> platform guard passes
    D->>N: send_config_set(commands)
    N->>SW: SSH config session
    SW-->>N: device echo
    N-->>D: output
    D->>D: scan echo -> rejected_lines
    D-->>H: {commands_sent, echo, rejected_lines}
    H->>H: summarize("routing") calls check_ospf_neighbors in CODE
    H-->>H: prints "sw3 OSPF FULL: 2"
```

### 5.3 Bootstrap: *day0 for one device*

```
lab_build_graph.py  (phase day0_bootstrap, tools = get_lab_topology, apply_day0_config)
        │  model emits apply_day0_config{lab_id:"cml-mcp-test", node_label:"sw3",
        │                                platform:"nxos", hostname:"sw3",
        │                                mgmt_cidr:"192.168.89.193/24", ...}
        ▼
cml_mcp_server.py :: apply_day0_config()
        ├── username/password/nxos_hash  ← os.environ (from cml-mcp/.env)
        ├── render_day0(...)             → day0_templates.py
        │        └── NXOS_DAY0.render(...)  (type-5 hash, mgmt VRF, features)
        ├── _resolve_lab("cml-mcp-test")    → title, not UUID
        ├── state check: DEFINED_ON_CORE or STOPPED
        └── node.configuration = config    → virl2_client → CML controller
        ▼
returns {label, platform, config_length, rendered_config}
        ▼
lab_build_graph.py :: summarize("day0")
        └── calls get_node_config per device and prints hostname + mgmt IP found
```

---

## 6. Where secrets live (per file)

| File | Holds | Notes |
|---|---|---|
| `cml-mcp/.env` | `CML_URL`, `CML_USER`, `CML_PASS`, `DAY0_USER`, `DAY0_PASS`, `DAY0_PASS_HASH_NXOS` | mode 600, git-ignored |
| `network-device-mcp/.env` | `DEVICE_USER`, `DEVICE_PASS` | mode 600, git-ignored |
| `*/.env.example` | placeholders only | committed |
| hosts (`loop_host.py`, `graph_host*.py`, `lab_build_graph.py`) | **nothing** | hosts never see credentials — that's the boundary |

Each server loads `.env` from **its own directory** (`Path(__file__).parent`), so it works regardless of where the host launches it from.

---

## 7. Process model — what runs where

```mermaid
%%{init: {'themeVariables': {'fontSize':'20px'}, 'flowchart': {'nodeSpacing':60,'rankSpacing':75,'padding':16}}}%%
flowchart LR
    subgraph W11["W11 — 192.168.89.102"]
        OLLAMA["ollama serve :11434<br/>models on disk, layers in 24 GB VRAM"]
    end
    subgraph UB["UbuntuPro VM — 192.168.89.98"]
        HOST["host process<br/>(lab_build_graph.py)"]
        P1["child process<br/>uv run cml_mcp_server.py"]
        P2["child process<br/>uv run device_mcp_server.py"]
    end
    subgraph CMLVM["CML VM — 192.168.89.100"]
        CTRL["CML controller + lab VMs"]
    end

    HOST -->|"HTTP /api/chat"| OLLAMA
    HOST -->|"stdin/stdout JSON-RPC"| P1
    HOST -->|"stdin/stdout JSON-RPC"| P2
    P1 -->|"HTTPS /api/v0"| CTRL
    P2 -->|"SSH :22"| CTRL

    classDef w fill:transparent,stroke:#e0af68,stroke-width:2px,color:#e0af68
    classDef u fill:transparent,stroke:#ff9e64,stroke-width:2px,color:#ff9e64
    classDef c fill:transparent,stroke:#7aa2f7,stroke-width:2px,color:#7aa2f7
    class OLLAMA w
    class HOST,P1,P2 u
    class CTRL c
    style W11 fill:transparent,stroke:#e0af68,stroke-width:1px,color:#e0af68
    style UB fill:transparent,stroke:#ff9e64,stroke-width:1px,color:#ff9e64
    style CMLVM fill:transparent,stroke:#7aa2f7,stroke-width:1px,color:#7aa2f7
    linkStyle default stroke:#565f89,stroke-width:2px
```

Consequences worth stating in an interview:

- The servers are **child processes of the host**, spawned via `uv run` so each uses its own virtual environment. Editing a server file has no effect until the host restarts (or reconnects) — the running process keeps its old code.
- stdio transport means host and server must be on the same machine; a remote server would use HTTP/SSE instead.
- The host holds no credentials; each server holds only the ones for its own domain.

---

## 8. One-page cheat sheet

| Question | File | Function/Symbol |
|---|---|---|
| Where is the agent loop? | `loop_host.py` | the `for _ in range(MAX_STEPS_PER_TURN)` block |
| Where is the graph defined? | `lab_build_graph.py` | `PHASES` table + `StateGraph` wiring in `main()` |
| Where is human approval? | all hosts | `gate()` / `ask_approval()` + `hostio.ask()` |
| Where are tools declared? | `cml_mcp_server.py`, `device_mcp_server.py` | `@mcp.tool()` functions |
| Where is vendor syntax? | `platforms/iosxe.py`, `platforms/nxos.py` | `render_*` functions |
| Where is screen-scraping? | same two files | `parse_ospf_neighbors`, `parse_bgp_summary` |
| Where are bootstrap configs? | `day0_templates.py` | `IOSXE_DAY0`, `NXOS_DAY0`, `render_day0()` |
| Where is the safety guard? | `device_mcp_server.py` | top of `_send_config_impl()` |
| Where is delete protection? | `cml_mcp_server.py` | `PROTECTED_LABS` + check in `delete_lab()` |
| Where is memory? | `graph_host_2_4.py` | `AsyncSqliteSaver` + `--thread` |
| Where is verification? | `lab_build_graph.py` | `summarize()` — runs in code, not via the model |
| Where does the model learn my lab? | `contexts/cml_lab_context.md` | injected into the system prompt |
| What defines the target network? | `specs/cml_mcp_test.md` | topology, day-0, day-1, day-2 sections |
