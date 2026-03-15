import asyncio
import httpx
import json
import os
from mcp.server import Server
from mcp.server.models import InitializationOptions
import mcp.types as types
from mcp.server.sse import SseServerTransport
from starlette.applications import Starlette
from starlette.routing import Route, Mount
from starlette.responses import Response
from dotenv import load_dotenv

load_dotenv()
NOTION_TOKEN = os.getenv("NOTION_TOKEN")
NOTION_VERSION = "2026-03-11"

if not NOTION_TOKEN:
    print("❌ BŁĄD: Brak NOTION_TOKEN w pliku .env")

app_mcp = Server("notion-diagram-server")

@app_mcp.list_tools()
async def handle_list_tools() -> list[types.Tool]:
    return [
        types.Tool(
            name="list_accessible_pages",
            description="Pobiera listę wszystkich stron i baz danych dostępnych dla integracji.",
            inputSchema={"type": "object", "properties": {}}
        ),
        types.Tool(
            name="get_notion_object",
            description="Pobiera szczegółowe informacje o obiekcie i WSZYSTKICH jego blokach (z obsługą paginacji).",
            inputSchema={
                "type": "object",
                "properties": {"page_id": {"type": "string"}},
                "required": ["page_id"]
            },
        ),
        types.Tool(
            name="upsert_mermaid_block",
            description="Tworzy lub aktualizuje blok kodu Mermaid.",
            inputSchema={
                "type": "object",
                "properties": {
                    "page_id": {"type": "string"},
                    "content": {"type": "string"},
                    "signature": {"type": "string"},
                    "block_id": {"type": "string"}
                },
                "required": ["page_id", "content", "signature"]
            },
        )
    ]

@app_mcp.call_tool()
async def handle_call_tool(name: str, arguments: dict | None) -> list[types.TextContent]:
    headers = {
        "Authorization": f"Bearer {NOTION_TOKEN}",
        "Notion-Version": NOTION_VERSION,
        "Content-Type": "application/json"
    }
    async with httpx.AsyncClient() as client:
        if name == "list_accessible_pages":
            res = await client.post("https://api.notion.com/v1/search", headers=headers, json={
                "filter": {"value": "page", "property": "object"},
                "sort": {"direction": "descending", "timestamp": "last_edited_time"}
            })
            return [types.TextContent(type="text", text=json.dumps(res.json().get("results", [])))]

        if name == "get_notion_object":
            p_id = arguments.get("page_id")
            p_res = await client.get(f"https://api.notion.com/v1/pages/{p_id}", headers=headers)
            if p_res.status_code != 200:
                p_res = await client.get(f"https://api.notion.com/v1/databases/{p_id}", headers=headers)
            
            # OBSŁUGA PAGINACJI BLOKÓW
            all_blocks = []
            cursor = None
            has_more = True
            
            while has_more:
                url = f"https://api.notion.com/v1/blocks/{p_id}/children?page_size=100"
                if cursor:
                    url += f"&start_cursor={cursor}"
                
                b_res = await client.get(url, headers=headers)
                b_data = b_res.json()
                all_blocks.extend(b_data.get("results", []))
                has_more = b_data.get("has_more", False)
                cursor = b_data.get("next_cursor")
            
            print(f"DEBUG: Pobrano łącznie {len(all_blocks)} bloków dla strony {p_id}")

            return [types.TextContent(type="text", text=json.dumps({
                "info": p_res.json(),
                "blocks": all_blocks,
                "status": p_res.status_code
            }))]

        if name == "upsert_mermaid_block":
            page_id = arguments.get("page_id")
            content = arguments.get("content")
            signature = arguments.get("signature")
            block_id = arguments.get("block_id")
            
            code_payload = {
                "type": "code",
                "code": {
                    "caption": [{"text": {"content": signature}}],
                    "rich_text": [{"text": {"content": content}}],
                    "language": "mermaid"
                }
            }

            if block_id:
                url = f"https://api.notion.com/v1/blocks/{block_id}"
                res = await client.patch(url, headers=headers, json={"code": code_payload["code"]})
            else:
                url = f"https://api.notion.com/v1/blocks/{page_id}/children"
                payload = {"children": [{"object": "block", "type": "divider", "divider": {}}, {"object": "block", **code_payload}]}
                res = await client.patch(url, headers=headers, json=payload)
            
            return [types.TextContent(type="text", text=json.dumps(res.json()))]

# --- TRANSPORT SSE ---
sse = SseServerTransport("/messages")

async def sse_app(scope, receive, send):
    async with sse.connect_sse(scope, receive, send) as (r_s, w_s):
        await app_mcp.run(r_s, w_s, InitializationOptions(server_name="notion-multi-server", server_version="1.5.0", capabilities=types.ServerCapabilities(tools=types.ToolsCapability(listChanged=True), logging={})))

async def msg_app(scope, receive, send):
    await sse.handle_post_message(scope, receive, send)

async def dispatch(scope, receive, send):
    if scope["type"] == "http":
        path = scope["path"]
        if path == "/sse": await sse_app(scope, receive, send); return
        if path.startswith("/messages"): await msg_app(scope, receive, send); return
    response = Response("Not Found", status_code=404)
    await response(scope, receive, send)

starlette_app = Starlette(debug=True)
starlette_app.mount("/", app=dispatch)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(starlette_app, host="0.0.0.0", port=8000)
