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


async def api_request(session, api_base, method, path, body=None):
    headers = {"Authorization": f"Bot {TOKEN}"}
    async with session.request(method, f"{api_base}{path}", headers=headers, json=body) as response:
        text = await response.text()
        if response.status >= 400:
            print(f"API {method} {path} failed ({response.status}): {text}")
            return None
        if response.status == 204 or not text:
            return {}
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {}


async def send_message(session, api_base, channel_id, content):
    result = await api_request(
        session, api_base, "POST",
        f"/v1/channels/{channel_id}/messages", {"content": content}
    )
    if result is not None:
        print("Message sent successfully.")


async def setup_guild(session, api_base, guild_id, requester_id):
    guild = await api_request(session, api_base, "GET", f"/v1/guilds/{guild_id}")
    if not guild:
        return "❌ ما قدرت أقرأ معلومات السيرفر."
    if str(guild.get("owner_id")) != str(requester_id):
        return "⛔ الأمر للمالك فقط."

    channels = await api_request(session, api_base, "GET", f"/v1/guilds/{guild_id}/channels")
    roles = await api_request(session, api_base, "GET", f"/v1/guilds/{guild_id}/roles")
    if channels is None or roles is None:
        return "❌ البوت ما عنده صلاحية عرض الرومات والرتب."

    channel_by_name = {c.get("name"): c for c in channels}
    role_names = {r.get("name") for r in roles}
    view_history = str(1024 + 65536)
    chat_allow = str(1024 + 2048 + 65536)
    voice_allow = str(1024 + 1048576 + 2097152)
    read_only_deny = str(2048)
    hidden_deny = str(1024 + 2048)

    plan = [
        ("📢・الأخبار", view_history, read_only_deny, [
            (0, "📢・الإعلانات"), (0, "📘・القوانين"), (0, "👋・الترحيب")
        ]),
        ("🤖・البوتات", chat_allow, "0", [
            (0, "🤖・أوامر-البوتات")
        ]),
        ("🎮・الألعاب", chat_allow, "0", [
            (0, "💬・شات-عام"), (0, "⛏️・ماينكرافت"), (0, "🎯・ببجي"), (0, "💡・اقتراحات")
        ]),
        ("🔊・الصوتيات", voice_allow, "0", [
            (2, "🔊・فويس-عام"), (2, "⛏️・ماينكرافت-فويس"), (2, "🎯・ببجي-فويس")
        ]),
        ("🛡️・الإدارة", "0", hidden_deny, [
            (0, "🛡️・شات-الإدارة"), (0, "📩・الشكاوى")
        ]),
    ]

    created_channels = 0
    existing_channels = 0
    for category_name, allow, deny, children in plan:
        category = channel_by_name.get(category_name)
        if category:
            existing_channels += 1
        else:
            category = await api_request(
                session, api_base, "POST", f"/v1/guilds/{guild_id}/channels",
                {"type": 4, "name": category_name}
            )
            if category:
                channel_by_name[category_name] = category
                created_channels += 1
                await asyncio.sleep(6.2)
        if not category:
            print(f"Could not create/find category: {category_name}")
            continue

        overwrite = await api_request(
            session, api_base, "PUT",
            f"/v1/channels/{category['id']}/permissions/{guild_id}",
            {"type": 0, "allow": allow, "deny": deny}
        )
        if overwrite is None:
            print(f"Could not set permissions for category: {category_name}")

        for channel_type, channel_name in children:
            if channel_by_name.get(channel_name):
                existing_channels += 1
                continue
            created = await api_request(
                session, api_base, "POST", f"/v1/guilds/{guild_id}/channels",
                {"type": channel_type, "name": channel_name, "parent_id": category["id"]}
            )
            if created:
                channel_by_name[channel_name] = created
                created_channels += 1
                await asyncio.sleep(6.2)

    created_roles = 0
    existing_roles = 0
    role_plan = [
        ("👑・المالك", 0xF1C40F),
        ("🛡️・الإدارة", 0xE74C3C),
        ("🔨・مشرف", 0x3498DB),
        ("💎・VIP", 0x9B59B6),
        ("🎮・لاعب", 0x2ECC71),
        ("👤・عضو", 0x95A5A6),
    ]
    for role_name, color in role_plan:
        if role_name in role_names:
            existing_roles += 1
            continue
        created = await api_request(
            session, api_base, "POST", f"/v1/guilds/{guild_id}/roles",
            {"name": role_name, "color": color, "permissions": "0", "hoist": True}
        )
        if created:
            created_roles += 1
            await asyncio.sleep(6.2)

    welcome_channel = channel_by_name.get("👋・الترحيب")
    if welcome_channel and created_channels:
        await send_message(
            session, api_base, welcome_channel["id"],
            "👋 روم الترحيب جاهز! الرسائل فيه للأعضاء الجدد والبوت فقط."
        )

    if created_channels == 0 and created_roles == 0:
        return "✅ الرومات والرتب موجودة مسبقًا، ما كررت ولا أنشأت أي شيء."
    return (f"✅ تم الإعداد! أنشأت {created_channels} روم/تصنيف و{created_roles} رتبة. "
            f"الموجود مسبقًا: {existing_channels} روم/تصنيف و{existing_roles} رتبة.")


async def reset_guild(session, api_base, guild_id, requester_id):
    guild = await api_request(session, api_base, "GET", f"/v1/guilds/{guild_id}")
    if not guild or str(guild.get("owner_id")) != str(requester_id):
        return "⛔ الأمر للمالك فقط."
    names = {
        "📢・الأخبار", "📢・الإعلانات", "📘・القوانين", "👋・الترحيب",
        "🤖・البوتات", "🤖・أوامر-البوتات", "🎮・الألعاب", "💬・شات-عام",
        "⛏️・ماينكرافت", "🎯・ببجي", "💡・اقتراحات", "🔊・الصوتيات",
        "🔊・فويس-عام", "⛏️・ماينكرافت-فويس", "🎯・ببجي-فويس",
        "🛡️・الإدارة", "🛡️・شات-الإدارة", "📩・الشكاوى",
        "📢・الأخبار", "الإعلانات", "القوانين", "الترحيب",
        "🤖・البوتات", "أوامر-البوتات", "🎮・الألعاب", "شات-عام",
        "ماينكرافت", "ببجي", "اقتراحات", "🔊・الصوتيات",
        "فويس-عام", "ماينكرافت-فويس", "ببجي-فويس", "شات-الإدارة", "الشكاوى"
    }
    channels = await api_request(session, api_base, "GET", f"/v1/guilds/{guild_id}/channels")
    if channels is None:
        return "❌ ما قدرت أجيب قائمة الرومات."
    deleted = 0
    for channel in channels:
        if channel.get("name") in names:
            result = await api_request(
                session, api_base, "DELETE", f"/v1/channels/{channel['id']}"
            )
            if result is not None:
                deleted += 1
                await asyncio.sleep(1)
    return f"🗑️ حذفت {deleted} من رومات وتصنيفات البوت. الرتب وباقي رومات السيرفر ما انحذفت."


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
                            continue

                        op = payload.get("op")
                        if op == 10:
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

                        elif op == 1:
                            await ws.send_json({"op": 1, "d": sequence_ref["sequence"]})

                        elif op == 0:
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
                                guild_id = data.get("guild_id")
                                if author.get("bot") or not channel_id:
                                    continue

                                # Only the server owner may issue bot commands.
                                if content.startswith("!") and guild_id:
                                    guild_info = await api_request(
                                        session, api_base, "GET", f"/v1/guilds/{guild_id}"
                                    )
                                    if not guild_info or str(guild_info.get("owner_id")) != str(author.get("id")):
                                        print(f"Ignored command from non-owner user {author.get('id')}.")
                                        continue
                                elif content.startswith("!"):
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
                                        "!help — عرض المساعدة\n"
                                        "!setup — إنشاء الرومات بدون تكرار (للمالك فقط)\n"
                                        "!reset — طلب حذف رومات البوت وإعادة إنشائها (للمالك فقط)\n"
                                        "!reset-confirm — تأكيد الحذف وإعادة الإنشاء"
                                    )
                                elif content.lower() in ("!setup", "!إعداد"):
                                    if guild_id:
                                        await send_message(session, api_base, channel_id, "⏳ عم أفحص الرومات والرتب...")
                                        result = await setup_guild(session, api_base, guild_id, author.get("id"))
                                        await send_message(session, api_base, channel_id, result)
                                elif content.lower() == "!reset":
                                    if guild_id:
                                        await send_message(
                                            session, api_base, channel_id,
                                            "⚠️ للتأكيد: اكتب !reset-confirm لحذف رومات وتصنيفات البوت المحددة ثم إعادة إنشائها. لن أحذف الرتب أو الرومات الأخرى."
                                        )
                                elif content.lower() == "!reset-confirm":
                                    if guild_id:
                                        await send_message(session, api_base, channel_id, "⏳ عم بحذف رومات البوت وبعيد إنشاءها...")
                                        result = await reset_guild(session, api_base, guild_id, author.get("id"))
                                        await send_message(session, api_base, channel_id, result)
                                        if result.startswith("🗑️"):
                                            setup_result = await setup_guild(session, api_base, guild_id, author.get("id"))
                                            await send_message(session, api_base, channel_id, setup_result)

                            elif event == "GUILD_MEMBER_ADD":
                                guild_id = data.get("guild_id")
                                user = data.get("user") or {}
                                if not guild_id or not user.get("id"):
                                    continue
                                guild = await api_request(
                                    session, api_base, "GET", f"/v1/guilds/{guild_id}"
                                )
                                channels = (guild or {}).get("channels") or []
                                welcome = next(
                                    (c for c in channels if c.get("name") in ("👋・الترحيب", "الترحيب", "welcome")),
                                    None
                                )
                                if welcome:
                                    member_count = (guild or {}).get("member_count", "؟")
                                    display = user.get("global_name") or user.get("username") or "عضو جديد"
                                    await send_message(
                                        session, api_base, welcome["id"],
                                        f"🎉 أهلاً وسهلاً بك يا {display}!\n"
                                        f"❤️ نورت السيرفر، نتمنى لك وقتًا ممتعًا.\n"
                                        f"👥 صار عدد أعضاء السيرفر: {member_count}"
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
