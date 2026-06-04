from __future__ import annotations

import os
import json
from datetime import date

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from groq import Groq
from dotenv import load_dotenv

from mcp_bridge import MCPBridge

load_dotenv()

app = FastAPI(title="Smart Hotel Chat Service", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

groq_client = Groq(api_key=os.getenv("GROQ_API_KEY"))

MODEL = "llama-3.3-70b-versatile"
MAX_TOOL_ROUNDS = 10

_today = date.today().isoformat()
SYSTEM_PROMPT = f"""You are a hotel management assistant. Today is {_today}.

Rules:
- Use tools to answer questions. Never mention tools in responses.
- Before creating a reservation always ask for: guest name, check-in date, check-out date.
- Confirm booking details with user before proceeding.
- Respond in plain English only. No code, no JSON, no special syntax.
"""


class Message(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    message: str
    history: list[Message] = []


class ChatResponse(BaseModel):
    response: str
    tools_called: list[str]


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    if not os.getenv("GROQ_API_KEY"):
        raise HTTPException(status_code=500, detail="GROQ_API_KEY is not set.")

    async with MCPBridge() as bridge:
        tools = await bridge.list_groq_tools()
        print("TOOLS SENT TO GROQ:", json.dumps(tools, indent=2))

        messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
        for turn in req.history:
            messages.append({"role": turn.role, "content": turn.content})
        messages.append({"role": "user", "content": req.message})

        tools_called: list[str] = []

        for _ in range(MAX_TOOL_ROUNDS):
            try:
                response = groq_client.chat.completions.create(
                    model=MODEL,
                    messages=messages,
                    tools=tools,
                    tool_choice="auto",
                )
            except Exception as exc:
                err_str = str(exc)
                if "tool_use_failed" in err_str or "tool call validation failed" in err_str:
                    print(f"Tool-use failed, retrying with tool_choice=none: {exc}")
                    try:
                        response = groq_client.chat.completions.create(
                            model=MODEL,
                            messages=messages,
                            tool_choice="none",
                        )
                        text = response.choices[0].message.content or "I encountered an issue calling that tool. Please rephrase your request."
                        return ChatResponse(response=text, tools_called=tools_called)
                    except Exception as retry_exc:
                        raise HTTPException(status_code=502, detail=f"LLM API error: {retry_exc}")
                raise HTTPException(status_code=502, detail=f"LLM API error: {exc}")

            choice        = response.choices[0]
            assistant_msg = choice.message

            if choice.finish_reason != "tool_calls" or not assistant_msg.tool_calls:
                text = assistant_msg.content or ""
                messages.append({"role": "assistant", "content": text})
                return ChatResponse(
                    response=text or "Action completed.",
                    tools_called=tools_called,
                )

            # Build coerced tool-call list
            coerced_tool_calls = []
            for tc in assistant_msg.tool_calls:
                fn_name  = tc.function.name
                fn_args  = {}   # FIX: always initialise before try so it's never None

                try:
                    fn_args = json.loads(tc.function.arguments) or {}
                except (json.JSONDecodeError, AttributeError) as e:
                    print(f"JSON parse error for {fn_name}: {e}")
                    # fn_args stays {} — tool will be called with empty args
                    # and the downstream service will return a proper error

                has_placeholder = any(
                    isinstance(v, str) and "<" in v and ">" in v
                    for v in fn_args.values()
                )

                if has_placeholder:
                    print(f"Placeholder detected in {fn_name}, skipping: {fn_args}")
                    coerced_tool_calls.append({
                        "id":            tc.id,
                        "fn_name":       fn_name,
                        "arguments_json": tc.function.arguments,
                        "coerced":       {},
                        "skip":          True,
                    })
                    continue

                coerced = bridge.coerce_args(fn_name, fn_args)
                coerced_tool_calls.append({
                    "id":             tc.id,
                    "fn_name":        fn_name,
                    "arguments_json": json.dumps(coerced),
                    "coerced":        coerced,
                    "skip":           False,
                })

            # Append assistant turn with coerced args into history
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

            # Execute each tool call
            for tc_dict in coerced_tool_calls:
                if tc_dict["skip"]:
                    messages.append({
                        "role":         "tool",
                        "tool_call_id": tc_dict["id"],
                        "content":      json.dumps({"error": "Placeholder value — please provide a real value."}),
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

        return ChatResponse(
            response="Reached the maximum number of tool-call rounds without a final answer.",
            tools_called=tools_called,
        )


@app.get("/health")
async def health():
    return {"status": "chat service is running", "model": MODEL}