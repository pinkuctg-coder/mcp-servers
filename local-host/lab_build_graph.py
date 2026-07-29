"""lab_build_graph.py — a day0->day2 lab build as an explicit LangGraph workflow.

The process is the GRAPH; each phase is one small, narrowly-scoped job.

  build_1_create_nodes -> build_2_link_data -> build_3_link_mgmt
  -> day0_bootstrap -> boot_start -> day1_interfaces
  -> day2_ospf -> day2_bgp -> [verify -> fix ...] -> report

Every phase sees ONLY the tools listed for it (PHASES below), so a small model
cannot wander into unrelated actions. After each phase the code itself (not the
model) calls read-only tools and prints a factual summary.

Usage:
  uv run lab_build_graph.py --spec specs/cml_mcp_test.md \
      --context contexts/cml_lab_context.md --model gpt-oss:20b
  uv run lab_build_graph.py --spec specs/cml_mcp_test.md --phases day2_ospf,day2_bgp
  uv run lab_build_graph.py --spec specs/cml_mcp_test.md --list-phases
"""
import argparse
import asyncio
import json
import re
from collections import deque
from pathlib import Path
from typing import Annotated, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from langchain_ollama import ChatOllama
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from hostio import ask

OLLAMA_URL = "http://192.168.89.102:11434"
MAX_FIX = 3                    # verify->fix retries before giving up

MCP_CONFIG = {
    "cml": {"command": "uv",
            "args": ["--directory", "/home/sushil/mcp-servers/cml-mcp",
                     "run", "cml_mcp_server.py"], "transport": "stdio"},
    "netdev": {"command": "uv",
               "args": ["--directory", "/home/sushil/mcp-servers/network-device-mcp",
                        "run", "device_mcp_server.py"], "transport": "stdio"},
}

READ_TOOLS = {
    "list_labs", "get_lab", "get_lab_topology", "check_lab_ready",
    "get_node_config", "list_node_definitions",
    "check_reachability", "run_show", "get_running_config", "verify_day0",
    "check_ospf_neighbors", "check_bgp_neighbors",
}

BASE_RULES = """You are a network automation agent doing ONE small phase of a lab build.
Rules:
- Do ONLY what this phase asks. Never run ahead to a later phase.
- Copy values from the spec VERBATIM: names, IPs, interface names, AS numbers.
- Refer to the lab by its TITLE, never by a UUID.
- Never invent arguments that the phase instruction did not ask for.
- If a tool returns an error, read it and correct your next call.
- Never repeat a failed call with identical arguments.
- When the phase's steps are all done, reply with a one-line summary and stop."""

# ---------------------------------------------------------------------------
# THE PHASE TABLE — the whole workflow is defined here.
#   name        : phase id (also the graph node name)
#   tools       : the ONLY tools this phase may call
#   steps       : max model turns for the phase
#   summary     : which factual report to print afterwards
#   instruction : what the model is told to do
# ---------------------------------------------------------------------------
PHASES = [
    {
        "name": "build_1_create_nodes",
        "tools": ["list_labs", "create_lab", "add_node", "update_node_config",
                  "get_lab_topology"],
        "steps": 15, "summary": "topology",
        "instruction":
            "Create the lab and its NODES only — no links yet.\n"
            "1. call list_labs; if the spec's lab title is not there, call create_lab.\n"
            "2. call get_lab_topology to see which nodes already exist.\n"
            "3. call add_node for EVERY node in the spec that is missing.\n"
            "4. if the spec gives a config value for the external_connector "
            "(e.g. \"bridge0\"), call update_node_config on that node with exactly "
            "that text in the config_text argument. CML defaults external "
            "connectors to virbr0 (isolated NAT) which breaks management access.\n"
            "Do NOT create any links in this phase.",
    },
    {
        "name": "build_2_link_data",
        "tools": ["get_lab_topology", "add_link"],
        "steps": 12, "summary": "topology",
        "instruction":
            "Create only the DATA links (router-to-router and router-to-switch "
            "point-to-point links from the spec's topology section). Skip anything "
            "that connects to the unmanaged switch or the external connector.\n"
            "1. call get_lab_topology to see existing links.\n"
            "2. call add_link for each missing data link, using FULL interface "
            "names exactly as the spec writes them.",
    },
    {
        "name": "build_3_link_mgmt",
        "tools": ["get_lab_topology", "add_link"],
        "steps": 12, "summary": "topology",
        "instruction":
            "Create only the MANAGEMENT links: the ones joining each device and the "
            "external connector to the unmanaged switch.\n"
            "1. call get_lab_topology to see existing links.\n"
            "2. call add_link for each missing management link, using the EXACT "
            "interface names in the spec. Note: an unmanaged switch names its ports "
            "port0, port1, port2...; an external connector has ONE interface called "
            "'port'.",
    },
    {
        "name": "day0_bootstrap",
        "tools": ["get_lab_topology", "apply_day0_config"],
        "steps": 12, "summary": "day0",
        "instruction":
            "Apply the day-0 bootstrap config to each device. The lab and nodes "
            "ALREADY EXIST — never create anything here.\n"
            "Call apply_day0_config ONCE PER DEVICE, passing ONLY: lab_id (the lab "
            "TITLE), node_label, platform, hostname, mgmt_cidr, gateway, "
            "loopback0_ip.\n"
            "Do NOT pass username, password, domain, ntp or dns — the server fills "
            "those from its own configuration, and inventing them breaks login.",
    },
    {
        "name": "boot_start",
        "tools": ["start_lab", "check_lab_ready", "check_reachability"],
        "steps": 6, "summary": "boot",
        "instruction":
            "Start the lab: call start_lab once with the lab TITLE, then call "
            "check_lab_ready once and report the states. Do not poll repeatedly — "
            "the surrounding program waits for boot and checks SSH afterwards.",
    },
    {
        "name": "day1_interfaces",
        "tools": ["configure_interface", "run_show"],
        "steps": 16, "summary": "interfaces",
        "instruction":
            "Configure the point-to-point link IP addresses from the spec's Day-1 "
            "section.\n"
            "1. For EACH device, call run_show with 'show ip interface brief' to see "
            "which interfaces already have an address.\n"
            "2. For EVERY spec interface that is still missing its address, call "
            "configure_interface once. Both ends of every link must be done.\n"
            "Rules: 'host' is the device's MANAGEMENT IP from the spec (e.g. "
            "192.168.89.191), never a device name; 'platform' is ios-xe or nxos; "
            "'mask' is dotted (a /30 is 255.255.255.252) and 'ip' holds only the "
            "address with no prefix. Do not configure routing protocols here.",
    },
    {
        "name": "day2_ospf",
        "tools": ["configure_ospf", "check_ospf_neighbors", "run_show"],
        "steps": 12, "summary": "routing",
        "instruction":
            "Configure OSPF exactly as the spec's Day-2 OSPF section says, using "
            "configure_ospf once per device. 'host' must be the device's MANAGEMENT "
            "IP from the spec (e.g. 192.168.89.191) — never a device name or lab "
            "name. Pass (process id, router-id, area, and the "
            "list of interfaces including Loopback0). Then call "
            "check_ospf_neighbors on each device and report how many adjacencies "
            "are FULL.",
    },
    {
        "name": "day2_bgp",
        "tools": ["configure_bgp", "check_bgp_neighbors", "run_show"],
        "steps": 12, "summary": "routing",
        "instruction":
            "Configure BGP exactly as the spec's Day-2 BGP section says, using "
            "configure_bgp once per device. 'host' must be the device's MANAGEMENT "
            "IP from the spec — never a device name. Include update_source and "
            "ebgp_multihop on every neighbor if the spec asks for loopback "
            "peering. A device NEVER lists its own address as a neighbor. Then "
            "call check_bgp_neighbors on each device and report how many sessions "
            "are Established.",
    },
    {
        "name": "verify",
        "tools": ["check_ospf_neighbors", "check_bgp_neighbors", "run_show",
                  "get_running_config", "check_reachability"],
        "steps": 12, "summary": "routing",
        "instruction":
            "Verify the finished network: call check_ospf_neighbors and "
            "check_bgp_neighbors on every device. State whether ALL expected OSPF "
            "adjacencies are FULL and ALL expected BGP sessions are Established. "
            "End your reply with exactly 'VERDICT: PASS' or 'VERDICT: FAIL'.",
    },
]

FIX_PHASE = {
    "name": "fix",
    "tools": ["run_show", "get_running_config", "configure_interface",
              "configure_ospf", "configure_bgp", "send_config",
              "check_ospf_neighbors", "check_bgp_neighbors"],
    "steps": 12, "summary": "routing",
    "instruction":
        "The last verification FAILED. Inspect the failing adjacency or session "
        "with show/check tools, identify the single most likely cause, and correct "
        "ONLY that with the appropriate structured tool.",
}

PHASE_BY_NAME = {p["name"]: p for p in PHASES} | {"fix": FIX_PHASE}
DEFAULT_ORDER = [p["name"] for p in PHASES]


class BuildState(TypedDict):
    messages: Annotated[list, add_messages]
    spec: str
    phase: str
    fix_count: int
    verified: bool
    aborted: bool


# ---- spec parsing ----------------------------------------------------------
def parse_spec(spec: str) -> dict:
    m = re.search(r'named\s+"([^"]+)"', spec)
    title = m.group(1) if m else ""
    platforms = dict(re.findall(r"-\s*(\S+)\s*=\s*\S+\s*\((ios-xe|nxos)\)", spec))
    devices = []
    for name, ip in re.findall(
            r"-\s*(\S+)\s+hostname\s+\S+\s+mgmt\s+(\d+\.\d+\.\d+\.\d+)", spec):
        devices.append({"name": name, "ip": ip,
                        "platform": platforms.get(name, "ios-xe")})
    return {"title": title, "devices": devices}


# ---- factual summaries, produced by code (never by the model) ---------------
async def summarize(kind: str, spec_info: dict, tools_by_name: dict) -> None:
    title, devices = spec_info["title"], spec_info["devices"]

    def _as_dict(out):
        if isinstance(out, dict):
            return out
        if isinstance(out, str):
            try:
                v = json.loads(out)
                return v if isinstance(v, dict) else {"value": v}
            except Exception:
                return {"value": out}
        if isinstance(out, list):
            texts = [i.get("text", "") if isinstance(i, dict) else str(i) for i in out]
            joined = "\n".join(t for t in texts if t)
            try:
                v = json.loads(joined)
                return v if isinstance(v, dict) else {"value": v}
            except Exception:
                return {"value": joined or out}
        return {"value": out}

    async def call(name: str, args: dict) -> dict:
        tool = tools_by_name.get(name)
        if tool is None:
            return {"error": f"tool {name} not available"}
        try:
            return _as_dict(await tool.ainvoke(args))
        except Exception as e:
            return {"error": str(e)}

    print(f"\n----- SUMMARY ({kind}) -----")

    if kind == "topology":
        topo = await call("get_lab_topology", {"lab_id": title})
        if "nodes" in topo:
            print(f"  lab   : {topo.get('title', title)}")
            print(f"  nodes : {len(topo['nodes'])} -> {', '.join(topo['nodes'])}")
            print(f"  links : {len(topo.get('links', []))}")
            for l in topo.get("links", []):
                print(f"     {l}")
        else:
            print(f"  {topo}")

    elif kind == "day0":
        for d in devices:
            cfg = await call("get_node_config", {"lab_id": title, "node_label": d["name"]})
            text = cfg.get("config") or cfg.get("value") or ""
            text = text if isinstance(text, str) else str(text)
            keep = [ln.strip() for ln in text.splitlines()
                    if re.match(r"\s*(hostname|ip address|  ip address)", ln)]
            print(f"  {d['name']:5s}: {len(text)} chars | " +
                  (" | ".join(keep[:3]) if keep else cfg.get("error", "no config")))

    elif kind == "boot":
        deadline = asyncio.get_event_loop().time() + 600        # 10 minutes
        ready = {}
        while True:
            ready = await call("check_lab_ready", {"lab_id": title})
            if ready.get("ready") or asyncio.get_event_loop().time() > deadline:
                break
            pending = [n for n, s in (ready.get("states") or {}).items() if s != "BOOTED"]
            print(f"  waiting for {len(pending)} node(s): {', '.join(pending) or '?'}")
            await asyncio.sleep(20)
        print(f"  ready : {ready.get('ready', ready.get('error', '?'))}")
        for node, state in (ready.get("states") or {}).items():
            print(f"     {node:6s} {state}")
        for d in devices:
            r = {}
            for _ in range(6):                                  # SSH lags BOOTED
                r = await call("check_reachability", {"host": d["ip"]})
                if r.get("ssh_reachable"):
                    break
                await asyncio.sleep(20)
            print(f"  ssh {d['ip']:15s} -> "
                  f"{'OK' if r.get('ssh_reachable') else 'NOT REACHABLE'}")

    elif kind == "interfaces":
        for d in devices:
            r = await call("run_show", {"host": d["ip"], "platform": d["platform"],
                                        "command": "show ip interface brief"})
            out = str(r.get("output") or r.get("error") or r.get("value") or "")
            print(f"  --- {d['name']} ({d['ip']}) ---")
            for line in out.splitlines()[:12]:
                print(f"     {line}")

    elif kind == "routing":
        for d in devices:
            o = await call("check_ospf_neighbors", {"host": d["ip"], "platform": d["platform"]})
            b = await call("check_bgp_neighbors", {"host": d["ip"], "platform": d["platform"]})
            print(f"  {d['name']:5s} {d['ip']:15s} "
                  f"OSPF FULL: {o.get('full_count', o.get('error', '?'))} | "
                  f"BGP Established: {b.get('established_count', b.get('error', '?'))}")

    print("-" * 30)


# ---- the sub-agent that runs one phase -------------------------------------
def make_runner(llm, tools_by_name, history):
    aborted = {"flag": False}

    async def gate(tool_calls):
        for tc in tool_calls:
            if tc["name"] in READ_TOOLS:           # polling reads are legitimate
                continue
            if history.count((tc["name"], repr(tc["args"]))) >= 3:
                return False, f"Auto-denied: '{tc['name']}' repeated with same args."
        if not any(tc["name"] not in READ_TOOLS for tc in tool_calls):
            return True, "read-only"
        print("\n  ── APPROVAL REQUIRED ──")
        for tc in tool_calls:
            mark = "READ " if tc["name"] in READ_TOOLS else "WRITE"
            print(f"  [{mark}] {tc['name']}({tc['args']})")
        while True:
            a = (await ask("  approve? [y]es / [n]o / [a]bort: ")).lower()
            if a in ("y", "yes"):
                return True, "ok"
            if a in ("n", "no"):
                return False, "Denied by human; skip this action and continue."
            if a in ("a", "abort"):
                aborted["flag"] = True
                return False, "Aborted by human; stop now."
            print("  y, n, or a")

    async def run_phase(messages, instruction, allowed, max_steps=12):
        if aborted["flag"]:
            return messages
        subset = [tools_by_name[n] for n in allowed if n in tools_by_name]
        llm_with_tools = llm.bind_tools(subset)
        convo = messages + [HumanMessage(content=instruction)]

        for _ in range(max_steps):
            if aborted["flag"]:
                break
            try:
                reply = await llm_with_tools.ainvoke(convo)
            except Exception as e:
                msg = str(e)
                if "does not support tools" in msg or "out-of-memory" in msg.lower():
                    print(f"  ✗ fatal model error: {msg[:160]}")
                    aborted["flag"] = True
                    break
                print(f"  ⚠ model error: {msg[:140]} — retrying")
                convo.append(HumanMessage(content=(
                    "Your previous tool call had invalid JSON arguments. Re-issue "
                    "exactly one tool call with strictly valid JSON.")))
                continue
            convo.append(reply)

            calls = getattr(reply, "tool_calls", None)
            if not calls:
                print(f"  · {str(reply.content).strip()[:200]}")
                break

            approved, reason = await gate(calls)
            for tc in calls:
                history.append((tc["name"], repr(tc["args"])))
            if aborted["flag"]:
                print("  ⏹ aborting build")
                break

            for tc in calls:
                if not approved:
                    print(f"  ✗ {reason}")
                    result = {"error": reason}
                else:
                    if tc["name"] in READ_TOOLS:
                        print(f"  [tool] {tc['name']}({tc['args']})")
                    tool = tools_by_name.get(tc["name"])
                    try:
                        result = await tool.ainvoke(tc["args"]) if tool else \
                            {"error": f"unknown tool {tc['name']}"}
                    except Exception as e:
                        result = {"error": f"tool raised: {e}"}
                    # normalise whatever shape the tool returned, so errors are
                    # visible to the HUMAN as well as to the model
                    shown = result
                    if isinstance(shown, list):
                        texts = [i.get("text", "") if isinstance(i, dict) else str(i)
                                 for i in shown]
                        shown = "\n".join(t for t in texts if t)
                    if isinstance(shown, str):
                        try:
                            shown = json.loads(shown)
                        except Exception:
                            pass
                    if isinstance(shown, dict) and (shown.get("rejected_lines")
                                                    or shown.get("error")):
                        print(f"  ⚠ {shown.get('rejected_lines') or shown.get('error')}")
                    elif isinstance(shown, str) and any(
                            k in shown.lower() for k in ("error", "invalid", "% ")):
                        print(f"  ⚠ {shown[:300]}")
                convo.append(ToolMessage(content=json.dumps(result, default=str)[:6000],
                                         name=tc["name"], tool_call_id=tc["id"]))
        return convo

    run_phase.aborted = aborted
    return run_phase


# ---- build one graph node per phase ----------------------------------------
def make_phase_node(phase, run_phase, tools_by_name, spec_info):
    async def node(state: BuildState) -> dict:
        name = phase["name"]
        if state.get("aborted") or run_phase.aborted["flag"]:
            print(f"===== PHASE: {name} — SKIPPED (aborted) =====")
            return {"phase": name, "aborted": True}

        header = name if name != "fix" else \
            f"fix (attempt {state['fix_count'] + 1}/{MAX_FIX})"
        print(f"\n===== PHASE: {header} =====")

        convo = await run_phase(state["messages"],
                                f"SPEC:\n{state['spec']}\n\n{phase['instruction']}",
                                phase["tools"], phase["steps"])
        try:
            await summarize(phase["summary"], spec_info, tools_by_name)
        except Exception as e:
            print(f"  (summary unavailable: {e})")

        out = {"messages": convo[-4:], "phase": name,
               "aborted": run_phase.aborted["flag"]}
        if name == "verify":
            text = str(convo[-1].content) if convo else ""
            out["verified"] = "VERDICT: PASS" in text.upper()
        if name == "fix":
            out["fix_count"] = state["fix_count"] + 1
        return out
    return node


async def report_node(state: BuildState) -> dict:
    print("\n===== DONE =====")
    if state.get("aborted"):
        status = "ABORTED by human ⏹"
    elif state["verified"]:
        status = "PASS ✅"
    elif state["fix_count"] == 0:
        status = "phases finished (verification not run)"
    else:
        status = f"FAIL ✗ after {state['fix_count']} fix attempts"
    print(f"Build result: {status}")
    return {"phase": "report"}


def route_after_verify(state: BuildState) -> str:
    if state.get("aborted") or state["verified"] or state["fix_count"] >= MAX_FIX:
        return "report"
    return "fix"


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", help="lab spec markdown file")
    ap.add_argument("--model", default="gpt-oss:20b")
    ap.add_argument("--context", help="standing context file, "
                                      "e.g. contexts/cml_lab_context.md")
    ap.add_argument("--phases", default="all",
                    help="comma-separated phase names (see --list-phases)")
    ap.add_argument("--list-phases", action="store_true",
                    help="print the phase names and exit")
    args = ap.parse_args()

    if args.list_phases:
        print("phases, in order:")
        for p in PHASES:
            print(f"  {p['name']:22s} tools: {', '.join(p['tools'])}")
        return
    if not args.spec:
        raise SystemExit("--spec is required (or use --list-phases)")

    spec = Path(args.spec).expanduser().read_text()
    spec_info = parse_spec(spec)

    selected = (DEFAULT_ORDER if args.phases == "all"
                else [p.strip() for p in args.phases.split(",") if p.strip()])
    unknown = [p for p in selected if p not in PHASE_BY_NAME or p == "fix"]
    if unknown:
        raise SystemExit(f"unknown phase(s): {unknown}\nvalid: {DEFAULT_ORDER}")
    selected.sort(key=DEFAULT_ORDER.index)

    client = MultiServerMCPClient(MCP_CONFIG)
    async with client.session("cml") as c, client.session("netdev") as n:
        tools = await load_mcp_tools(c) + await load_mcp_tools(n)
        tools_by_name = {t.name: t for t in tools}
        print(f"== {len(tools)} tools available ==")
        print(f"== spec: lab '{spec_info['title']}' with "
              f"{len(spec_info['devices'])} devices ==")

        llm = ChatOllama(model=args.model, base_url=OLLAMA_URL, temperature=0,
                          num_ctx=32768)
        run_phase = make_runner(llm, tools_by_name, deque(maxlen=6))

        g = StateGraph(BuildState)
        for name in selected:
            g.add_node(name, make_phase_node(PHASE_BY_NAME[name], run_phase,
                                             tools_by_name, spec_info))
        if "verify" in selected:
            g.add_node("fix", make_phase_node(FIX_PHASE, run_phase,
                                              tools_by_name, spec_info))
        g.add_node("report", report_node)

        g.add_edge(START, selected[0])
        for a, b in zip(selected, selected[1:]):
            g.add_edge(a, b)
        if "verify" in selected:
            g.add_conditional_edges("verify", route_after_verify,
                                    {"fix": "fix", "report": "report"})
            g.add_edge("fix", "verify")
        else:
            g.add_edge(selected[-1], "report")
        g.add_edge("report", END)
        graph = g.compile()

        print(f"== brain: {args.model} ==")
        print(f"== phases: {' -> '.join(selected)} ==")

        system = BASE_RULES
        if args.context:
            ctx = Path(args.context).expanduser()
            if ctx.exists():
                system += "\n\n# Lab context\n" + ctx.read_text()
            else:
                print(f"(context file {ctx} not found — continuing without it)")

        init = {"messages": [SystemMessage(content=system)], "spec": spec,
                "phase": "", "fix_count": 0, "verified": False, "aborted": False}
        await graph.ainvoke(init, config={"recursion_limit": 100})

    print("bye.")


if __name__ == "__main__":
    asyncio.run(main())
