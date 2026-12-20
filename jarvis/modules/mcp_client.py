"""Минимальный MCP-клиент (Model Context Protocol) поверх stdio.

JARVIS подключается к внешним MCP-серверам и отдаёт их инструменты
языковой модели наравне со встроенными (bash/read/write/…). Транспорт —
stdin/stdout серверного процесса, сообщения — JSON-RPC 2.0, по одному
JSON-объекту в строке.

Реализация сознательно без внешних зависимостей (нет SDK `mcp`):
рукиш `initialize` → `notifications/initialized` → `tools/list` → `tools/call`.

Пример конфига (config.yaml)::

    mcp:
      enabled: true
      servers:
        - name: filesystem
          command: npx
          args: ["-y", "@modelcontextprotocol/server-filesystem", "/home/user"]
"""

from __future__ import annotations

import json
import logging
import select
import subprocess
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from jarvis._env import sanitized_env

logger = logging.getLogger(__name__)

PROTOCOL_VERSION = "2024-11-05"
CLIENT_NAME = "jarvis"
CLIENT_VERSION = "1.0"
DEFAULT_TIMEOUT = 30.0
MCP_PREFIX = "mcp__"


class MCPError(RuntimeError):
    """Ошибка протокола MCP (ответ сервера с error)."""


@dataclass
class MCPServer:
    """Описание одного MCP-сервера из конфига."""

    name: str
    command: str
    args: List[str] = field(default_factory=list)
    env: Dict[str, str] = field(default_factory=dict)


class MCPClient:
    """Синхронный MCP-клиент для одного stdio-сервера."""

    def __init__(self, server: MCPServer, timeout: float = DEFAULT_TIMEOUT):
        self.server = server
        self.timeout = timeout
        self._proc: Optional[subprocess.Popen] = None
        self._id = 0
        self.tools: List[Dict[str, Any]] = []

    # ── Транспорт ─────────────────────────────────────────────
    def start(self) -> None:
        """Запускает серверный процесс и выполняет handshake."""
        env = sanitized_env()
        env.update(self.server.env)
        cmd = [self.server.command, *self.server.args]
        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
            env=env,
        )
        try:
            self._initialize()
            self.tools = self.list_tools()
        except Exception:
            self.close()
            raise

    def _initialize(self) -> None:
        self._request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": CLIENT_NAME, "version": CLIENT_VERSION},
            },
        )
        # Уведомление без id — сервер не отвечает.
        self._notify("notifications/initialized", {})

    def _read_message(self, timeout: float) -> Dict[str, Any]:
        assert self._proc is not None and self._proc.stdout is not None
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(
                    f"MCP-сервер '{self.server.name}' не ответил вовремя"
                )
            ready, _, _ = select.select([self._proc.stdout], [], [], remaining)
            if not ready:
                continue
            line = self._proc.stdout.readline()
            if not line:
                if self._proc.poll() is not None:
                    raise MCPError(f"MCP-сервер '{self.server.name}' завершился")
                continue
            line = line.strip()
            if not line:
                continue
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                logger.debug("MCP %s: пропускаю не-JSON строку", self.server.name)
                continue

    def _send(self, message: Dict[str, Any]) -> None:
        assert self._proc is not None and self._proc.stdin is not None
        self._proc.stdin.write(json.dumps(message) + "\n")
        self._proc.stdin.flush()

    def _notify(self, method: str, params: Dict[str, Any]) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def _request(
        self, method: str, params: Dict[str, Any], timeout: Optional[float] = None
    ) -> Dict[str, Any]:
        self._id += 1
        req_id = self._id
        self._send({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
        limit = timeout or self.timeout
        while True:
            resp = self._read_message(limit)
            if resp.get("id") != req_id:
                # Чужой запрос/уведомление сервера — игнорируем.
                continue
            if "error" in resp:
                err = resp["error"]
                raise MCPError(f"{method}: {err.get('message', err)}")
            return resp.get("result", {})

    def list_tools(self) -> List[Dict[str, Any]]:
        result = self._request("tools/list", {})
        tools = result.get("tools", [])
        return tools if isinstance(tools, list) else []

    def call_tool(self, name: str, arguments: Dict[str, Any]) -> str:
        result = self._request(
            "tools/call", {"name": name, "arguments": arguments or {}}
        )
        return _format_result(result)

    def close(self) -> None:
        if self._proc is None:
            return
        proc = self._proc
        self._proc = None
        try:
            if proc.stdin:
                proc.stdin.close()
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        except Exception:
            pass


def _format_result(result: Dict[str, Any]) -> str:
    """Превращает результат tools/call MCP в строку для модели."""
    if result.get("isError"):
        prefix = "Ошибка MCP: "
    else:
        prefix = ""
    content = result.get("content")
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text", "")))
            elif isinstance(item, dict):
                parts.append(json.dumps(item, ensure_ascii=False))
        text = "\n".join(p for p in parts if p)
        return prefix + (text or "OK")
    if content is None:
        return prefix + "OK"
    return prefix + str(content)


def _to_openai_schema(server_name: str, tool: Dict[str, Any]) -> Dict[str, Any]:
    """MCP-инструмент → OpenAI function schema с неймспейсом по серверу."""
    name = str(tool.get("name", ""))
    schema = tool.get("inputSchema")
    if not isinstance(schema, dict) or not schema:
        schema = {"type": "object", "properties": {}}
    return {
        "type": "function",
        "function": {
            "name": f"{MCP_PREFIX}{server_name}__{name}",
            "description": str(tool.get("description", "")) or f"MCP tool {name}",
            "parameters": schema,
        },
    }


class MCPManager:
    """Управляет набором MCP-серверов и их инструментами."""

    def __init__(self, servers: List[MCPServer], timeout: float = DEFAULT_TIMEOUT):
        self._servers = servers
        self._timeout = timeout
        self._clients: Dict[str, MCPClient] = {}
        # Полное имя инструмента → (server name, tool name)
        self._routes: Dict[str, tuple] = {}
        self._started = False

    @classmethod
    def from_config(cls, mcp_cfg: Optional[Dict[str, Any]]) -> "MCPManager":
        """Строит менеджер из секции config['mcp'] (может быть None)."""
        cfg = mcp_cfg or {}
        servers: List[MCPServer] = []
        if cfg.get("enabled"):
            for item in cfg.get("servers", []) or []:
                if not isinstance(item, dict) or not item.get("name"):
                    continue
                command = str(item.get("command", "")).strip()
                if not command:
                    logger.warning(
                        "⚠️ MCP-сервер '%s' без command — пропускаю", item.get("name")
                    )
                    continue
                servers.append(
                    MCPServer(
                        name=str(item["name"]),
                        command=command,
                        args=[str(a) for a in item.get("args", []) or []],
                        env={
                            str(k): str(v) for k, v in (item.get("env") or {}).items()
                        },
                    )
                )
        return cls(servers)

    @property
    def enabled(self) -> bool:
        return bool(self._servers)

    def start(self) -> None:
        """Запускает все серверы; при ошибке одного — логирует и продолжает."""
        if self._started:
            return
        self._started = True
        for server in self._servers:
            client = MCPClient(server, timeout=self._timeout)
            try:
                client.start()
            except Exception as e:
                logger.warning("⚠️ MCP-сервер '%s' не запустился: %s", server.name, e)
                client.close()
                continue
            self._clients[server.name] = client
            for tool in client.tools:
                full = f"{MCP_PREFIX}{server.name}__{tool.get('name', '')}"
                self._routes[full] = (server.name, str(tool.get("name", "")))
            logger.info(
                "🔌 MCP-сервер '%s': %d инструментов", server.name, len(client.tools)
            )

    def tool_schemas(self) -> List[Dict[str, Any]]:
        """OpenAI-схемы всех инструментов всех серверов."""
        schemas = []
        for name, client in self._clients.items():
            for tool in client.tools:
                schemas.append(_to_openai_schema(name, tool))
        return schemas

    def has_tool(self, full_name: str) -> bool:
        return full_name in self._routes

    def call(self, full_name: str, arguments: Dict[str, Any]) -> str:
        route = self._routes.get(full_name)
        if route is None:
            return f"Unknown MCP tool: {full_name}"
        server_name, tool_name = route
        client = self._clients.get(server_name)
        if client is None:
            return f"MCP server '{server_name}' недоступен"
        try:
            return client.call_tool(tool_name, arguments or {})
        except Exception as e:
            logger.error("Ошибка MCP-инструмента %s: %s", full_name, e)
            return f"Ошибка MCP-инструмента {tool_name}: {e}"

    def close(self) -> None:
        for client in self._clients.values():
            client.close()
        self._clients.clear()
        self._routes.clear()
        self._started = False
