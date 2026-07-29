"""graph_host_2_4.py — Step 2.4: the StateGraph, now with DURABLE memory.

Same graph as 2.2, but compiled with a SqliteSaver checkpointer. Conversation
state is written to disk per --thread, so you can kill the process and resume
the SAME conversation later:

    uv run graph_host_2_4.py --thread lab-bgp        # do some work, exit
    uv run graph_host_2_4.py --thread lab-bgp        # ...continues where it left off

Each thread is an independent, resumable memory. This is the shape
every later step extends.

  State        : messages (append-only, via add_messages reducer)
  Node 'agent' : calls the LLM (tools bound), returns its message
  Node 'tools' : runs the requested tools, applying the y/n/a approval gate
  Edge         : agent --(tool_calls?)--> tools | END ; tools --> agent

Compared with 2.3's interrupt_before approach, here the gate lives INSIDE the
tools node — simpler to read, and it shows exactly where control sits.
"""
import argparse
import asyncio
import json
import os
from collections import deque
from pathlib import Path
from typing import Annotated, TypedDict

from langchain_core.messages import (AIMessage, HumanMessage, SystemMessage,
                                     ToolMessage)
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from langchain_ollama import ChatOllama
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from hostio import ask, read_message

OLLAMA_URL = "http://192.168.89.102:11434"

MCP_CONFIG = {
    "cml": {
        "command": "uv",
        "args": ["--directory", "/home/sushil/mcp-servers/cml-mcp",
                 "run", "cml_mcp_server.py"],
        "transport": "stdio",
    },
    "netdev": {
        "command": "uv",
        "args": ["--directory", "/home/sushil/mcp-servers/network-device-mcp",
                 "run", "device_mcp_server.py"],
        "transport": "stdio",
    },
}

READ_TOOLS = {
    "list_labs", "get_lab", "get_lab_topology", "check_lab_ready",
    "get_node_config", "list_node_definitions",
    "check_reachability", "run_show", "get_running_config", "verify_day0",
    "check_ospf_neighbors", "check_bgp_neighbors",
}

REPEAT_WINDOW = 6
REPEAT_LIMIT = 3

SYSTEM_PROMPT = """You are a network automation agent. You control a Cisco lab
through the provided tools. Rules:
- Use tools to act and to verify; never claim success without checking.
- Resolve names to ids first (e.g. list_labs before get_lab).
- Configuration changes must be verified afterwards with a check/show tool.
- If a tool returns an error dict, read it and self-correct.
- NEVER repeat a tool call that already failed with the same arguments. Change
  the approach or ask the user.
- After a structured tool (configure_bgp, configure_ospf, configure_interface,
  configure_acl) reports success, do NOT re-push the same configuration with
  send_config. Verify with a check/show tool instead.
- send_config commands must match the target platform's syntax. IOS-XE syntax
  (bgp router-id, network X mask Y, neighbor X activate) is INVALID on nxos,
  and nxos syntax is invalid on ios-xe.
- Copy user-specified values (names, IPs, ACL rules, commands) VERBATIM into
  tool arguments. Never invent, shorten, rename or "improve" a value.
- If a required value was not given, ask the user — do not guess.
- Answer concisely when the task is done."""


# ---- 1. STATE : what flows through the graph -------------------------------
class State(TypedDict):
    # add_messages is a "reducer": new messages are appended, not overwritten
    messages: Annotated[list, add_messages]


# ---- 2. the approval gate (same policy as before) --------------------------
async def gate(tool_calls, history: deque) -> tuple[bool, str]:
    for tc in tool_calls:
        if history.count((tc["name"], repr(tc["args"]))) >= REPEAT_LIMIT:
            return False, (f"Auto-denied: '{tc['name']}' already called with these "
                           f"exact arguments {REPEAT_LIMIT}+ times and failed. "
                           f"Change the approach or ask the user.")
    if not any(tc["name"] not in READ_TOOLS for tc in tool_calls):
        return True, "read-only"
    print("\n  ── APPROVAL REQUIRED ──")
    for tc in tool_calls:
        mark = "READ " if tc["name"] in READ_TOOLS else "WRITE"
        print(f"  [{mark}] {tc['name']}({tc['args']})")
    while True:
        a = (await ask("  approve? [y]es / [n]o / [a]bort turn: ")).lower()
        if a in ("y", "yes"):
            return True, "approved by human"
        if a in ("n", "no"):
            return False, ("Denied by human. Skip this action and continue with the "
                           "rest of the task if possible; otherwise summarise and stop.")
        if a in ("a", "abort"):
            return False, "Human aborted. Stop now and report what was done so far."
        print("  please answer y, n, or a")


def build_graph(llm_with_tools, tools_by_name, history, checkpointer):
    """Construct and compile the agent<->tools StateGraph."""

    async def agent_node(state: State) -> dict:
        """Call the model; its reply (maybe with tool_calls) is appended."""
        reply = await llm_with_tools.ainvoke(state["messages"])
        return {"messages": [reply]}

    async def tools_node(state: State) -> dict:
        """Execute the tool calls from the last AI message, through the gate."""
        last = state["messages"][-1]
        approved, reason = await gate(last.tool_calls, history)
        for tc in last.tool_calls:
            history.append((tc["name"], repr(tc["args"])))

        out = []
        for tc in last.tool_calls:
            if not approved:
                print(f"  ✗ {reason}")
                result = {"error": reason}
            else:
                if tc["name"] in READ_TOOLS:
                    print(f"  [tool] {tc['name']}({tc['args']})")
                tool = tools_by_name.get(tc["name"])
                if tool is None:
                    result = {"error": f"Unknown tool '{tc['name']}'"}
                else:
                    try:
                        result = await tool.ainvoke(tc["args"])
                    except Exception as e:
                        result = {"error": f"tool raised: {e}"}
            out.append(ToolMessage(
                content=json.dumps(result, default=str)[:8000],
                name=tc["name"], tool_call_id=tc["id"]))
        return {"messages": out}

    def route(state: State) -> str:
        """Conditional edge: if the last AI message asked for tools, go run
        them; otherwise the turn is finished."""
        last = state["messages"][-1]
        return "tools" if getattr(last, "tool_calls", None) else END

    g = StateGraph(State)
    g.add_node("agent", agent_node)
    g.add_node("tools", tools_node)
    g.add_edge(START, "agent")
    g.add_conditional_edges("agent", route, {"tools": "tools", END: END})
    g.add_edge("tools", "agent")
    return g.compile(checkpointer=checkpointer)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="gpt-oss:20b")
    ap.add_argument("--context", help="context file, e.g. contexts/cml_lab_context.md")
    ap.add_argument("--thread", default="session-1",
                    help="conversation thread id (same id resumes prior memory)")
    ap.add_argument("--db", default="conversations.sqlite",
                    help="checkpoint database file")
    args = ap.parse_args()

    system = SYSTEM_PROMPT
    if args.context:
        ctx = Path(args.context).expanduser()
        if ctx.exists():
            system += "\n\n# Lab context\n" + ctx.read_text()
        else:
            print(f"(context file {ctx} not found — continuing without it)")

    client = MultiServerMCPClient(MCP_CONFIG)
    async with client.session("cml") as cml_s, client.session("netdev") as net_s:
        tools = await load_mcp_tools(cml_s) + await load_mcp_tools(net_s)
        tools_by_name = {t.name: t for t in tools}
        print(f"== {len(tools)} tools loaded from {len(MCP_CONFIG)} MCP servers ==")

        llm = ChatOllama(model=args.model, base_url=OLLAMA_URL, temperature=0,
                         num_ctx=32768)
        llm_with_tools = llm.bind_tools(tools)

        history: deque = deque(maxlen=REPEAT_WINDOW)

        async with AsyncSqliteSaver.from_conn_string(args.db) as saver:
            graph = build_graph(llm_with_tools, tools_by_name, history, saver)
            config = {"configurable": {"thread_id": args.thread},
                      "recursion_limit": 40}

            print(f"== brain: {args.model} @ {OLLAMA_URL} ==")
            print(f"== custom StateGraph + SqliteSaver ==")
            print(f"== thread '{args.thread}' in {args.db} (persists across restarts) ==")
            print("== Enter sends · Alt+Enter (or Ctrl+J) = newline · paste is safe ==\n")

            # seed the system prompt only on a brand-new thread
            existing = await graph.aget_state(config)
            first_turn = not existing.values

            while True:
                user = await read_message()
                if user is None:
                    break
                # on a fresh thread, prepend the system message once
                turn = ([SystemMessage(content=system), HumanMessage(content=user)]
                        if first_turn else [HumanMessage(content=user)])
                first_turn = False
                result = await graph.ainvoke({"messages": turn}, config=config)
                print(f"\nagent> {result['messages'][-1].content}\n")

    print("bye.")


if __name__ == "__main__":
    asyncio.run(main())
