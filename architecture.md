<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Architecture — MCP-driven network automation</title>
<style>
  :root{
    --bg:#10161d; --ink:#d7dde5; --dim:#98a3b3; --line:#2a3543;
    --blue:#7aa2f7; --green:#9ece6a; --amber:#e0af68; --purple:#bb9af7;
    --red:#f7768e; --cyan:#7dcfff; --orange:#ff9e64;
  }
  *{box-sizing:border-box}
  body{
    background:var(--bg); color:var(--ink); margin:0;
    font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
    font-size:18px; line-height:1.7;
  }
  .page{max-width:1600px; margin:0 auto; padding:48px 56px 120px}
  h1{font-size:40px; line-height:1.2; margin:0 0 8px; color:#fff; letter-spacing:-.02em}
  h2{font-size:28px; margin:56px 0 16px; padding-bottom:10px;
     border-bottom:2px solid var(--line); color:var(--cyan)}
  h3{font-size:22px; margin:32px 0 12px; color:var(--amber)}
  p{margin:14px 0; max-width:110ch}
  a{color:var(--blue)}
  code{background:#0c1117; border:1px solid var(--line); border-radius:5px;
       padding:2px 7px; font-size:16px; color:#a8d4c8;
       font-family:"JetBrains Mono",Consolas,ui-monospace,monospace}
  pre code{display:block; padding:16px; overflow-x:auto; line-height:1.5}
  table{width:100%; border-collapse:collapse; margin:20px 0; font-size:17px}
  th{background:#182230; color:var(--dim); text-align:left; padding:12px 14px;
     font-size:14px; letter-spacing:.09em; text-transform:uppercase;
     border-bottom:2px solid var(--line)}
  td{padding:12px 14px; border-top:1px solid var(--line); vertical-align:top}
  tr:hover td{background:rgba(122,162,247,.05)}
  ul,ol{max-width:110ch; padding-left:26px}
  li{margin:8px 0}
  strong{color:#fff}
  hr{border:0; border-top:1px solid var(--line); margin:48px 0}
  blockquote{border-left:3px solid var(--amber); margin:18px 0; padding:4px 20px; color:var(--dim)}
  .diagram{margin:28px 0; padding:28px 20px; border:1px solid var(--line);
           border-radius:10px; overflow-x:auto}
  .mermaid{text-align:center}
  .mermaid svg{max-width:100%; height:auto}
  .mermaid .nodeLabel,.mermaid .edgeLabel,.mermaid .label{font-size:19px !important}
  .mermaid .cluster-label,.mermaid .cluster text{font-size:19px !important; font-weight:700}
  .mermaid .messageText,.mermaid .noteText,.mermaid .labelText{font-size:17px !important}
  .mermaid .actor text,.mermaid text.actor{font-size:19px !important; font-weight:700}
  .mermaid .edgeLabel{background:transparent !important}
  @media(max-width:900px){ .page{padding:28px 20px} body{font-size:17px} h1{font-size:30px} }
</style>
</head>
<body>
<div class="page"><h1>Architecture — MCP-driven network automation</h1>
<p>Two MCP servers, three generations of host, one LangGraph workflow, running entirely on private infrastructure.
Companion documents: <a href="README.md">README.md</a> · <a href="PROJECT.md">PROJECT.md</a> · <a href="FILE_ARCHITECTURE.md">FILE_ARCHITECTURE.md</a></p>
<hr />
<h2>1 · Where this sits in the AI stack</h2>
<div class="diagram"><pre class="mermaid">%%{init: {'themeVariables': {'fontSize':'20px'}, 'flowchart': {'nodeSpacing':60,'rankSpacing':70,'padding':14}}}%%
flowchart TB
    AI["Artificial Intelligence"]
    ML["Machine Learning<br/>learns from data"]
    DL["Deep Learning<br/>neural networks"]
    TR["Transformers<br/>self-attention, 2017"]
    LLM["Large Language Models<br/>next-token prediction"]
    GEN["Generative AI"]
    AG["<b>Agents</b><br/>LLM + tools + loop<br/>← this project"]

    AI --> ML --> DL --> TR --> LLM --> GEN --> AG

    classDef l1 fill:transparent,stroke:#7aa2f7,stroke-width:2px,color:#7aa2f7
    classDef l2 fill:transparent,stroke:#9ece6a,stroke-width:2px,color:#9ece6a
    classDef l3 fill:transparent,stroke:#e0af68,stroke-width:2px,color:#e0af68
    classDef l4 fill:transparent,stroke:#bb9af7,stroke-width:3px,color:#bb9af7
    class AI,ML l1
    class DL,TR l2
    class LLM,GEN l3
    class AG l4
    linkStyle default stroke:#565f89,stroke-width:2px
</pre></div>
<p>Four ways to specialise a model for a domain — this project is a <strong>tools</strong> project:</p>
<div class="diagram"><pre class="mermaid">%%{init: {'themeVariables': {'fontSize':'20px'}, 'flowchart': {'nodeSpacing':60,'rankSpacing':70,'padding':14}}}%%
flowchart LR
    P["Prompting<br/>instructions"] --> R["RAG<br/>retrieve knowledge"] --> T["<b>Tools</b><br/>act on the world"] --> F["Fine-tuning<br/>change behaviour"]

    classDef opt fill:transparent,stroke:#7dcfff,stroke-width:2px,color:#7dcfff
    classDef pick fill:transparent,stroke:#f7768e,stroke-width:3px,color:#f7768e
    class P,R,F opt
    class T pick
    linkStyle default stroke:#565f89,stroke-width:2px
</pre></div>
<hr />
<h2>2 · System architecture, as built</h2>
<div class="diagram"><pre class="mermaid">%%{init: {'themeVariables': {'fontSize':'20px'}, 'flowchart': {'nodeSpacing':60,'rankSpacing':70,'padding':14}}}%%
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
</pre></div>
<p><strong>Why two servers, not one:</strong> they sit on different credential and API boundaries — CML uses an admin JWT over REST, devices use SSH logins. One server per auth boundary keeps secrets and blast radius separated.</p>
<p><strong>Terminology:</strong> the <strong>host</strong> is the application that owns the LLM loop; an <strong>MCP client</strong> is the 1:1 connection object inside it, one per server; a <strong>server</strong> provides tools. The host spawns each server as a child process and speaks JSON-RPC 2.0 over its stdin/stdout.</p>
<hr />
<h2>3 · The agent loop</h2>
<div class="diagram"><pre class="mermaid">%%{init: {'themeVariables': {'fontSize':'20px'}, 'sequence': {'actorFontSize':20,'messageFontSize':17,'noteFontSize':16,'actorMargin':70,'width':190,'height':50}}}%%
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
</pre></div>
<hr />
<h2>4 · The workflow graph</h2>
<p>Nine phases. Each is a graph node with a narrow instruction and <strong>only the tools it needs</strong>.</p>
<div class="diagram"><pre class="mermaid">%%{init: {'themeVariables': {'fontSize':'20px'}, 'flowchart': {'nodeSpacing':60,'rankSpacing':70,'padding':14}}}%%
flowchart LR
    S(( )) --> B1["build_1<br/>create_nodes"]
    B1 --> B2["build_2<br/>link_data"]
    B2 --> B3["build_3<br/>link_mgmt"]
    B3 --> D0["day0<br/>bootstrap"]
    D0 --> BO["boot<br/>start"]
    BO --> D1["day1<br/>interfaces"]
    D1 --> OS["day2<br/>ospf"]
    OS --> BG["day2<br/>bgp"]
    BG --> V{"verify"}
    V -->|PASS| R["report"]
    V -->|FAIL| F["fix"]
    F --> V
    R --> E(( ))

    classDef start fill:transparent,stroke:#9ece6a,stroke-width:3px,color:#9ece6a
    classDef build fill:transparent,stroke:#7aa2f7,stroke-width:2px,color:#7aa2f7
    classDef boot fill:transparent,stroke:#7dcfff,stroke-width:2px,color:#7dcfff
    classDef conf fill:transparent,stroke:#bb9af7,stroke-width:2px,color:#bb9af7
    classDef check fill:transparent,stroke:#e0af68,stroke-width:3px,color:#e0af68
    classDef fixn fill:transparent,stroke:#f7768e,stroke-width:2px,color:#f7768e
    class S,E,R start
    class B1,B2,B3 build
    class D0,BO boot
    class D1,OS,BG conf
    class V check
    class F fixn

    linkStyle default stroke:#565f89,stroke-width:2px
    linkStyle 9 stroke:#9ece6a,stroke-width:2px
    linkStyle 10 stroke:#f7768e,stroke-width:2px
    linkStyle 11 stroke:#f7768e,stroke-width:2px
</pre></div>
<p>Two decisions make this reliable:</p>
<ul>
<li><strong>Per-phase tool scoping</strong> — during <code>day0_bootstrap</code> the model cannot call <code>create_lab</code>, because that tool isn't bound for that phase. Constraints live in the system, not in the wording of a request.</li>
<li><strong>Deterministic verification</strong> — after every phase, <em>code</em> (not the model) calls read-only tools and prints the facts: topology, config sizes, boot states, interface tables, OSPF/BGP counts.</li>
</ul>
<hr />
<h2>5 · Tool inventory</h2>
<div class="diagram"><pre class="mermaid">%%{init: {'themeVariables': {'fontSize':'20px'}, 'flowchart': {'nodeSpacing':60,'rankSpacing':70,'padding':14}}}%%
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
</pre></div>
<hr />
<h2>6 · File map</h2>
<div class="diagram"><pre class="mermaid">%%{init: {'themeVariables': {'fontSize':'20px'}, 'flowchart': {'nodeSpacing':60,'rankSpacing':70,'padding':14}}}%%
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
</pre></div>
<p>Full per-file breakdown: <strong><a href="FILE_ARCHITECTURE.md">FILE_ARCHITECTURE.md</a></strong></p>
<hr />
<h2>7 · Process model</h2>
<div class="diagram"><pre class="mermaid">%%{init: {'themeVariables': {'fontSize':'20px'}, 'flowchart': {'nodeSpacing':60,'rankSpacing':70,'padding':14}}}%%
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
</pre></div>
<ul>
<li>Servers are <strong>child processes</strong> of the host, launched with <code>uv run</code> so each uses its own virtual environment. Editing a server file has no effect until the host restarts — the running process keeps its old code.</li>
<li>stdio transport requires host and server on the same machine; a remote server would use HTTP/SSE.</li>
<li>The host holds <strong>no credentials</strong>; each server loads only its own <code>.env</code>, from its own directory.</li>
</ul>
<hr />
<h2>8 · Safety design</h2>
<div class="diagram"><pre class="mermaid">%%{init: {'themeVariables': {'fontSize':'20px'}, 'flowchart': {'nodeSpacing':60,'rankSpacing':70,'padding':14}}}%%
flowchart TB
    R["request"] --> T1["tool scoping<br/>phase sees 2–5 tools"]
    T1 --> T2["tool shape<br/>atomic sequences · server-side deltas"]
    T2 --> T3["server guards<br/>platform syntax · protected labs"]
    T3 --> T4["human gate<br/>y / n / a on every write"]
    T4 --> T5["runaway guard<br/>3× identical failing write = denied"]
    T5 --> X["execute"]
    X --> T6["deterministic verify<br/>code reads the device"]

    classDef gate fill:transparent,stroke:#e0af68,stroke-width:2px,color:#e0af68
    classDef hard fill:transparent,stroke:#f7768e,stroke-width:3px,color:#f7768e
    classDef ok fill:transparent,stroke:#9ece6a,stroke-width:2px,color:#9ece6a
    class T1,T2,T5 gate
    class T3,T4 hard
    class R,X,T6 ok
    linkStyle default stroke:#565f89,stroke-width:2px
</pre></div>
<table>
<thead>
<tr>
<th>Layer</th>
<th>Mechanism</th>
<th>Example</th>
</tr>
</thead>
<tbody>
<tr>
<td>tool design</td>
<td>dangerous sequences are atomic</td>
<td><code>set_node_ram</code> embeds stop-check → extract → verify → wipe → patch</td>
</tr>
<tr>
<td>tool design</td>
<td>bulk data stays server-side</td>
<td><code>replace_in_node_config</code> edits a 15 KB config without it entering the model's context</td>
</tr>
<tr>
<td>tool design</td>
<td>human-readable identifiers</td>
<td>every lab tool accepts a <strong>title</strong>, because models mis-copy 36-char UUIDs</td>
</tr>
<tr>
<td>server guard</td>
<td>platform syntax</td>
<td>IOS-XE commands are refused before an SSH session to an NX-OS device is opened</td>
</tr>
<tr>
<td>server guard</td>
<td>protected resources</td>
<td><code>PROTECTED_LABS</code> blocks deletion regardless of prompt or <code>confirm=true</code></td>
</tr>
<tr>
<td>host gate</td>
<td>approval on writes</td>
<td>every config change shown as <code>[WRITE] tool(args)</code> before it runs</td>
</tr>
<tr>
<td>host gate</td>
<td>runaway detection</td>
<td>identical failing write 3× → auto-denied with a corrective message</td>
</tr>
<tr>
<td>everywhere</td>
<td>errors as data</td>
<td>tools return <code>{"error": …, "available": […]}</code> so the model self-corrects</td>
</tr>
</tbody>
</table>
<p><strong>Honest boundary:</strong> MCP is a <em>convenience</em> boundary, not a security boundary. An agent with shell access on the same machine can read the <code>.env</code> files directly. Real credential isolation needs an OS boundary — a separate user, or a secrets manager.</p>
<hr />
<h2>9 · Design doctrine — earned, not assumed</h2>
<ol>
<li><strong>Encode dangerous sequences as one tool.</strong> If steps must not be reordered, they must not be separate tools.</li>
<li><strong>Never make a model handle opaque identifiers.</strong> UUIDs get mangled; accept names and resolve server-side.</li>
<li><strong>Never name a tool parameter <code>config</code>.</strong> LangChain reserves that keyword and silently drops the value.</li>
<li><strong>Tools must never raise.</strong> A crash teaches the model nothing; a structured error with the valid options teaches it everything.</li>
<li><strong>Keep bulk data out of the model.</strong> Server-side find/replace beats full-text round-trips — otherwise the agent will route around the tool entirely.</li>
<li><strong>Scope tools per phase.</strong> The cheapest way to stop a small model wandering is to not give it the option.</li>
<li><strong>Verify in code, not in prose.</strong> A model can claim success; a <code>show</code> command run by your own code cannot.</li>
<li><strong>Docstrings are the agent-facing API.</strong> Usage order, warnings and refusal rules belong there.</li>
<li><strong>Reads may repeat; writes may not.</strong> Polling is legitimate — a runaway guard that blocks it breaks boot waits.</li>
<li><strong>Restart after editing a server.</strong> The running child process keeps its old code — the most common false bug in this project.</li>
</ol>
<hr />
<h2>10 · Measured results</h2>
<p>Identical tasks, identical tools, different brains:</p>
<table>
<thead>
<tr>
<th>Brain</th>
<th>Outcome</th>
</tr>
</thead>
<tbody>
<tr>
<td>Claude (Claude Code)</td>
<td>drove the whole multi-phase build reliably</td>
</tr>
<tr>
<td>gpt-oss:20b (local)</td>
<td>executes single tools well; on long builds forgets phase boundaries, mangles UUIDs, occasionally emits invalid JSON — workable <strong>with</strong> the guard rails above</td>
</tr>
<tr>
<td>qwen3-coder:30b</td>
<td>emitted tool calls as plain text rather than structured calls — unreliable</td>
</tr>
<tr>
<td>deepseek-coder-v2:16b</td>
<td>no tool-calling support</td>
</tr>
</tbody>
</table>
<p><strong>Final build achieved on local inference:</strong> empty controller → 5-node topology → day-0 bootstrap → boot → six point-to-point interfaces → <strong>6 OSPF adjacencies FULL</strong> → <strong>6 eBGP sessions Established over loopback peering</strong>, with a human approving every write.</p>
<p><strong>Conclusion:</strong> on-prem agentic network automation is viable today, provided the system is engineered for a weaker brain — small phases, few tools per phase, human-readable identifiers, deterministic verification, and guards that make wrong actions impossible rather than merely discouraged.</p></div>
<script src="https://cdnjs.cloudflare.com/ajax/libs/mermaid/10.9.1/mermaid.min.js"></script>
<script>
  mermaid.initialize({
    startOnLoad:true, theme:"dark", securityLevel:"loose",
    themeVariables:{
      darkMode:true, fontFamily:'-apple-system,"Segoe UI",Roboto,sans-serif',
      fontSize:"20px", background:"transparent",
      lineColor:"#565f89", textColor:"#d7dde5",
      mainBkg:"transparent", nodeBorder:"#7aa2f7",
      actorBkg:"transparent", actorBorder:"#7aa2f7", actorTextColor:"#d7dde5",
      signalColor:"#7aa2f7", signalTextColor:"#d7dde5",
      noteBkgColor:"transparent", noteBorderColor:"#e0af68", noteTextColor:"#e0af68",
      sequenceNumberColor:"#10161d", labelBoxBkgColor:"transparent",
      clusterBkg:"transparent", clusterBorder:"#565f89"
    },
    flowchart:{ curve:"basis", nodeSpacing:60, rankSpacing:75, padding:16, useMaxWidth:false },
    sequence:{ actorMargin:70, width:190, height:52, mirrorActors:false,
               messageFontSize:17, actorFontSize:19, noteFontSize:16, useMaxWidth:false }
  });
</script>
</body>
</html>
