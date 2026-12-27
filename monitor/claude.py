"""One tool-less headless Claude Code call (`claude -p`) on the user's subscription.

The prompt may hold untrusted text, so the child gets no tools, no MCP servers, no
customizations or settings files, an empty directory and no API key.
"""

import json
import logging
import os
import subprocess
import tempfile

log = logging.getLogger(__name__)

# Not --bare: that mode cannot use the subscription login.
FLAGS = ["-p", "--safe-mode", "--restricted", "--tools", "", "--disallowedTools", "mcp__*",
         "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands", "--no-chrome",
         "--no-session-persistence", "--permission-mode", "dontAsk", "--permission-prompts", "none",
         "--output-format", "stream-json", "--verbose"]
KEEP = ("CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR")  # where the login may live


def _env():
    return {k: v for k, v in os.environ.items()
            if k in KEEP or not k.startswith(("ANTHROPIC_", "CLAUDE"))}


def ask(system, prompt, schema, model, effort, timeout=900):
    """(schema-shaped data, model id that answered, raw JSON text).

    Raises if claude is missing, not logged in, rate limited, too slow or answers badly.
    """
    cmd = ["claude", *FLAGS, "--model", model, "--effort", effort,
           "--system-prompt", system, "--json-schema", json.dumps(schema)]
    with tempfile.TemporaryDirectory() as empty:
        try:
            p = subprocess.run(cmd, input=prompt, cwd=empty, env=_env(), capture_output=True,
                               encoding="utf-8", timeout=timeout)
        except subprocess.TimeoutExpired:  # its message would repeat the whole command
            raise RuntimeError(f"claude timed out after {timeout}s") from None
    events = []
    for line in p.stdout.splitlines():
        if line.startswith("{"):
            events.append(json.loads(line))
    result = next((e for e in reversed(events) if e.get("type") == "result"), None)
    if p.returncode or result is None or result.get("is_error"):
        why = (result or {}).get("result") or p.stderr.strip() or p.stdout.strip()
        raise RuntimeError(f"claude exit {p.returncode}: {str(why)[-500:]}")
    init = next((e for e in events if e.get("subtype") == "init"), {})
    # fail closed if a CLI update ever hands the child a tool
    if init.get("tools") != ["StructuredOutput"] or init.get("mcp_servers") != []:
        raise RuntimeError(f"claude had tools: {init.get('tools')} {init.get('mcp_servers')}")
    data = result.get("structured_output")
    if data is None:
        raise ValueError(f"no structured output (stop_reason {result.get('stop_reason')})")
    used = [e["message"]["model"] for e in events if e.get("type") == "assistant"]
    model = used[-1] if used else model
    u = result.get("usage", {})
    log.info("claude: %s in=%s cache_write=%s cache_read=%s out=%s %.0fs", model,
             u.get("input_tokens"), u.get("cache_creation_input_tokens"),
             u.get("cache_read_input_tokens"), u.get("output_tokens"),
             result.get("duration_ms", 0) / 1000)
    return data, model, json.dumps(data, ensure_ascii=False)
