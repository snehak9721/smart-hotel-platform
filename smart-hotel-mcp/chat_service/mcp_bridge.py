from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER_SCRIPT = str(Path(__file__).parent.parent / "mcp_server" / "server.py")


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

    def coerce_args(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Coerce arg types to match the tool's JSON Schema declarations."""
        schema = self._tool_schemas.get(tool_name, {})
        coerced: dict[str, Any] = {}
        for key, value in arguments.items():
            expected = schema.get(key, "string")
            try:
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


# from __future__ import annotations

# import json
# from pathlib import Path
# from typing import Any, Optional

# from mcp import ClientSession, StdioServerParameters
# from mcp.client.stdio import stdio_client

# # Resolve path to the MCP server script relative to this file
# SERVER_SCRIPT = str(Path(__file__).parent.parent / "mcp_server" / "server.py")


# def _to_groq_tool(mcp_tool) -> dict:
#     """Convert an MCP tool definition into Groq's function-calling format."""
#     return {
#         "type": "function",
#         "function": {
#             "name":        mcp_tool.name,
#             "description": mcp_tool.description or "",
#             "parameters":  mcp_tool.inputSchema,
#         },
#     }


# class MCPBridge:
#     """
#     Async context manager that spawns the MCP server subprocess and holds
#     a live ClientSession for the duration of one chat request/agentic loop.

#     Usage:
#         async with MCPBridge() as bridge:
#             tools = await bridge.list_groq_tools()
#             result = await bridge.call_tool("get_occupancy", {})
#     """

#     def __init__(self):
#         self._transport_cm = None
#         self._session_cm   = None
#         self._session: Optional[ClientSession] = None
#         # Populated by list_groq_tools(): { tool_name -> { param_name -> json-schema type } }
#         self._tool_schemas: dict[str, dict[str, str]] = {}

#     async def __aenter__(self) -> MCPBridge:
#         server_params = StdioServerParameters(
#             command="python",
#             args=[SERVER_SCRIPT],
#         )
#         self._transport_cm = stdio_client(server_params)
#         read, write = await self._transport_cm.__aenter__()

#         self._session_cm = ClientSession(read, write)
#         self._session    = await self._session_cm.__aenter__()
#         await self._session.initialize()
#         return self

#     async def __aexit__(self, *exc_info) -> None:
#         # Session must be closed BEFORE the transport so the subprocess has a
#         # chance to shut down cleanly. Swallow errors on both steps — the
#         # stdio transport raises a TaskGroup exception when the server process
#         # exits and closes its pipes, which is normal and expected.
#         if self._session_cm:
#             try:
#                 await self._session_cm.__aexit__(*exc_info)
#             except Exception:
#                 pass
#         if self._transport_cm:
#             try:
#                 await self._transport_cm.__aexit__(*exc_info)
#             except Exception:
#                 pass

#     async def list_groq_tools(self) -> list[dict]:
#         """Return all MCP tools converted to Groq function-calling format.
#         Also caches each tool's inputSchema so call_tool can coerce types correctly."""
#         result = await self._session.list_tools()

#         # Cache schema per tool: { tool_name -> { param_name -> json-schema type string } }
#         self._tool_schemas = {}
#         for t in result.tools:
#             props = (t.inputSchema or {}).get("properties", {})
#             self._tool_schemas[t.name] = {
#                 param: info.get("type", "string")
#                 for param, info in props.items()
#             }

#         return [_to_groq_tool(t) for t in result.tools]

#     def _coerce_args(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
#         """
#         Coerce argument values to the types declared in the tool's JSON Schema.

#         The LLM sometimes returns integers as strings (e.g. room_id="203").
#         Rather than hardcoding field names, we look up the declared type from
#         the cached schema and coerce accordingly — so every tool gets the right
#         types automatically, including future ones.
#         """
#         schema = self._tool_schemas.get(tool_name, {})
#         coerced: dict[str, Any] = {}
#         for key, value in arguments.items():
#             expected_type = schema.get(key, "string")
#             try:
#                 if expected_type == "integer" and isinstance(value, str) and value.isdigit():
#                     coerced[key] = int(value)
#                 elif expected_type == "number" and isinstance(value, str):
#                     coerced[key] = float(value)
#                 elif expected_type == "boolean" and isinstance(value, str):
#                     coerced[key] = value.lower() in ("true", "1", "yes")
#                 else:
#                     coerced[key] = value
#             except (ValueError, TypeError):
#                 coerced[key] = value  # fall back to original if coercion fails
#         return coerced

#     async def call_tool(self, name: str, arguments: dict[str, Any]) -> str:
#         """
#         Invoke a tool on the MCP server and return its result as a string.
#         Coerces argument types against the tool's own schema before calling,
#         so the LLM passing room_id="203" instead of 203 never causes a 400.
#         """
#         coerced_args = self._coerce_args(name, arguments)

#         result = await self._session.call_tool(name, coerced_args)
#         parts = [
#             block.text
#             for block in result.content
#             if hasattr(block, "text")
#         ]
#         return "\n".join(parts) if parts else json.dumps({"result": "ok", "content": "empty"})