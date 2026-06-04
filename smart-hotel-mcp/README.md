# Smart Hotel MCP Server + Chat Service

A Model Context Protocol (MCP) server that wraps the Smart Hotel REST APIs,
paired with a FastAPI chat service powered by **Groq** (free LLM tier).

```
User → Chat Service (FastAPI)
          │
          ├─ Groq LLM (llama-3.3-70b-versatile, tool calling)
          │
          └─ MCP Client ──stdio──▶ MCP Server
                                       │
                          ┌────────────┼─────────────┐
                     :5001│       :5002│         :5003│
               Reservation     Housekeeping      Analytics
```

---

## Project structure

```
smart-hotel-mcp/
├── mcp_server/
│   ├── server.py          # 15 MCP tools — one per hotel API endpoint
│   └── requirements.txt
├── chat_service/
│   ├── app.py             # FastAPI app with agentic loop
│   ├── mcp_bridge.py      # Spawns MCP server, converts tools, relays calls
│   └── requirements.txt
├── .env.example
└── README.md
```

---

## Setup

### 1. Get a free Groq API key
Sign up at https://console.groq.com — no credit card required.

### 2. Configure environment
```bash
cp .env.example .env
# Edit .env and paste your GROQ_API_KEY
```

### 3. Install dependencies

**MCP server**
```bash
cd mcp_server
pip install -r requirements.txt
```

**Chat service**
```bash
cd chat_service
pip install -r requirements.txt
```

> Both environments need the `mcp` package. If you use a single virtualenv
> for the whole project, install both requirements files into it.

### 4. Run the chat service

Make sure your hotel services are running on ports 5001 / 5002 / 5003, then:

```bash
cd chat_service
uvicorn app:app --reload --port 8000
```

The MCP server is **spawned automatically** as a subprocess when the first
chat request arrives — you don't run it manually.

---

## API

### `POST /chat`

```json
{
  "message": "What rooms are currently available?",
  "history": []
}
```

**Response**
```json
{
  "response": "There are 3 available rooms: 101 (Double, $150/night), ...",
  "tools_called": ["list_rooms"]
}
```

Pass previous turns in `history` to maintain a multi-turn conversation:
```json
{
  "message": "Book room 101 for Alice Johnson",
  "history": [
    { "role": "user",      "content": "What rooms are available?" },
    { "role": "assistant", "content": "There are 3 available rooms: ..." }
  ]
}
```

### `GET /health`
Returns `{ "status": "chat service is running", "model": "llama-3.3-70b-versatile" }`

---

## MCP tools reference

| Tool | Maps to |
|---|---|
| `add_room` | POST /rooms |
| `list_rooms` | GET /rooms |
| `create_reservation` | POST /reservations |
| `checkin_guest` | PUT /reservations/{id}/checkin |
| `checkout_guest` | PUT /reservations/{id}/checkout |
| `list_reservations` | GET /reservations |
| `reservation_service_health` | GET /health (5001) |
| `update_room_cleaning_status` | POST /housekeeping/update |
| `get_cleaning_queue` | GET /housekeeping/queue |
| `housekeeping_service_health` | GET /health (5002) |
| `get_occupancy` | GET /analytics/occupancy |
| `submit_guest_request` | POST /requests |
| `get_pending_requests` | GET /requests/pending |
| `resolve_guest_request` | PUT /requests/{id}/resolve |
| `analytics_service_health` | GET /health (5003) |

---

## Adding a UI later

The MCP server and its `stdio` transport are **unaffected** by a UI migration.
Only the chat service changes — swap (or add) the `POST /chat` endpoint with a
**WebSocket** or **SSE** endpoint to stream tokens to the browser as they arrive.
The `MCPBridge` and the agentic loop remain identical.

---

## Notes

- `MAX_TOOL_ROUNDS = 10` in `app.py` — a safety cap. Increase if you have
  workflows that genuinely need more sequential tool calls.
- The MCP server subprocess is spawned **per request**. For production,
  consider keeping a persistent subprocess alive (connection pooling).
- Hotel service base URLs are read from `.env` and default to `localhost`.
