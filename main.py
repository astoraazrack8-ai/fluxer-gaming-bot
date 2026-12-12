import asyncio
import json
import os
from urllib.parse import urlencode, urlsplit, urlunsplit, parse_qsl

import aiohttp

TOKEN = os.getenv("FLUXER_BOT_TOKEN")
INSTANCE_ORIGIN = os.getenv("FLUXER_INSTANCE_ORIGIN", "https://fluxer.com")


async def discover_api_base(session):
    url = INSTANCE_ORIGIN.rstrip("/") + "/.well-known/fluxer"
    async with session.get(url) as response:
        response.raise_for_status()
        data = await response.json()
    api_base = data.get("endpoints", {}).get("api_public")
    if not api_base:
        raise RuntimeError("Fluxer discovery did not return endpoints.api_public")
    return api_base.rstrip("/")


def gateway_url_with_parameters(url):
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query.update({"v": "1", "encoding": "json"})
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


async def send_message(session, api_base, channel_id, content):
    url = f"{api_base}/v1/channels/{channel_id}/messages"
    headers = {"Authorization": f"Bot {TOKEN}"}
    async with session.post(url, headers=headers, json={"content": content}) as response:
        if response.status >= 400:
            request_id = response.headers.get("X-Request-ID") or response.headers.get("X-Correlation-ID") or "غير متوفر"
            print(f"Message send failed ({response.status}); API={api_base}; Request-ID={request_id}: {await response.text()}")
        else:
            print("Message sent successfully.")


async def heartbeat_loop(ws, interval, sequence_ref):
    while True:
        await asyncio.sleep(interval)
        await ws.send_json({"op": 1, "d": sequence_ref["sequence"]})


async def run():
    if not TOKEN:
        raise RuntimeError("Missing FLUXER_BOT_TOKEN. Add it as a Codespaces secret.")

    timeout = aiohttp.ClientTimeout(total=60, connect=20, sock_read=None)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        api_base = await discover_api_base(session)
        print(f"Discovered Fluxer API: {api_base}")
        headers = {"Authorization": f"Bot {TOKEN}"}

        async with session.get(f"{api_base}/v1/gateway/bot", headers=headers) as response:
            if response.status != 200:
                raise RuntimeError(
                    f"Gateway lookup failed ({response.status}): {await response.text()}"
                )
            gateway = await response.json()

        ws_url = gateway_url_with_parameters(gateway["url"])
        print("Connecting to Fluxer Gateway...")

        async with session.ws_connect(ws_url, heartbeat=None, max_msg_size=16384) as ws:
            sequence_ref = {"sequence": None}
            heartbeat_task = None

            try:
                async for message in ws:
                    if message.type == aiohttp.WSMsgType.TEXT:
                        try:
                            payload = json.loads(message.data)
                        except json.JSONDecodeError:
                            print("Ignored a non-JSON Gateway message.")
                            continue

                        op = payload.get("op")

                        if op == 10:  # Hello
                            interval = payload["d"]["heartbeat_interval"] / 1000
                            if heartbeat_task:
                                heartbeat_task.cancel()
                            heartbeat_task = asyncio.create_task(
                                heartbeat_loop(ws, interval, sequence_ref)
                            )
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

                        elif op == 1:  # Server-requested heartbeat
                            await ws.send_json({"op": 1, "d": sequence_ref["sequence"]})

                        elif op == 0:  # Dispatch
                            if isinstance(payload.get("s"), int):
                                sequence_ref["sequence"] = payload["s"]

                            event = payload.get("t")
                            data = payload.get("d") or {}

                            if event == "READY":
                                user = data.get("user", {})
                                print(f"Bot online as {user.get('username', 'unknown')}.")

                            elif event == "MESSAGE_CREATE":
                                author = data.get("author") or {}
                                content = (data.get("content") or "").strip()
                                channel_id = data.get("channel_id")

                                if author.get("bot") or not channel_id:
                                    continue

                                if content.lower() == "!ping":
                                    await send_message(
                                        session, api_base, channel_id,
                                        "🏓 Pong! Fluxer Gaming Bot شغّال."
                                    )
                                elif content.lower() in ("!help", "!مساعدة"):
                                    await send_message(
                                        session, api_base, channel_id,
                                        "🤖 أوامر Fluxer Gaming Bot:\n"
                                        "!ping — اختبار البوت\n"
                                        "!help — عرض المساعدة"
                                    )

                    elif message.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                        print("Gateway connection closed.")
                        break
            finally:
                if heartbeat_task:
                    heartbeat_task.cancel()
                    try:
                        await heartbeat_task
                    except asyncio.CancelledError:
                        pass


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        print("Bot stopped.")
