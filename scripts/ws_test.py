# pip install websockets
import asyncio
import json
import sys

import websockets


async def main(token: str, query: str, url: str = "ws://localhost:8000/api/chat/ws") -> None:
    async with websockets.connect(url) as ws:
        await ws.send(json.dumps({"type": "auth", "token": token}))
        print(await ws.recv())  # {"type":"ready"}
        await ws.send(json.dumps({"type": "chat", "query": query}))
        while True:
            event = json.loads(await ws.recv())
            if event["type"] == "token":
                print(event["content"], end="", flush=True)
            else:
                print(f"\n[{event['type']}]", json.dumps(event, ensure_ascii=False)[:300])
            if event["type"] in ("done", "error"):
                break


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2]))