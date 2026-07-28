# Technical overview — MCP-driven network automation

An agentic system that provisions and configures Cisco network labs from natural-language
specifications, running entirely on private infrastructure with no cloud dependency.

Three parts:
1. **Background** — where this technology sits in the AI stack
2. **The system** — architecture, workflow and safety design
3. **The code** — what every file contributes

Companion documents: [README.md](README.md) · [architecture.md](architecture.md) · [FILE_ARCHITECTURE.md](FILE_ARCHITECTURE.md)

---

# Part 1 — Background

## 1.1 Where agents sit in the AI stack

```mermaid
%%{init: {'themeVariables': {'fontSize':'21px'}, 'flowchart': {'nodeSpacing':60,'rankSpacing':80,'padding':16}}}%%
flowchart TB
    AI["Artificial Intelligence"]
    ML["Machine Learning<br/>learns from data"]
    DL["Deep Learning<br/>neural networks"]
    TR["Transformers<br/>self-attention, 2017"]
    LLM["Large Language Models<br/>next-token prediction"]
    GEN["Generative AI"]
    AG["Agents<br/>LLM + tools + loop<br/>this system"]

    AI --> ML --> DL --> TR --> LLM --> GEN --> AG

    classDef l1 fill:transparent,stroke:#7aa2f7,stroke-width:2.5px,color:#7aa2f7
    classDef l2 fill:transparent,stroke:#9ece6a,stroke-width:2.5px,color:#9ece6a
    classDef l3 fill:transparent,stroke:#e0af68,stroke-width:2.5px,color:#e0af68
    classDef l4 fill:transparent,stroke:#bb9af7,stroke-width:3px,color:#bb9af7
    class AI,ML l1
    class DL,TR l2
    class LLM,GEN l3
    class AG l4
    linkStyle default stroke:#565f89,stroke-width:2px
```

| Term | Definition |
|---|---|
| Artificial Intelligence | Any system performing tasks that would be called intelligent. |
| Machine Learning | Systems that learn rules from data rather than being programmed with them. |
| Deep Learning | Machine learning with many-layered neural networks; the model learns its own features. |
| Transformer | The architecture behind modern language models — self-attention plus parallel training. |
| Large Language Model | A transformer trained on large text corpora to predict the next token. |
| Generative AI | Models that produce new content rather than only classifying existing content. |
| Agent | A language model given tools, memory and a control loop so it can take actions. |

## 1.2 How a language model is produced

```mermaid
%%{init: {'themeVariables': {'fontSize':'21px'}, 'flowchart': {'nodeSpacing':60,'rankSpacing':80,'padding':16}}}%%
flowchart LR
    A["1 · Pre-training<br/>predict the next token<br/>trillions of tokens"]
    B["2 · Supervised fine-tuning<br/>examples of good answers<br/>learns to follow instructions"]
    C["3 · Alignment<br/>RLHF / RLAIF<br/>helpful, honest, safe"]
    D["deployed model"]
    A --> B --> C --> D

    classDef s fill:transparent,stroke:#7dcfff,stroke-width:2.5px,color:#7dcfff
    classDef out fill:transparent,stroke:#9ece6a,stroke-width:3px,color:#9ece6a
    class A,B,C s
    class D out
    linkStyle default stroke:#565f89,stroke-width:2px
```

**Core concepts used throughout this system**

- **Token** — a chunk of text, roughly ¾ of a word. Models read and write tokens.
- **Context window** — how many tokens the model can see at once; everything it "knows" during a conversation lives here.
- **Parameters** (7B, 20B, 70B) — learned weights. More parameters generally means more capability and more memory.
- **Quantization** — storing weights at reduced precision so a large model fits in less VRAM, at a small quality cost.
- **Temperature** — sampling randomness. This system runs at 0 for deterministic behaviour.
- **Inference vs training** — inference is running a model; training is creating one.

## 1.3 Four ways to specialise a model for a domain

```mermaid
%%{init: {'themeVariables': {'fontSize':'21px'}, 'flowchart': {'nodeSpacing':60,'rankSpacing':80,'padding':16}}}%%
flowchart LR
    P["Prompting<br/>instructions and examples"]
    R["RAG<br/>retrieve documents into context"]
    T["Tools<br/>the model calls code<br/>used by this system"]
    F["Fine-tuning<br/>continue training on examples"]
    P --> R --> T --> F

    classDef opt fill:transparent,stroke:#7dcfff,stroke-width:2.5px,color:#7dcfff
    classDef pick fill:transparent,stroke:#f7768e,stroke-width:3px,color:#f7768e
    class P,R,F opt
    class T pick
    linkStyle default stroke:#565f89,stroke-width:2px
```

The general order is prompt first, add retrieval for knowledge, add tools for action, and fine-tune
only when style or output format must change. This system is a **tools** system: the model does not
need to memorise the network, it needs to be able to operate it.

## 1.4 The agent loop

```mermaid
%%{init: {'themeVariables': {'fontSize':'21px'}, 'sequence': {'actorFontSize':21,'messageFontSize':18,'noteFontSize':17,'actorMargin':80,'width':210,'height':54}}}%%
sequenceDiagram
    participant U as user
    participant H as host
    participant M as model
    participant T as tools
    U->>H: request in natural language
    H->>M: prompt + tool schemas
    M-->>H: tool call
    H->>H: approval gate
    H->>T: execute
    T-->>H: result or structured error
    H->>M: result
    Note over H,M: repeat until the model stops requesting tools
    M-->>H: final answer
    H-->>U: response
```

This think → act → observe cycle is the **ReAct** pattern. Everything else in the system —
MCP, LangGraph, approval gates — is machinery built around it.

## 1.5 Model Context Protocol

MCP is an open standard for connecting an AI application to tools. Before it, every application
wrote bespoke integrations. With MCP a **server** exposes tools over JSON-RPC and any **host** can
discover and call them, so a tool is written once and reused everywhere.

Three roles:

- **Host** — the application that owns the model loop and the user interface
- **Client** — the connection object inside the host; exactly one per server
- **Server** — the tool provider

---

# Part 2 — The system

## 2.1 What it does

A natural-language request produces a working network: the system creates the topology on a Cisco
Modeling Labs controller, writes bootstrap configuration, boots the devices, addresses the
interfaces, brings up OSPF and BGP, and verifies every adjacency — with a human approving each
change. Inference runs on a local GPU; no request leaves the network.

## 2.2 Architecture

```mermaid
%%{init: {'themeVariables': {'fontSize':'21px'}, 'flowchart': {'nodeSpacing':60,'rankSpacing':80,'padding':16}}}%%
flowchart TB
    U(["engineer · natural language"])

    subgraph HOSTS["HOSTS"]
        CC["Claude Code<br/>cloud brain"]
        LH["loop_host.py<br/>hand-written loop"]
        LG["lab_build_graph.py<br/>LangGraph workflow"]
    end

    subgraph BRAINS["BRAINS · swappable"]
        AN["Anthropic API"]
        OL["Ollama · local GPU"]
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
    classDef host fill:transparent,stroke:#ff9e64,stroke-width:2.5px,color:#ff9e64
    classDef brain fill:transparent,stroke:#e0af68,stroke-width:2.5px,color:#e0af68
    classDef mcp fill:transparent,stroke:#7aa2f7,stroke-width:2.5px,color:#7aa2f7
    classDef net fill:transparent,stroke:#f7768e,stroke-width:2.5px,color:#f7768e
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

Four elements vary independently:

| Element | Options built |
|---|---|
| Host | Claude Code · `loop_host.py` · LangGraph hosts |
| Orchestrator | vendor-supplied · hand-written loop · LangGraph |
| Brain | Claude API · Ollama (gpt-oss, qwen) |
| Tools | the same two MCP servers throughout |

The tool layer never changed while hosts, orchestrators and brains were swapped three times. That
reuse is the practical argument for the protocol.

The two servers are separate because they sit on different credential and API boundaries — the
controller uses an admin JWT over REST, the devices use SSH logins. One server per authentication
boundary keeps secrets and blast radius separated.

## 2.3 The workflow graph

```mermaid
%%{init: {'themeVariables': {'fontSize':'26px'}, 'flowchart': {'nodeSpacing':45,'rankSpacing':60,'padding':20,'curve':'basis'}}}%%
flowchart TB
    subgraph ROW1[" "]
        direction LR
        S(( )) --> B1["1 · build<br/>create nodes"] --> B2["2 · build<br/>data links"] --> B3["3 · build<br/>mgmt links"]
    end

    subgraph ROW2[" "]
        direction LR
        D0["4 · day0<br/>bootstrap"] --> BO["5 · boot<br/>start + wait"] --> D1["6 · day1<br/>interfaces"]
    end

    subgraph ROW3[" "]
        direction LR
        OS["7 · day2<br/>OSPF"] --> BG["8 · day2<br/>BGP"] --> V{"9 · verify"}
    end

    subgraph ROW4[" "]
        direction LR
        F["fix"]
        R["report"] --> E(( ))
    end

    B3 --> D0
    D1 --> OS
    V -->|"PASS"| R
    V -->|"FAIL"| F
    F --> V

    classDef edge0 fill:transparent,stroke:#9ece6a,stroke-width:3px,color:#9ece6a
    classDef build fill:transparent,stroke:#7aa2f7,stroke-width:3px,color:#7aa2f7
    classDef boot  fill:transparent,stroke:#7dcfff,stroke-width:3px,color:#7dcfff
    classDef conf  fill:transparent,stroke:#bb9af7,stroke-width:3px,color:#bb9af7
    classDef check fill:transparent,stroke:#e0af68,stroke-width:4px,color:#e0af68
    classDef fixn  fill:transparent,stroke:#f7768e,stroke-width:3px,color:#f7768e
    class S,E,R edge0
    class B1,B2,B3 build
    class D0,BO boot
    class D1,OS,BG conf
    class V check
    class F fixn

    style ROW1 fill:transparent,stroke:transparent
    style ROW2 fill:transparent,stroke:transparent
    style ROW3 fill:transparent,stroke:transparent
    style ROW4 fill:transparent,stroke:transparent

    linkStyle default stroke:#565f89,stroke-width:2.5px
    linkStyle 9 stroke:#9ece6a,stroke-width:3px
    linkStyle 10 stroke:#f7768e,stroke-width:3px
    linkStyle 11 stroke:#f7768e,stroke-width:3px
```

Each numbered box is a graph node — one small job. Two properties make the pipeline reliable:

- **Per-phase tool scoping.** A phase only has its own 2–5 tools bound to the model. During
  `day0_bootstrap` the model cannot call `create_lab`, because that tool is not present. The
  constraint lives in the system rather than in the wording of a request.
- **Deterministic verification.** After every phase, application code — not the model — calls
  read-only tools and prints the facts: topology, configuration sizes, boot states, interface
  tables, OSPF and BGP counts.

## 2.4 Safety design

| Layer | Mechanism | Example |
|---|---|---|
| Tool design | dangerous sequences are atomic | `set_node_ram` embeds stop-check → extract → verify → wipe → patch as one operation |
| Tool design | bulk data stays server-side | `replace_in_node_config` edits a 15 KB configuration without it entering the model's context |
| Tool design | human-readable identifiers | every lab tool accepts a title, because models mis-copy 36-character UUIDs |
| Server guard | platform syntax check | IOS-XE commands are refused before an SSH session to an NX-OS device is opened |
| Server guard | protected resources | a name list blocks deletion of production labs regardless of prompt or confirmation flag |
| Host gate | approval on writes | every configuration change is displayed and requires yes / no / abort |
| Host gate | runaway detection | the same failing write three times is auto-denied with a corrective message |
| Everywhere | errors as data | tools return structured errors listing valid options, so the model self-corrects |

The MCP boundary is a convenience boundary, not a security boundary: an agent with shell access on
the same machine can read the credential files directly. Real credential isolation requires an
operating-system boundary — a separate user account or a secrets manager.

## 2.5 Design principles

1. Encode sequences that must not be reordered as a single tool.
2. Never require a model to handle opaque identifiers; accept names and resolve them server-side.
3. Avoid naming a tool parameter `config` — some client frameworks reserve that keyword and drop the value.
4. Tools must never raise. A crash teaches the model nothing; a structured error with valid options teaches it everything.
5. Keep bulk data out of the model's context; otherwise the agent routes around the tool entirely.
6. Scope tools per phase — the cheapest way to prevent unwanted actions is not to offer them.
7. Verify in code, not in prose. A model can claim success; a show command run by the application cannot.
8. Treat docstrings as the agent-facing API: usage order, warnings and refusal rules belong there.
9. Reads may repeat, writes may not — polling is legitimate and a runaway guard must exempt it.
10. Restart a server process after editing it; a running child keeps its old code.

## 2.6 Results

Identical tasks and tools, different models:

| Model | Outcome |
|---|---|
| Claude (via Claude Code) | drove the entire multi-phase build reliably |
| gpt-oss:20b (local) | executes individual tools well; on long builds loses phase boundaries, mis-copies identifiers and occasionally emits invalid JSON — workable with the guard rails above |
| qwen3-coder:30b | emitted tool calls as plain text rather than structured calls; unreliable |
| deepseek-coder-v2:16b | no tool-calling support |

**Final result on local inference:** an empty controller was taken to a five-node topology, day-0
bootstrap, booted devices, six point-to-point interfaces, **six OSPF adjacencies in FULL** and
**six eBGP sessions Established over loopback peering**, with a human approving every write.

**Conclusion:** on-premises agentic network automation is viable today, provided the system is
engineered for a weaker model — small phases, few tools per phase, human-readable identifiers,
deterministic verification, and guards that make incorrect actions impossible rather than merely
discouraged.

---

# Part 3 — The code

```
mcp-servers/
├── README.md                     install and quick start
├── PROJECT.md                    repository map and requirements
├── architecture.md               diagrams and design doctrine
│
├── cml-mcp/                      MCP server 1 — lab control plane
│   ├── cml_mcp_server.py         22 tools
│   ├── day0_templates.py         Jinja bootstrap templates
│   ├── test_cml.py               raw connectivity check
│   ├── test_mcp_client.py        minimal MCP host for protocol testing
│   └── .env / .env.example       credentials
│
├── network-device-mcp/           MCP server 2 — device data plane
│   ├── device_mcp_server.py      13 tools
│   ├── platforms/__init__.py     platform registry
│   ├── platforms/iosxe.py        IOS-XE syntax and parsers
│   ├── platforms/nxos.py         NX-OS syntax and parsers
│   ├── test_device_client.py
│   └── .env / .env.example
│
└── local-host/                   hosts — the application layer
    ├── loop_host.py              hand-written agent loop
    ├── graph_host.py             LangGraph prebuilt agent with interrupts
    ├── graph_host_2_2.py         custom StateGraph
    ├── graph_host_2_4.py         SQLite durable memory
    ├── lab_build_graph.py        nine-phase workflow graph
    ├── hostio.py                 terminal input handling
    ├── contexts/                 lab knowledge given to the model
    └── specs/                    target network specifications
```

## 3.1 cml-mcp/cml_mcp_server.py

The MCP server for Cisco Modeling Labs. Functions decorated with `@mcp.tool()` become callable by
the model.

- **Lazy connection singleton** — the controller client connects on the first tool call rather than
  at import, so the server starts even when the controller is unreachable and the failure surfaces
  as a readable error.
- **`_resolve_lab()`** accepts a lab title or id and normalises typographic hyphens before matching.
- **22 tools** across read, build, lifecycle, configuration and destructive groups.
- **Protected-lab list** — `delete_lab` refuses names on that list regardless of the prompt.
- **File logging at INFO** so the terminal stays clean while every action remains auditable.

`set_node_ram` illustrates the tool-design approach. The controller only permits a memory change on
a wiped node, and wiping destroys the configuration, so the tool performs stop-check → extract
configuration → verify it is non-empty → wipe → change memory as one atomic operation. The safety
steps cannot be skipped or reordered because they are not separate tools.

## 3.2 cml-mcp/day0_templates.py

Two Jinja templates holding a proven bootstrap configuration for IOS-XE and NX-OS: hostname, local
user, SSH, NETCONF and RESTCONF, HTTP server, management address and default route (in the
management VRF on NX-OS), Loopback0, NTP and timezone. `render_day0()` fills the variables.

NX-OS mis-handles a cleartext password during boot-time configuration replay, so the template writes
a type-5 hash supplied from the environment file instead.

## 3.3 network-device-mcp/device_mcp_server.py

Thirteen tools operating on live devices over SSH.

- **Read tools** — reachability probe, show commands (non-show commands are refused), running
  configuration, bootstrap audit, parsed OSPF and BGP neighbour state.
- **Write tools** — free-form configuration, interfaces, OSPF, BGP, ACLs, save.
- **Private helpers** — `_connect`, `_send_config_impl`, `_run_show_impl`. Tools call these rather
  than each other.
- **Platform syntax guard** inside `_send_config_impl` refuses IOS-XE syntax aimed at NX-OS and the
  reverse, before an SSH session is opened.
- **Rejection scanning** — the device echo is searched for error markers and returned as
  `rejected_lines`, making failures machine-detectable.

Structured tools let the model choose parameters while the application renders the syntax;
`send_config` remains available for anything unusual. That balance is deliberate: too rigid and the
agent cannot help, too free and it invents invalid commands.

## 3.4 network-device-mcp/platforms/

A registry maps platform names to modules. Both modules expose the same function names, so the
server contains no vendor syntax:

| Symbol | iosxe.py | nxos.py |
|---|---|---|
| Netmiko device type | `cisco_xe` | `cisco_nxos` |
| `render_interface` | address and enable | additionally `no switchport` on Ethernet ports |
| `render_ospf` | `router ospf N`, `ip ospf N area A` | `feature ospf`, `ip router ospf N area A` |
| `render_bgp` | `bgp router-id`, `network X mask Y`, `exit-address-family` | `feature bgp`, `router-id`, CIDR networks, nested per-neighbour address families |
| `parse_ospf_neighbors` | handles `FULL/DR` and point-to-point `FULL/ -` | same |
| `parse_bgp_summary` | established when the final column is numeric | same |

Adding a platform is one new module and one registry entry; no tool changes.

## 3.5 local-host/loop_host.py

Roughly two hundred lines implementing a host: connect to both MCP servers, convert their tool
schemas into the local model's function-calling format, run the think-act-observe loop, route each
call to the owning server, and gate writes behind a yes / no / abort prompt. It exists to establish
what a host does before adopting a framework that does it for you.

## 3.6 local-host/graph_host*.py

Three files showing the LangGraph progression:

- **graph_host.py** — prebuilt ReAct agent with `interrupt_before`, so the graph pauses as persisted
  state before any tool batch and approval becomes durable rather than an inline prompt.
- **graph_host_2_2.py** — the same behaviour with the graph built by hand: a state definition with a
  message reducer, an agent node, a tools node, and a conditional edge routing to tools or to the end.
- **graph_host_2_4.py** — adds a SQLite checkpointer, so a conversation survives a process restart
  and resumes on the same thread identifier.

## 3.7 local-host/lab_build_graph.py

The workflow implementation. The entire process is a table at the top of the file: each entry gives
a phase its name, instruction, allowed tools and step budget, and the graph is generated from that
table. Also included: specification parsing, code-driven phase summaries, the approval gate and
runaway guard, abort propagation across remaining phases, and flags to run any subset of phases.

## 3.8 Supporting files

| File | Purpose |
|---|---|
| `hostio.py` | terminal input: Enter sends, Alt+Enter inserts a newline, paste-safe, persistent history; async because the hosts run in an event loop |
| `contexts/*.md` | lab knowledge injected into the system prompt: device inventory, addressing and operational rules; swappable per domain |
| `specs/*.md` | the target network: topology, day-0 addressing, link addressing, OSPF and BGP design — a single source of truth |
| `.env` / `.env.example` | real credentials stay local and untracked; the template is committed |

---

# Q&A

**Why MCP rather than calling functions directly?**
Tools written once work with any host. The same two servers are driven by Claude Code, by the
hand-written host and by the LangGraph workflow without modification.

**Why LangGraph rather than a loop?**
The loop was written first. LangGraph adds explicit topology (conditional edges and retry loops),
durable interrupts for human approval, and checkpointed state that survives a restart. For a linear
script it would be unnecessary; for a build pipeline with verify-and-fix retries it earns its place.

**Are Claude Code, loop_host.py and LangGraph alternatives to each other?**
Claude Code and `loop_host.py` are alternatives — both are complete hosts. LangGraph is a library
used *inside* a host; the graph hosts are applications built with it.

**How are dangerous actions prevented?**
Four layers: the tool set a phase can see, guards inside the tools (protected resources, platform
syntax checks, atomic sequences), a human approval gate on every write, and deterministic
verification afterwards.

**What was the main source of failure?**
Not reasoning — transcription. Copying a 36-character identifier, a password or an ACL rule verbatim
is where small models fail. The remedies were architectural: accept human-readable names, keep bulk
data server-side, and let application code perform mechanical work.

**Is a local model viable for this work?**
For scoped tasks, yes — single-step configuration and verification were reliable. For long
multi-phase builds a 20B model requires the guard rails described above. The benchmark exists to
re-test the same tasks on larger models.

**What would come next?**
Replacing Netmiko screen-scraping with NETCONF and RESTCONF for structured operational data;
exposing the existing automation platform as an additional MCP server; and extending the workflow
to further domains such as monitoring and orchestration systems.
