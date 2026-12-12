import asyncio
import json
import os
import urllib.parse

import aiohttp

TOKEN = os.getenv("FLUXER_BOT_TOKEN")
API_BASE = os.getenv("FLUXER_API_BASE", "https://api.fluxer.com")


async def send_message(session, channel_id, content):
    url = f"{API_BASE}/v1/channels/{channel_id}/messages"
    headers = {"Authorization": f"Bot {TOKEN}", "Content-Type": "application/json"}
    async with session.post(url, headers=headers, json={"content": content}) as response:
        if response.status >= 400:
            print("Message send failed:", response.status, await response.text())


async def heartbeat(ws, interval):
    while True:
        await asyncio.sleep(interval)
        await ws.send_json({"op": 1, "d": None})


async def run():
    if not TOKEN:
        raise RuntimeError("Set FLUXER_BOT_TOKEN in your environment/secrets first.")

    headers = {"Authorization": f"Bot {TOKEN}"}
    timeout = aiohttp.ClientTimeout(total=30)

    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(f"{API_BASE}/v1/gateway/bot", headers=headers) as response:
            if response.status != 200:
                raise RuntimeError(f"Could not get Gateway URL: {response.status} {await response.text()}")
            gateway = await response.json()

        url = gateway["url"]
        separator = "&" if "?" in url else "?"
        url += separator + urllib.parse.urlencode({"v": "1", "encoding": "json"})

        print("Connecting to Fluxer Gateway...")
        async with session.ws_connect(url, heartbeat=None, max_msg_size=2**20) as ws:
            heartbeat_task = None
            async for message in ws:
                if message.type != aiohttp.WSMsgType.TEXT:
                    if message.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                        break
                    continue

                payload = json.loads(message.data)
                op = payload.get("op")

                if op == 10:  # Hello
                    interval = payload["d"]["heartbeat_interval"] / 1000
                    heartbeat_task = asyncio.create_task(heartbeat(ws, interval))
                    await ws.send_json({
                        "op": 2,
                        "d": {
                            "token": TOKEN,
                            "properties": {
                                "os": "linux",
                                "browser": "Fluxer Gaming Bot",
                                "device": "server"
                            }
                        }
                    })
                    print("Identify sent; waiting for Ready.")

                elif op == 0 and payload.get("t") == "READY":
                    user = payload.get("d", {}).get("user", {})
                    print(f"Bot online as {user.get('username', 'unknown')}.")

                elif op == 0 and payload.get("t") == "MESSAGE_CREATE":
                    data = payload.get("d", {})
                    author = data.get("author", {})
                    content = (data.get("content") or "").strip()
                    channel_id = data.get("channel_id")

                    if author.get("bot") or not channel_id:
                        continue

                    if content.lower() == "!ping":
                        await send_message(session, channel_id, "🏓 Pong! Fluxer Gaming Bot شغّال.")
                    elif content.lower() in ("!help", "!مساعدة"):
                        await send_message(
                            session,
                            channel_id,
                            "🤖 أوامر Fluxer Gaming Bot:\n!ping — اختبار البوت\n!help — عرض المساعدة"
                        )

            if heartbeat_task:
                heartbeat_task.cancel()


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        print("Bot stopped.")
