"""Tests for jarvis/modules/mcp_client.py (MCP stdio client)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from jarvis.modules.mcp_client import (
    MCPClient,
    MCPError,
    MCPManager,
    MCPServer,
    _to_openai_schema,
)

FAKE_SERVER = str(Path(__file__).parent / "fake_mcp_server.py")


def _server(name: str = "fake") -> MCPServer:
    return MCPServer(name=name, command=sys.executable, args=[FAKE_SERVER])


class TestFromConfig:
    def test_disabled_has_no_servers(self):
        mgr = MCPManager.from_config(
            {"enabled": False, "servers": [{"name": "a", "command": "x"}]}
        )
        assert mgr.enabled is False
        assert mgr.tool_schemas() == []

    def test_none_config(self):
        mgr = MCPManager.from_config(None)
        assert mgr.enabled is False

    def test_parses_and_skips_invalid(self):
        mgr = MCPManager.from_config(
            {
                "enabled": True,
                "servers": [
                    {
                        "name": "s1",
                        "command": "cmd1",
                        "args": ["a", 1],
                        "env": {"K": "V"},
                    },
                    {"name": "", "command": "cmd2"},
                    {"name": "s3", "command": "   "},
                    {"command": "cmd4"},
                    "notadict",
                ],
            }
        )
        assert [s.name for s in mgr._servers] == ["s1"]
        s = mgr._servers[0]
        assert s.args == ["a", "1"]
        assert s.env == {"K": "V"}


class TestClient:
    def test_handshake_and_call(self):
        client = MCPClient(_server())
        try:
            client.start()
            assert [t["name"] for t in client.tools] == ["echo"]
            assert client.call_tool("echo", {"text": "hi"}) == "echo: hi"
        finally:
            client.close()

    def test_unknown_tool_reports_error(self):
        client = MCPClient(_server())
        try:
            client.start()
            out = client.call_tool("nope", {})
            assert out.startswith("Ошибка MCP: ")
        finally:
            client.close()

    def test_timeout_on_silent_server(self):
        server = MCPServer(
            name="slow",
            command=sys.executable,
            args=["-c", "import time; time.sleep(5)"],
        )
        client = MCPClient(server, timeout=0.5)
        try:
            with pytest.raises((TimeoutError, MCPError)):
                client.start()
        finally:
            client.close()


class TestManager:
    def test_start_schemas_and_call(self):
        mgr = MCPManager.from_config(
            {
                "enabled": True,
                "servers": [
                    {"name": "fake", "command": sys.executable, "args": [FAKE_SERVER]}
                ],
            }
        )
        try:
            assert mgr.enabled is True
            mgr.start()
            assert mgr.has_tool("mcp__fake__echo")
            schemas = mgr.tool_schemas()
            assert len(schemas) == 1
            fn = schemas[0]["function"]
            assert fn["name"] == "mcp__fake__echo"
            assert fn["parameters"]["required"] == ["text"]
            assert mgr.call("mcp__fake__echo", {"text": "yo"}) == "echo: yo"
            assert "Unknown MCP tool" in mgr.call("mcp__nope__x", {})
        finally:
            mgr.close()

    def test_start_is_idempotent(self):
        mgr = MCPManager.from_config(
            {
                "enabled": True,
                "servers": [
                    {"name": "fake", "command": sys.executable, "args": [FAKE_SERVER]}
                ],
            }
        )
        try:
            mgr.start()
            first = mgr._clients["fake"]
            mgr.start()
            assert mgr._clients["fake"] is first
        finally:
            mgr.close()

    def test_close_clears_state(self):
        mgr = MCPManager.from_config(
            {
                "enabled": True,
                "servers": [
                    {"name": "fake", "command": sys.executable, "args": [FAKE_SERVER]}
                ],
            }
        )
        mgr.start()
        mgr.close()
        assert mgr._clients == {}
        assert mgr._routes == {}


class TestSchema:
    def test_defaults_for_bare_tool(self):
        schema = _to_openai_schema("srv", {"name": "t"})
        fn = schema["function"]
        assert fn["name"] == "mcp__srv__t"
        assert fn["description"] == "MCP tool t"
        assert fn["parameters"] == {"type": "object", "properties": {}}
