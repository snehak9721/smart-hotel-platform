#!/usr/bin/env python3
"""
Terminal-based Smart Hotel Chat App
Interactive chat interface with automatic history management
"""

from __future__ import annotations

import os
import json
import asyncio
import sys
from typing import List, Dict

from groq import Groq
from dotenv import load_dotenv
from mcp_bridge import MCPBridge

load_dotenv()

MODEL           = "llama-3.3-70b-versatile"
MAX_TOOL_ROUNDS = 10
EXIT_COMMANDS   = ["quit", "exit", "bye", "goodbye"]

SYSTEM_PROMPT = """You are a smart hotel management assistant with access to tools
that control rooms, reservations, housekeeping, and guest requests.

Guidelines:
- Be concise and professional.
- When performing an action (e.g. check-in), always confirm it succeeded and
  summarise the key details (guest name, room, status).
- When listing data, present it in a readable way — not raw JSON.
- If a tool returns an error, explain it clearly and suggest next steps.
- Never guess IDs; if you need an ID you don't have, fetch the relevant list first.
- Always pass numeric IDs as plain numbers, never as quoted strings."""


class TerminalChatApp:
    def __init__(self):
        self.groq_client = Groq(api_key=os.getenv("GROQ_API_KEY"))
        self.conversation_history: List[Dict] = []

    async def process_message(self, user_message: str) -> tuple[str, list[str]]:
        if not os.getenv("GROQ_API_KEY"):
            return "Error: GROQ_API_KEY is not set in .env file", []

        async with MCPBridge() as bridge:
            tools = await bridge.list_groq_tools()

            messages: List[Dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
            messages.extend(self.conversation_history)
            messages.append({"role": "user", "content": user_message})

            tools_called: List[str] = []

            for _ in range(MAX_TOOL_ROUNDS):
                response = self.groq_client.chat.completions.create(
                    model=MODEL,
                    messages=messages,
                    tools=tools,
                    tool_choice="auto",
                )

                choice        = response.choices[0]
                assistant_msg = choice.message

                if choice.finish_reason != "tool_calls" or not assistant_msg.tool_calls:
                    final_response = assistant_msg.content or "Action completed."
                    self.conversation_history.append({"role": "user",      "content": user_message})
                    self.conversation_history.append({"role": "assistant", "content": final_response})
                    return final_response, tools_called

                # Build coerced tool-call list
                coerced_tool_calls = []
                for tc in assistant_msg.tool_calls:
                    fn_name = tc.function.name
                    try:
                        fn_args = json.loads(tc.function.arguments)
                    except (json.JSONDecodeError, AttributeError):
                        fn_args = {}

                    has_placeholder = any(
                        isinstance(v, str) and "<" in v and ">" in v
                        for v in fn_args.values()
                    )

                    coerced = {} if has_placeholder else bridge.coerce_args(fn_name, fn_args)

                    coerced_tool_calls.append({
                        "id":   tc.id,
                        "fn_name": fn_name,
                        "coerced": coerced,
                        "arguments_json": json.dumps(coerced) if not has_placeholder else tc.function.arguments,
                        "skip": has_placeholder,
                    })

                # Append assistant turn with coerced args in history
                messages.append({
                    "role":    "assistant",
                    "content": assistant_msg.content or "",
                    "tool_calls": [
                        {
                            "id":   t["id"],
                            "type": "function",
                            "function": {
                                "name":      t["fn_name"],
                                "arguments": t["arguments_json"],
                            },
                        }
                        for t in coerced_tool_calls
                    ],
                })

                # Execute tools
                for tc_dict in coerced_tool_calls:
                    if tc_dict["skip"]:
                        messages.append({
                            "role":         "tool",
                            "tool_call_id": tc_dict["id"],
                            "content":      json.dumps({"error": "Placeholder value detected."}),
                        })
                        continue

                    tools_called.append(tc_dict["fn_name"])
                    try:
                        tool_result = await bridge.call_tool(tc_dict["fn_name"], tc_dict["coerced"])
                    except Exception as exc:
                        tool_result = json.dumps({"error": str(exc)})

                    messages.append({
                        "role":         "tool",
                        "tool_call_id": tc_dict["id"],
                        "content":      tool_result,
                    })

            error_msg = "Reached maximum tool-call rounds without final answer."
            self.conversation_history.append({"role": "user",      "content": user_message})
            self.conversation_history.append({"role": "assistant", "content": error_msg})
            return error_msg, tools_called

    def display_welcome(self):
        print("\n" + "="*60)
        print("🏨  Smart Hotel Management Assistant")
        print("="*60)
        print(f"Using model: {MODEL}")
        print("Type your messages and press Enter to chat.")
        print(f"Type any of {EXIT_COMMANDS} to exit.")
        print("-"*60)

    def display_tools_called(self, tools_called: List[str]):
        if tools_called:
            print(f"\n🔧 Tools used: {', '.join(tools_called)}")

    async def run(self):
        self.display_welcome()
        while True:
            try:
                user_input = input("\n💬 You: ").strip()
                if user_input.lower() in EXIT_COMMANDS:
                    print("\n👋 Goodbye!")
                    break
                if not user_input:
                    continue
                print("\n🤔 Thinking...")
                response, tools_called = await self.process_message(user_input)
                print(f"\n🤖 Assistant: {response}")
                self.display_tools_called(tools_called)
            except KeyboardInterrupt:
                print("\n\n👋 Goodbye!")
                break
            except Exception as e:
                print(f"\n❌ Error: {e}")
                continue


def main():
    if not os.getenv("GROQ_API_KEY"):
        print("❌ Error: GROQ_API_KEY not found in .env file")
        sys.exit(1)
    app = TerminalChatApp()
    asyncio.run(app.run())


if __name__ == "__main__":
    main()