"""loop_host.py — Step 1: hand-rolled MCP host.

You -> this host -> Ollama (local brain) -> your MCP servers -> lab.
No Anthropic, no internet. One model per session (picked at start).

TIP: run with stderr redirected so MCP server logs don't clutter the chat:
     uv run loop_host.py --model gpt-oss:20b --context ~/CLAUDE.md 2>~/mcp_host.log
"""
import argparse
import asyncio
import atexit
import json
import re
import select
import readline           # enables arrow keys / history in input()
import sys
from collections import deque
from pathlib import Path

from fastmcp import Client
from fastmcp.client.transports import StdioTransport
from ollama import Client as OllamaClient

_HIST = Path.home() / ".mcp_host_history"
try:
    readline.read_history_file(_HIST)
except FileNotFoundError:
    pass
readline.set_history_length(1000)
atexit.register(readline.write_history_file, _HIST)

OLLAMA_URL = "http://192.168.89.102:11434"

SERVERS = {
    "cml": ("/home/sushil/mcp-servers/cml-mcp", "cml_mcp_server.py"),
    "netdev": ("/home/sushil/mcp-servers/network-device-mcp", "device_mcp_server.py"),
}

# Read-only tools auto-run; everything else hits the approval gate.
READ_TOOLS = {
    "list_labs", "get_lab", "get_lab_topology", "check_lab_ready",
    "get_node_config", "list_node_definitions",
    "check_reachability", "run_show", "get_running_config", "verify_day0",
    "check_ospf_neighbors", "check_bgp_neighbors",
}

MAX_STEPS_PER_TURN = 15   # runaway-loop guard
REPEAT_WINDOW = 6         # look back this many calls
REPEAT_LIMIT = 3          # same call this often in the window -> auto-deny

SYSTEM_PROMPT = """You are a network automation agent. You control a Cisco lab
through the provided tools. Rules:
- Use tools to act and to verify; never claim success without checking.
- Resolve names to ids first (e.g. list_labs before get_lab).
- Configuration changes must be verified afterwards with a check/show tool.
- If a tool returns an error dict, read it and self-correct.
- NEVER repeat a tool call that already failed with the same arguments. Change
  the approach or ask the user.
- Copy user-specified values (names, IPs, ACL rules, commands) VERBATIM into
  tool arguments. Never invent, shorten, rename or "improve" a value the user
  gave you.
- If a required value was not given, ask the user — do not guess.
- Before claiming success, compare what you actually did against what was
  asked; if they differ, say so explicitly.
- Answer concisely when the task is done."""

FUNC_RE = re.compile(r"<function=(\w+)>(.*?)</function>", re.S)
PARAM_RE = re.compile(r"<parameter=(\w+)>\s*(.*?)\s*</parameter>", re.S)


def parse_text_tool_calls(content: str) -> list[dict]:
    """Some models emit tool calls as XML text instead of native tool_calls."""
    calls = []
    for name, body in FUNC_RE.findall(content or ""):
        args = {}
        for k, v in PARAM_RE.findall(body):
            v = v.strip()
            try:
                args[k] = json.loads(v)
            except Exception:
                args[k] = v.lower() == "true" if v.lower() in ("true", "false") else v
        calls.append({"function": {"name": name, "arguments": args}})
    return calls


def read_message(prompt: str = "you> ") -> str | None:
    """Read a message. One line + Enter sends immediately.
    A pasted multi-line block is collected whole (the extra lines are already
    buffered by the terminal, so they are drained here rather than being
    swallowed by the next prompt). Returns None on exit/quit/EOF."""
    while True:
        try:
            first = input(prompt)
        except (EOFError, KeyboardInterrupt):
            return None
        if first.strip().lower() in ("exit", "quit"):
            return None

        lines = [first]
        while select.select([sys.stdin], [], [], 0.05)[0]:   # more pasted lines?
            more = sys.stdin.readline()
            if not more:
                break
            lines.append(more.rstrip("\n"))

        msg = "\n".join(lines).strip()
        if msg:
            return msg
        # blank input: ask again (never exits by accident)

def ask_approval(pending: list[tuple[str, dict]]) -> str:
    """Show the pending call(s) and ask. Returns 'y', 'n' or 'a' (abort turn)."""
    print("\n  ── APPROVAL REQUIRED ──")
    for name, fargs in pending:
        print(f"  [WRITE] {name}({json.dumps(fargs, default=str)[:300]})")
    while True:
        a = input("  approve? [y]es / [n]o / [a]bort turn: ").strip().lower()
        if a in ("y", "yes"):
            return "y"
        if a in ("n", "no"):
            return "n"
        if a in ("a", "abort"):
            return "a"
        print("  please answer y, n, or a")


def pick_model(ollama: OllamaClient, requested: str | None) -> str:
    models = [m["model"] for m in ollama.list()["models"]]
    if requested:
        if requested in models:
            return requested
        print(f"'{requested}' not found. Available: {models}")
        sys.exit(1)
    print("Available models:")
    for i, m in enumerate(models):
        print(f"  {i}: {m}")
    return models[int(input("Pick a model number: "))]


def to_ollama_tools(mcp_tools) -> list[dict]:
    """MCP tool schema -> Ollama/OpenAI function-calling schema."""
    return [{
        "type": "function",
        "function": {
            "name": t.name,
            "description": t.description or "",
            "parameters": t.inputSchema or {"type": "object", "properties": {}},
        },
    } for t in mcp_tools]


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", help="ollama model name (menu if omitted)")
    ap.add_argument("--context", help="optional context file (e.g. ~/CLAUDE.md)")
    args = ap.parse_args()

    ollama = OllamaClient(host=OLLAMA_URL)
    model = pick_model(ollama, args.model)
    print(f"\n== brain: {model} @ {OLLAMA_URL} ==")

    system = SYSTEM_PROMPT
    if args.context:
        ctx = Path(args.context).expanduser()
        if ctx.exists():
            system += "\n\n# Lab context\n" + ctx.read_text()
        else:
            print(f"(context file {ctx} not found — continuing without it)")

    # --- HOST holds one MCP CLIENT per SERVER ---
    clients = {
        name: Client(StdioTransport(
            command="uv",
            args=["--directory", directory, "run", script],
        ))
        for name, (directory, script) in SERVERS.items()
    }
    async with clients["cml"], clients["netdev"]:
        routing: dict[str, Client] = {}   # tool name -> owning client
        ollama_tools: list[dict] = []
        for name, c in clients.items():
            tools = await c.list_tools()
            for t in tools:
                if t.name in routing:
                    print(f"WARNING: tool name collision '{t.name}' — keeping first")
                    continue
                routing[t.name] = c
            ollama_tools += to_ollama_tools(tools)
            print(f"== server '{name}': {len(tools)} tools ==")
        print(f"== merged catalog: {len(routing)} tools; "
              f"{len(routing) - len(READ_TOOLS & routing.keys())} gated ==")
        print("== paste multi-line prompts freely; a single Enter sends ==\n")

        messages: list[dict] = [{"role": "system", "content": system}]
        history: deque = deque(maxlen=REPEAT_WINDOW)

        while True:   # conversation loop (the "short-time memory" = messages)
            user = read_message()
            if user is None:
                break
            messages.append({"role": "user", "content": user})

            abort_turn = False
            for _ in range(MAX_STEPS_PER_TURN):   # agentic loop for one turn
                resp = ollama.chat(model=model, messages=messages, tools=ollama_tools)
                msg = resp["message"]
                messages.append(msg)

                calls = msg.get("tool_calls") or parse_text_tool_calls(msg.get("content", ""))
                if not calls:
                    print(f"\nagent> {msg.get('content', '').strip()}\n")
                    break

                # normalise arguments once
                parsed = []
                for call in calls:
                    fn = call["function"]
                    name, fargs = fn["name"], fn.get("arguments") or {}
                    if isinstance(fargs, str):      # some models return JSON strings
                        fargs = json.loads(fargs or "{}")
                    parsed.append((name, fargs))

                # runaway guard: same call, same args, too often
                blocked = None
                for name, fargs in parsed:
                    if history.count((name, repr(fargs))) >= REPEAT_LIMIT:
                        blocked = (f"Auto-denied: '{name}' already called with these "
                                   f"exact arguments {REPEAT_LIMIT}+ times and failed. "
                                   f"Change the approach or ask the user.")
                        break

                writes = [(n, a) for n, a in parsed if n not in READ_TOOLS]
                decision = "y"
                if blocked:
                    decision = "n"
                elif writes:
                    decision = ask_approval(writes)

                for name, fargs in parsed:
                    history.append((name, repr(fargs)))

                    if decision == "a":
                        result = {"error": "Human aborted the request. Stop and "
                                           "report what was done so far."}
                        abort_turn = True
                    elif decision == "n":
                        result = {"error": blocked or
                                  "Denied by human. Skip this action and continue "
                                  "with the rest of the task if possible."}
                    elif name not in routing:
                        result = {"error": f"Unknown tool '{name}'. "
                                           f"Valid: {sorted(routing)[:10]}..."}
                    else:
                        print(f"  [tool] {name}({json.dumps(fargs, default=str)[:200]})")
                        try:
                            res = await routing[name].call_tool(name, fargs)
                            result = getattr(res, "data", None)
                            if result is None:
                                result = res.content[0].text if res.content else ""
                        except Exception as e:
                            result = {"error": f"tool raised: {e}"}

                    if decision in ("n", "a"):
                        print(f"  ✗ {result['error']}")

                    messages.append({
                        "role": "tool",
                        "name": name,
                        "content": json.dumps(result, default=str)[:8000],
                    })

                if abort_turn:
                    print("\nagent> [turn aborted by human]\n")
                    break
            else:
                print("\nagent> [stopped: step limit reached this turn]\n")

    print("bye.")


if __name__ == "__main__":
    asyncio.run(main())
