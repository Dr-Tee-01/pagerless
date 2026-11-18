"""The live reasoning page (step 7.3): watch the agent investigate, as it happens.

    uv run python -m pagerless.ui          → http://127.0.0.1:8012 (this Mac only)
    uv run python -m pagerless.agent --live "gateway 5xx error rate above 5% for the last minute"

Server-Sent Events (SSE): the browser opens ONE long HTTP request (EventSource) and the server keeps
writing `data: …` lines to it. One-way (server → browser), plain HTTP, reconnects by itself: all a live
log needs. (WebSockets are two-way; we don't need that.)
On connect we send the stored history first (so a late page shows the story so far), then forward every
message published on the Redis channel.
"""

import asyncio
import json
from pathlib import Path

import redis.asyncio as aioredis
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, StreamingResponse

from pagerless.ui.live import CHANNEL, HISTORY, url

app = FastAPI(title="Pagerless live")
PAGE = (Path(__file__).parent / "page.html").read_text()


@app.get("/")
def page() -> HTMLResponse:
    return HTMLResponse(PAGE)


@app.get("/events")
async def events(request: Request) -> StreamingResponse:
    async def stream():
        r = aioredis.Redis.from_url(url())
        pubsub = r.pubsub()
        await pubsub.subscribe(CHANNEL)                      # subscribe FIRST, then read history: nothing lost
        try:
            for msg in await r.lrange(HISTORY, 0, -1):
                yield f"data: {msg.decode()}\n\n"
            idle = 0.0
            while not await request.is_disconnected():
                m = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if m:
                    idle = 0.0
                    yield f"data: {m['data'].decode()}\n\n"
                else:
                    idle += 1.0
                    if idle >= 15:                            # a comment line keeps proxies from closing it
                        idle = 0.0
                        yield ": keep-alive\n\n"
        finally:
            await pubsub.unsubscribe(CHANNEL)
            await r.aclose()

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/health")
async def health() -> dict:
    r = aioredis.Redis.from_url(url())
    try:
        await asyncio.wait_for(r.ping(), 1)
        return {"status": "ok", "history": await r.llen(HISTORY)}
    finally:
        await r.aclose()
