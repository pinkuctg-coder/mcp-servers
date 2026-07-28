"""hostio.py — shared terminal input for the MCP hosts (async, chat-like).

  Enter            -> send the message
  Alt+Enter        -> insert a newline (Esc then Enter also works)
  Ctrl+J           -> insert a newline (universal fallback)
  Up / Down        -> history (persisted in ~/.mcp_host_history)
  paste            -> inserted literally, even multi-line; nothing is sent
                      until you press Enter

Both helpers are async (`await read_message()`, `await ask(...)`) because the
hosts run inside an asyncio event loop — prompt_toolkit's sync API would try to
start a second loop and crash.

To make Shift+Enter insert a newline in the VS Code terminal, add to
keybindings.json:

  {
    "key": "shift+enter",
    "command": "workbench.action.terminal.sendSequence",
    "args": { "text": "\\u001b\\r" },
    "when": "terminalFocus"
  }
"""
from pathlib import Path

from prompt_toolkit import PromptSession
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.patch_stdout import patch_stdout

_kb = KeyBindings()


@_kb.add("escape", "enter")      # Alt+Enter / Esc-then-Enter
@_kb.add("c-j")                  # Ctrl+J
def _newline(event):
    event.current_buffer.insert_text("\n")


@_kb.add("enter")                # plain Enter submits, even in multiline mode
def _submit(event):
    event.current_buffer.validate_and_handle()


_session = PromptSession(
    history=FileHistory(str(Path.home() / ".mcp_host_history")),
    multiline=True,
    key_bindings=_kb,
    enable_history_search=True,
)


async def read_message(prompt: str = "you> ") -> str | None:
    """Read one (possibly multi-line) message. Returns None on exit/quit/EOF."""
    while True:
        try:
            with patch_stdout():
                text = await _session.prompt_async(prompt)
        except (EOFError, KeyboardInterrupt):
            return None
        text = text.strip()
        if text.lower() in ("exit", "quit"):
            return None
        if text:
            return text
        # blank input: ask again, never exit by accident


async def ask(prompt: str) -> str:
    """Single-line question (approval gates). Paste-safe."""
    try:
        with patch_stdout():
            answer = await _session.prompt_async(prompt, multiline=False)
        return answer.strip()
    except (EOFError, KeyboardInterrupt):
        return "a"
