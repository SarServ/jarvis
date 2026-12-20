"""Мини-сервер MCP для тестов: JSON-RPC 2.0 по stdio.

Отвечает на initialize / tools/list / tools/call. Запускается как
отдельный процесс (см. tests/test_mcp_client.py).
"""

import json
import sys

TOOLS = [
    {
        "name": "echo",
        "description": "Повторяет переданный текст",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
    }
]


def _handle(msg):
    method = msg.get("method")
    if method == "initialize":
        return {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "serverInfo": {"name": "fake", "version": "1.0"},
        }
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        params = msg.get("params", {})
        name = params.get("name")
        args = params.get("arguments", {})
        if name == "echo":
            return {
                "content": [{"type": "text", "text": f"echo: {args.get('text', '')}"}]
            }
        return {
            "isError": True,
            "content": [{"type": "text", "text": f"unknown tool {name}"}],
        }
    return None  # signal error


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if msg.get("id") is None:  # notification
            continue
        result = _handle(msg)
        if result is None:
            resp = {
                "jsonrpc": "2.0",
                "id": msg["id"],
                "error": {"code": -32601, "message": "method not found"},
            }
        else:
            resp = {"jsonrpc": "2.0", "id": msg["id"], "result": result}
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
