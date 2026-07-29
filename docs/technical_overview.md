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

![The AI stack](ai_stack.svg)

| Term | Definition |
|---|---|
| Artificial Intelligence | Any system performing tasks that would be called intelligent. |
| Machine Learning | Systems that learn rules from data rather than being programmed with them. |
| Deep Learning | Machine learning with many-layered neural networks; the model learns its own features. |
| Transformer | The architecture behind modern language models — self-attention plus parallel training. |
| Large Language Model | A transformer trained on large text corpora to predict the next token. |
| Generative AI | Models that produce new content rather than only classifying existing content. |
| Agent | A language model given tools, memory and a control loop so it can take actions. |

## 1.2 Tokens, models, parameters and context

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

## 1.3 How a language model is produced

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

**Related terms**

- **Quantization** — storing weights at reduced precision so a large model fits in less GPU memory, at a small quality cost.
- **Temperature** — sampling randomness. This system runs at 0 for deterministic behaviour.
- **Inference vs training** — inference is running a model; training is creating one.

## 1.4 Four ways to specialise a model for a domain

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

## 1.5 The agent loop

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

## 1.6 Model Context Protocol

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

![The nine-phase workflow](workflow_phases.svg)

Each numbered box is a graph node — one small job. Two properties make the pipeline reliable:

- **Per-phase tool scoping.** A phase only has its own 2–5 tools bound to the model. During
  `day0_bootstrap` the model cannot call `create_lab`, because that tool is not present. The
  constraint lives in the system rather than in the wording of a request.
- **Deterministic verification.** After every phase, application code — not the model — calls
  read-only tools and prints the facts: topology, configuration sizes, boot states, interface
  tables, OSPF and BGP counts.

## 2.4 AI orchestration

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

## 2.5 Prompt engineering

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

## 2.6 Safety design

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

## 2.7 Design principles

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

## 2.8 Results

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

## 3.9 Execution walkthrough — step by step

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
