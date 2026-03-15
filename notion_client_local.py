import asyncio
import os
import json
from datetime import datetime, timezone
from google import genai
from mcp import ClientSession
from mcp.client.sse import sse_client
from dotenv import load_dotenv

load_dotenv()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
SERVER_URL = os.getenv("SERVER_URL", "http://localhost:8000/sse")
SIGNATURE_PREFIX = "--- Diagramify Sync: "
FORCE_UPDATE = False
FORCE_HARDCODED_DIAGRAM = False
HARDCODED_DIAGRAM = "graph TD\n  A[Start] --> B{Is it working?}\n  B -- Yes --> C[Super]\n  B -- Nope --> D[Debug]"

client_gemini = genai.Client(api_key=GEMINI_API_KEY)

async def process_single_page(session, page_id, title):
    """Przetwarza pojedynczą stronę: sprawdza zmiany i aktualizuje diagram."""
    print(f"\n--- Przetwarzanie: '{title}' ({page_id}) ---")
    
    try:
        # 1. Pobranie danych o stronie
        resp = await session.call_tool("get_notion_object", {"page_id": page_id})
        data = json.loads(resp.content[0].text)
        
        page_info = data["info"]
        blocks = data["blocks"]
        last_edited_notion = datetime.fromisoformat(page_info["last_edited_time"].replace("Z", "+00:00"))

        # 2. Analiza bloków
        existing_block_id = None
        last_sync_time = None
        text_content_parts = []

        for b in blocks:
            if b["type"] == "code":
                caption_list = b["code"].get("caption", [])
                caption_text = "".join([t["plain_text"] for t in caption_list])
                if caption_text.startswith(SIGNATURE_PREFIX):
                    existing_block_id = b["id"]
                    try:
                        ts_str = caption_text.split(SIGNATURE_PREFIX)[1].split(" ---")[0]
                        last_sync_time = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                    except: pass
            elif b["type"] == "paragraph":
                t = "".join([rt["plain_text"] for rt in b["paragraph"].get("rich_text", [])])
                if t.strip(): text_content_parts.append(t)

        # 3. Decyzja o aktualizacji
        should_update = False
        if FORCE_UPDATE:
            print("🔄 Wymuszono aktualizację.")
            should_update = True
        elif not existing_block_id:
            print("🆕 Brak diagramu na stronie.")
            should_update = True
        elif last_sync_time and last_edited_notion > last_sync_time:
            print(f"⚡ Wykryto zmiany (Notion: {last_edited_notion.strftime('%H:%M')} > Sync: {last_sync_time.strftime('%H:%M')})")
            should_update = True
        else:
            print(f"⌛ Strona jest aktualna.")

        # 4. Generowanie i wysyłka
        if should_update:
            full_text = "\n".join(text_content_parts)
            if not full_text.strip():
                print("⚠️ Pomijam: strona jest pusta.")
                return

            print("🤖 Gemini generuje nowy diagram (automatyczny dobór typu i poprawki składni)...")

            print("🤖 Gemini generuje nowy diagram...")
            prompt = (
                "Na podstawie poniższego tekstu stwórz najbardziej odpowiedni rodzaj diagramu Mermaid "
                "(np. Flowchart 'graph TD', Sequence Diagram 'sequenceDiagram', State Diagram 'stateDiagram', itp.). "
                "Dobierz typ diagramu tak, aby najlepiej oddawał strukturę i sens treści.\n\n"
                "KRYTYCZNE ZASADY SKŁADNI (ZŁAMANIE POWODUJE BŁĄD PARSOWANIA):\n"
                "1. Etykiety MUSZĄ być w cudzysłowach, np. id1[\"Tekst\"].\n"
                "2. BRAK SPACJI między nawiasami kształtu a cudzysłowem: id1{\"Tekst\"} jest POPRAWNE. id1{ \"Tekst\" } jest BŁĘDNE.\n"
                "3. CAŁY KOD MUSI MIEĆ MNIEJ NIŻ 2000 ZNAKÓW. Jeśli tekst jest zbyt długi, uprość diagram i pomiń mniej ważne szczegóły.\n"
                "4. W identyfikatorach (ID) używaj tylko liter i podkreślników, np. start_node, a nie 'start node'.\n"
                "5. Jeśli w tekście są pytania lub znaki specjalne, muszą one być wewnątrz cudzysłowów w etykiecie.\n"
                "6. DLA SEQUENCE DIAGRAM: Nigdy nie używaj 'box' do otaczania interakcji (strzałek). 'box' służy wyłącznie do grupowania definicji 'participant' na początku. Do grupowania kroków używaj 'rect', 'opt' lub 'alt'.\n"
                "7. Upewnij się, że każdy blok (rect, opt, alt, loop) jest poprawnie zamknięty słowem 'end'.\n"
                "8. Zwróć TYLKO czysty kod mermaid bez znaczników ```mermaid.\n"
                f"\nTekst do analizy:\n{full_text}"
            )

            if FORCE_HARDCODED_DIAGRAM:
                mermaid_code = HARDCODED_DIAGRAM
            else:
                response = client_gemini.models.generate_content(model="gemini-2.5-flash", contents=prompt)
                mermaid_code = response.text.strip().replace("```mermaid", "").replace("```", "")
                if len(mermaid_code) > 2000:
                    print(f"⚠️ Ostrzeżenie: Diagram zbyt długi ({len(mermaid_code)} znaków). Przycinanie...")
                    mermaid_code = mermaid_code[:1990] + "\n%% Truncated"

            current_sync_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            new_signature = f"{SIGNATURE_PREFIX}{current_sync_str} ---"

            args = {"page_id": page_id, "content": mermaid_code, "signature": new_signature}
            if existing_block_id:
                args["block_id"] = existing_block_id

            print(f"📤 Wysyłam do Notion ({'Aktualizacja' if existing_block_id else 'Nowy blok'})...")
            res_tool = await session.call_tool("upsert_mermaid_block", args)
            result = json.loads(res_tool.content[0].text)
            if "id" in result:
                print(f"✅ SUKCES: Blok {result['id']} został przetworzony.")
            else:
                print(f"❌ SERWER ODPOWIEDZIAŁ, ALE BRAK ID BLOKU: {result}")


    except Exception as e:
        print(f"❌ Błąd podczas przetwarzania strony: {e}")


async def main():
    print(f"Łączenie z serwerem MCP: {SERVER_URL}")
    
    try:
        async with sse_client(url=SERVER_URL) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                print("✅ Połączono! Pobieram listę wszystkich dostępnych stron...")

                # 1. Pobranie wszystkich dostępnych stron
                resp_list = await session.call_tool("list_accessible_pages", {})
                pages = json.loads(resp_list.content[0].text)
                
                print(f"Znaleziono {len(pages)} stron do sprawdzenia.")

                # 2. Pętla po stronach
                for page in pages:
                    page_id = page["id"]
                    title = "Bez tytułu"
                    props = page.get("properties", {})
                    for p in props.values():
                        if p.get("type") == "title" and p.get("title"):
                            title = p["title"][0]["plain_text"]
                            break
                    
                    await process_single_page(session, page_id, title)

                print("\n🏁 Proces zakończony dla wszystkich stron.")

    except Exception as e:
        print(f"❌ BŁĄD KRYTYCZNY: {e}")

if __name__ == "__main__":
    asyncio.run(main())
