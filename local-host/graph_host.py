"""graph_host.py — Step 2.3: LangGraph host with interrupt-based approval gates.

  2.1  persistent MCP sessions + prebuilt ReAct agent
  2.3  interrupt_before=["tools"] -> graph PAUSES before every tool batch:
         - read-only calls are auto-approved and resumed
         - write/destructive calls wait for your y / n / a
         - repeated identical calls are auto-denied (runaway guard)

The pause is real graph state (checkpointed), not an input() inside a loop:
the run can be inspected, denied, or resumed later.

TIP: run with stderr redirected so MCP server logs don't clutter the chat:
     uv run graph_host.py --model gpt-oss:20b --context cml_lab_context.md 2>~/mcp_host.log
"""
import argparse
import asyncio
import sys
from collections import deque
from pathlib import Path

from hostio import ask, read_message

from langchain_core.messages import HumanMessage, ToolMessage
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from langchain_ollama import ChatOllama
from langgraph.checkpoint.memory import MemorySaver
# NOTE: langchain.agents.create_agent uses middleware-based HITL; the langgraph
# prebuilt exposes interrupt_before directly, which is what this step teaches.
from langgraph.prebuilt import create_react_agent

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

REPEAT_WINDOW = 6      # look back this many calls
REPEAT_LIMIT = 3       # same call this often in the window -> auto-deny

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
  tool arguments. Never invent, shorten, rename or "improve" a value the user
  gave you.
- If a required value was not given, ask the user — do not guess.
- Before claiming success, compare what you actually did against what was
  asked; if they differ, say so explicitly.
- Answer concisely when the task is done."""


async def gate(tool_calls, history: deque) -> tuple[bool, str]:
    """Decide what happens to a pending batch of tool calls.
    Returns (approved, reason)."""
    for tc in tool_calls:
        sig = (tc["name"], repr(tc["args"]))
        if history.count(sig) >= REPEAT_LIMIT:
            return False, (f"Auto-denied: '{tc['name']}' was already called with "
                           f"these exact arguments {REPEAT_LIMIT}+ times and failed. "
                           f"Change the approach or ask the user.")

    writes = [tc["name"] for tc in tool_calls if tc["name"] not in READ_TOOLS]
    if not writes:
        return True, "read-only"

    print("\n  ── APPROVAL REQUIRED ──")
    for tc in tool_calls:
        mark = "READ " if tc["name"] in READ_TOOLS else "WRITE"
        print(f"  [{mark}] {tc['name']}({tc['args']})")
    while True:
        answer = (await ask("  approve? [y]es / [n]o / [a]bort turn: ")).lower()
        if answer in ("y", "yes"):
            return True, "approved by human"
        if answer in ("n", "no"):
            return False, ("Denied by human. Skip this action and continue with "
                           "the rest of the task if possible; otherwise summarise "
                           "what is left and stop.")
        if answer in ("a", "abort"):
            return False, ("Human aborted the whole request. Stop immediately and "
                           "report what was done so far. Do not ask follow-up "
                           "questions.")
        print("  please answer y, n, or a")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="gpt-oss:20b")
    ap.add_argument("--context", help="context file, e.g. ~/mcp-servers/local-host/cml_lab_context.md")
    ap.add_argument("--thread", default="session-1", help="conversation thread id")
    args = ap.parse_args()

    system = SYSTEM_PROMPT
    if args.context:
        ctx = Path(args.context).expanduser()
        if ctx.exists():
            system += "\n\n# Lab context\n" + ctx.read_text()
        else:
            print(f"(context file {ctx} not found — continuing without it)")

    client = MultiServerMCPClient(MCP_CONFIG)

    # Persistent sessions: servers spawn ONCE and stay alive for the whole run.
    # Everything that uses the tools must stay inside this block.
    async with client.session("cml") as cml_s, client.session("netdev") as net_s:
        tools = await load_mcp_tools(cml_s) + await load_mcp_tools(net_s)
        print(f"== {len(tools)} tools loaded from {len(MCP_CONFIG)} MCP servers ==")

        llm = ChatOllama(model=args.model, base_url=OLLAMA_URL, temperature=0,
                         num_ctx=32768)
        agent = create_react_agent(
            llm, tools,
            prompt=system,
            checkpointer=MemorySaver(),      # required for interrupts
            interrupt_before=["tools"],      # PAUSE before every tool batch
        )
        config = {"configurable": {"thread_id": args.thread},
                  "recursion_limit": 40}

        print(f"== brain: {args.model} @ {OLLAMA_URL} ==")
        print(f"== thread: {args.thread} | gate: write tools need approval ==")
        print("== Enter sends · Alt+Enter (or Ctrl+J) = newline · paste is safe ==\n")

        history: deque = deque(maxlen=REPEAT_WINDOW)

        while True:
            user = await read_message()
            if user is None:
                break

            # with a checkpointer, only the NEW message is passed in;
            # prior turns live in the thread's persisted state
            payload = {"messages": [HumanMessage(content=user)]}

            while True:
                await agent.ainvoke(payload, config=config)
                snap = await agent.aget_state(config)

                if not snap.next:                       # graph finished this turn
                    break

                pending = snap.values["messages"][-1].tool_calls
                approved, reason = await gate(pending, history)

                for tc in pending:
                    history.append((tc["name"], repr(tc["args"])))

                if approved:
                    if reason == "read-only":
                        for tc in pending:
                            print(f"  [tool] {tc['name']}({tc['args']})")
                    payload = None                      # resume: run the tools node
                else:
                    print(f"  ✗ {reason}")
                    # answer the model as if the tools node ran and refused
                    denials = [ToolMessage(content=reason,
                                           name=tc["name"],
                                           tool_call_id=tc["id"])
                               for tc in pending]
                    await agent.aupdate_state(config, {"messages": denials},
                                              as_node="tools")
                    payload = None

            snap = await agent.aget_state(config)
            print(f"\nagent> {snap.values['messages'][-1].content}\n")

    print("bye.")


if __name__ == "__main__":
    asyncio.run(main())
