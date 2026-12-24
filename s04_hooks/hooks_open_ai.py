"""
Practice: tool-use
adds four tools and a dispatch map
    bash
    read_file
    write_file
    edit_file
    glob
TOOL_HANDLERS instead of a hard-coded run_bash call
safe_path to keep file tools inside the workspace
"""

import json
import os
import re
import subprocess
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv(override=True)
WORKDIR = Path(__file__).resolve().parents[1]
client = OpenAI(
    api_key=os.environ["OPENAI_API_KEY"],
    base_url=os.environ["OPENAI_BASE_URL"],
)
MODEL = os.getenv("MODEL_ID", "deepseek-v4.1-flash")

ENVIRONMENT_PROMPT = (
    "Windows: the bash tool runs through cmd.exe; use cmd.exe syntax, not Unix "
    "Bash or PowerShell syntax, and prefer dedicated file tools for file operations"
    if os.name == "nt"
    else "Unix-like: the bash tool runs the system shell"
)

SYSTEM = (
    f"You are a coding agent at {WORKDIR}. Environment: {ENVIRONMENT_PROMPT}. "
    "Use tools to solve tasks. Do not ask for approval yourself. "
    "For destructive operations, still request the tool call; "
    "the harness will approve or deny before execution."
)


def run_bash(command: str) -> str:
    dangerous = ["rm-rf /", "sudo", "shutdown", "reboot", "> /dev/"]
    if any(d in command for d in dangerous):
        return "Error: Dangerous command blocked"

    try:
        r = subprocess.run(
            command,
            shell=True,
            cwd=WORKDIR,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=120,
        )
        out = (r.stdout + r.stderr).strip()
        return out[:50000] if out else "(no output)"
    except subprocess.TimeoutExpired:
        return "Error: Timeout (120s)"
    except (FileNotFoundError, OSError) as e:
        return f"Error: {e}"


def safe_path(p: str) -> Path:
    path = (WORKDIR / p).resolve()
    if not path.is_relative_to(WORKDIR):
        raise ValueError(f"Path is not within the workspace: {p}")
    return path


def run_read(path: str, limit: int | None = None) -> str:
    try:
        lines = safe_path(path).read_text(encoding="utf-8").splitlines()
        if limit and len(lines) > limit:
            # 超出限制长度，只返回前 limit 行，并在末尾添加省略号
            lines = lines[:limit] + [f"...({len(lines) - limit} more lines)"]
        return "\n".join(lines)
    except Exception as e:
        return f"Error: {e}"


def run_write(path: str, content: str) -> str:
    try:
        file_path = safe_path(path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content, encoding="utf-8")
        return f"Wrote {len(content)} characters to {path}"
    except Exception as e:
        return f"Error: {e}"


def run_edit(path: str, old_text: str, new_text: str):
    try:
        file_path = safe_path(path)
        text = file_path.read_text(encoding="utf-8")
        if old_text not in text:
            # 确保要替换的文本存在
            return f"Error: text not found in {path}"
        file_path.write_text(text.replace(old_text, new_text), encoding="utf-8")
        return f"Replaced {old_text} with {new_text} in {path}"
    except Exception as e:
        return f"Error: {e}"


def run_glob(pattern: str) -> str:
    import glob as g

    try:
        matches = sorted(
            {
                match
                for match in g.glob(pattern, root_dir=WORKDIR, recursive=True)
                if (WORKDIR / match).resolve().is_relative_to(WORKDIR)
            }
        )
        return "\n".join(matches) if matches else "(no matches)"
    except Exception as e:
        return f"Error: {e}"


# -- From s02 (unchanged): tool definitions and dispatch --
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": "Run a shell command",
            "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string"}},
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read file contents",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "limit": {"type": "integer"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Write content to a file",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Replace exact text in a file once.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "old_text": {"type": "string"},
                    "new_text": {"type": "string"},
                },
                "required": ["path", "old_text", "new_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "glob",
            "description": "Find files matching a glob pattern; ** matches recursively.",
            "parameters": {
                "type": "object",
                "properties": {"pattern": {"type": "string"}},
                "required": ["pattern"],
            },
        },
    },
]

# -- New in s02: dispatch map (replaces s01's hard-coded run_bash call) --
TOOL_HANDLERS = {
    "bash": run_bash,
    "read_file": run_read,
    "write_file": run_write,
    "edit_file": run_edit,
    "glob": run_glob,
}

# -- New in s04: hook system (s03 permission logic now uses hooks) --

HOOKS = {"UserPromptSubmit": [], "PreToolUse": [], "PostToolUse": [], "Stop": []}


def register_hook(event: str, callback):
    HOOKS[event].append(callback)


def trigger_hooks(event: str, *args):
    for callback in HOOKS[event]:
        result = callback(*args)
        if result is not None:  # A hook result blocks this tool call.
            return result
    return None


# -- s03 permission check logic, now wrapped as a hook
DENY_LIST = ["rm -rf /", "sudo", "shutdown", "reboot", "mkfs", "dd if=", "> /dev/sda"]
DESTRUCTIVE_COMMAND_WORD = re.compile(
    r"(?i)(?:^|[;&|()\n])\s*(?:rm|del)(?=\s|$|[;&|()])"
)
DESTRUCTIVE = ["rm", "> /etc/", "chmod 777"]


def contains_destructive_command(command: str) -> bool:
    return bool(DESTRUCTIVE_COMMAND_WORD.search(command))


def permission_hook(tool_name: str, args: dict) -> str | None:
    """PreToolUse: s03 check_permission() logic moved here."""
    if tool_name == "bash":
        command = args.get("command", "")
        for pattern in DENY_LIST:
            if pattern in command:
                print(f"\n\033[31m[blocked]'{pattern}'\033[0m")
                return "Permission denied by deny list"

        if contains_destructive_command(command) or any(
            kw in command for kw in DESTRUCTIVE
        ):
            print("\n\033[33m[permission] Potentially destructive command\033[0m")
            print(f"   Tool: {tool_name}({args})")
            choice = input("   Allow? [y/N] ").strip().lower()
            if choice not in ("y", "yes"):
                return "Permission denied by user"

    # 注意：run_* 里的 safe_path 仍会硬拦一次，所以这里选 y 也可能拿到 Error 结果
    if tool_name in ("read_file", "write_file", "edit_file"):
        path = args.get("path", "")
        if not (WORKDIR / path).resolve().is_relative_to(WORKDIR):
            print("\n\033[33m[permission] Access outside workspace\033[0m")
            print(f"   Tool: {tool_name}({args})")
            choice = input("   Allow? [y/N] ").strip().lower()
            if choice not in ("y", "yes"):
                return "Permission denied by user"

    return None


def log_hook(tool_name: str, args: dict) -> None:
    """PreToolUse: log every tool call."""
    args_preview = str(list(args.values())[:2])[:60]
    print(f"\033[90m[HOOK] {tool_name}({args_preview})\033[0m")


def large_output_hook(tool_name: str, output: str) -> None:
    """PostToolUse: warn on large output."""
    if len(str(output)) > 20000:
        print(
            f"\033[33m[HOOK] Large output from {tool_name}: {len(str(output))} chars\033[0m"
        )


# UserPromptSubmit hook: log user input before it reaches the LLM
def context_inject_hook(query: str):
    print(f"\033[90m[HOOK] UserPromptSubmit: working in {WORKDIR}\033[0m")


# Stop hook: print summary when loop is about to exit
def summary_hook(messages: list):
    # OpenAI 形状：工具结果是独立 role="tool" 消息，没有 Anthropic 的 type="tool_result"
    tool_count = sum(
        1 for m in messages if isinstance(m, dict) and m.get("role") == "tool"
    )
    print(f"\033[90m[HOOK] Stop: session used {tool_count} tool calls\033[0m")


register_hook("UserPromptSubmit", context_inject_hook)
register_hook("PreToolUse", log_hook)  # 先记录，被拦截的调用也留痕
register_hook("PreToolUse", permission_hook)  # 返回非 None 即拦截
register_hook("PostToolUse", large_output_hook)
register_hook("Stop", summary_hook)


def agent_loop(messages: list):
    for turn in range(1, 50):
        print(f"「turn {turn}」-----------------\n")
        # system 在 OpenAI 里是 messages 的第一条消息，不是顶层参数
        response = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "system", "content": SYSTEM}, *messages],
            tools=TOOLS,
        )
        msg = response.choices[0].message

        # Append assistant turn (tool_calls 必须原样带回，否则下一轮 400)
        messages.append(msg.model_dump(exclude_none=True))

        # If the model didn't call a tool, we're done
        tool_calls = msg.tool_calls or []
        if not tool_calls:
            force = trigger_hooks("Stop", messages)
            if force:
                messages.append({"role": "user", "content": force})
                continue
            return

        # Execute each tool call; OpenAI 的入参是 JSON 字符串，不是现成的 dict
        for call in tool_calls:
            function = call.function
            print(f"-------function: {function} ----------")

            try:
                args = json.loads(function.arguments or "{}")
            except json.JSONDecodeError as e:
                # 参数解析失败也必须回一条 tool 消息，保持 tool_call_id 配对
                print(f"\033[31m[error] invalid tool arguments: {e}\033[0m")
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": f"Error: invalid JSON arguments: {e}",
                    }
                )
                continue

            if not isinstance(args, dict):
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": "Error: tool arguments must be a JSON object",
                    }
                )
                continue

            print("-------tool_calls_args:----------")
            print(f"\033[33m$ {args}\033[0m")

            # s04 change: hooks decide permission instead of hard-coded check
            blocked = trigger_hooks("PreToolUse", function.name, args)
            if blocked is not None:
                print("\n-------tool_calls_result:----------")
                print(f" {blocked} \n")
                # OpenAI 形状：role=tool + tool_call_id，缺了它下一轮请求就是非法消息
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": str(blocked),
                    }
                )
                continue

            handler = TOOL_HANDLERS.get(function.name)
            try:
                call_results = (
                    handler(**args)
                    if handler
                    else f"Error: Tool {function.name} not found"
                )
            except Exception as e:
                # 工具异常必须隔离在单个 call 内，否则 tool_calls 缺配对会让下轮请求 400
                call_results = f"Error: tool {function.name} failed: {e}"
            call_results = str(call_results)
            trigger_hooks("PostToolUse", function.name, call_results)
            print("\n-------tool_calls_result:----------")
            print(f" {call_results[:200]} \n")
            # Feed tool result back as role=tool, loop continues
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": call_results,
                }
            )


if __name__ == "__main__":
    print("s04: Hooks")
    print("Enter a question, press Enter to send. Type q to quit.\n")

    history = []
    while True:
        try:
            # \001/\002 tell Readline the ANSI escapes have zero display width.
            query = input("\001\033[36m\002s04 >> \001\033[0m\002")
        except (EOFError, KeyboardInterrupt):
            break
        if not query.strip():
            continue
        if query.strip().lower() in ("q", "exit"):
            break

        trigger_hooks("UserPromptSubmit", query)
        history.append({"role": "user", "content": query})
        agent_loop(history)
        # Print the model's final text response (OpenAI 下就是普通字符串)
        final = history[-1].get("content")
        if isinstance(final, str) and final.strip():
            print("-------final----------\n")
            print(f" {final} \n")
            print("------------------\n")
        else:
            # content 为 None 时上面不打印，看起来像“卡住了”，这里给个明确提示
            print("\033[90m(no assistant text this turn)\033[0m\n")
        print()
