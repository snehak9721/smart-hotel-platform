from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER_SCRIPT = str(Path(__file__).parent.parent / "mcp_server" / "server.py")

_SERVICE_ENV_KEYS = (
    "RESERVATION_SERVICE_URL",
    "HOUSEKEEPING_SERVICE_URL",
    "ANALYTICS_SERVICE_URL",
)


def _subprocess_env() -> dict[str, str]:
    """Return the full parent environment with the three service URLs always set."""
    env = dict(os.environ)
    for key in _SERVICE_ENV_KEYS:
        val = os.getenv(key)
        if val:
            env[key] = val
    return env


def _to_groq_tool(mcp_tool) -> dict:
    """Convert an MCP tool definition into Groq's function-calling format."""
    return {
        "type": "function",
        "function": {
            "name":        mcp_tool.name,
            "description": mcp_tool.description or "",
            "parameters":  mcp_tool.inputSchema,
        },
    }


class MCPBridge:
    def __init__(self):
        self._transport_cm = None
        self._session_cm   = None
        self._session: Optional[ClientSession] = None
        self._tool_schemas: dict[str, dict[str, str]] = {}

    async def __aenter__(self) -> MCPBridge:
        server_params = StdioServerParameters(
            command="python3",
            args=[SERVER_SCRIPT],
            env=_subprocess_env(),
        )
        self._transport_cm = stdio_client(server_params)
        read, write = await self._transport_cm.__aenter__()

        self._session_cm = ClientSession(read, write)
        self._session    = await self._session_cm.__aenter__()
        await self._session.initialize()
        return self

    async def __aexit__(self, *exc_info) -> None:
        if self._session_cm:
            try:
                await self._session_cm.__aexit__(*exc_info)
            except Exception:
                pass
        if self._transport_cm:
            try:
                await self._transport_cm.__aexit__(*exc_info)
            except Exception:
                pass

    async def list_groq_tools(self) -> list[dict]:
        """Return all MCP tools in Groq format and cache their param schemas."""
        result = await self._session.list_tools()
        self._tool_schemas = {}
        for t in result.tools:
            props = (t.inputSchema or {}).get("properties", {})
            self._tool_schemas[t.name] = {
                param: info.get("type", "string")
                for param, info in props.items()
            }
        return [_to_groq_tool(t) for t in result.tools]

    def get_schema(self) -> dict[str, dict[str, str]]:
        """Expose cached schemas so app.py can coerce args before calling Groq."""
        return self._tool_schemas

    _ALWAYS_INT = {"room_id", "reservation_id", "request_id"}

    def coerce_args(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Coerce arg types to match the tool's JSON Schema declarations."""
        schema = self._tool_schemas.get(tool_name, {})
        coerced: dict[str, Any] = {}
        for key, value in arguments.items():
            try:
                if key in self._ALWAYS_INT:
                    coerced[key] = int(value)
                    continue
                expected = schema.get(key, "string")
                if expected == "integer" and isinstance(value, str) and value.lstrip("-").isdigit():
                    coerced[key] = int(value)
                elif expected == "number" and isinstance(value, str):
                    coerced[key] = float(value)
                elif expected == "boolean" and isinstance(value, str):
                    coerced[key] = value.lower() in ("true", "1", "yes")
                else:
                    coerced[key] = value
            except (ValueError, TypeError):
                coerced[key] = value
        return coerced

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> str:
        """Invoke a tool and return its result as a string."""
        coerced_args = self.coerce_args(name, arguments)
        result = await self._session.call_tool(name, coerced_args)
        parts = [
            block.text
            for block in result.content
            if hasattr(block, "text")
        ]
        return "\n".join(parts) if parts else json.dumps({"result": "ok", "content": "empty"})