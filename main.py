import asyncio
import json
import os
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlsplit, urlunsplit, parse_qsl

import aiohttp

TOKEN = os.getenv("FLUXER_BOT_TOKEN")
BOT_USER_ID = None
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
    for attempt in range(5):
        async with session.request(method, f"{api_base}{path}", headers=headers, json=body) as response:
            text = await response.text()
            if response.status == 429 and attempt < 4:
                retry_after = response.headers.get("Retry-After")
                try:
                    wait_seconds = max(1.0, float(retry_after)) if retry_after else 2.0 * (attempt + 1)
                except ValueError:
                    wait_seconds = 2.0 * (attempt + 1)
                print(f"Rate limited on {method} {path}; retrying in {wait_seconds}s.")
                await asyncio.sleep(wait_seconds)
                continue
            if response.status >= 400:
                print(f"API {method} {path} failed ({response.status}): {text}")
                return None
            if response.status == 204 or not text:
                return {}
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return {}
    return None


async def send_message(session, api_base, channel_id, content):
    result = await api_request(
        session, api_base, "POST",
        f"/v1/channels/{channel_id}/messages", {"content": content}
    )
    if result is not None:
        print("Message sent successfully.")

async def send_direct_message(session, api_base, user_id, content):
    dm = await api_request(
        session, api_base, "POST", "/v1/users/@me/channels",
        {"recipient_id": str(user_id)}
    )
    if not dm or not dm.get("id"):
        print(f"Could not open a DM with user {user_id}.")
        return False
    result = await api_request(
        session, api_base, "POST",
        f"/v1/channels/{dm['id']}/messages", {"content": content}
    )
    if result is None:
        print(f"Could not send a DM to user {user_id}.")
        return False
    print(f"Private ticket notice sent to user {user_id}.")
    return True


async def ensure_server_rules(session, api_base, channel_id):
    marker = "📜 **قوانين مجتمع الألعاب**"
    messages = await api_request(
        session, api_base, "GET",
        f"/v1/channels/{channel_id}/messages?limit=100"
    )
    if isinstance(messages, list) and any(marker in (m.get("content") or "") for m in messages):
        return False

    rules = (
        marker + "\n"
        "أهلاً بك في مجتمعنا! وجودك معنا يعني موافقتك على القوانين التالية:\n\n"
        "**1) الاحترام والتعامل**\n"
        "• احترم جميع الأعضاء مهما اختلفت آراؤهم أو مستويات لعبهم.\n"
        "• يمنع السبّ والشتم والإهانة والتنمر والتحرش أو الاستفزاز المتعمد.\n"
        "• ناقش الأفكار والألعاب بهدوء، ولا تحوّل النقاش إلى مشاجرة.\n\n"
        "**2) الشات والرسائل**\n"
        "• امنع تكرار الرسائل والإزعاج والمنشن الجماعي دون حاجة.\n"
        "• يمنع نشر الروابط المشبوهة أو الاحتيالية أو الملفات الضارة.\n"
        "• استخدم كل روم للموضوع المخصص له، ولا تنشر محتوى غير مناسب.\n"
        "• يمنع الإعلان أو الترويج للسيرفرات والحسابات دون إذن الإدارة.\n\n"
        "**3) اللعب والصوتيات**\n"
        "• العب بروح رياضية، وتقبّل الفوز والخسارة.\n"
        "• يمنع الغش أو استغلال الثغرات أو تخريب تجربة اللاعبين الآخرين.\n"
        "• لا تصرخ أو تشغّل أصواتاً مزعجة في الرومات الصوتية.\n"
        "• احترم خصوصية الآخرين، ولا تسجّل أو تنشر محادثاتهم دون موافقتهم.\n\n"
        "**4) الخصوصية والأمان**\n"
        "• لا تشارك كلمات المرور أو رموز التحقق أو بياناتك الشخصية.\n"
        "• لا تنتحل شخصية عضو أو إداري أو جهة رسمية.\n"
        "• أبلغ الإدارة عن الاحتيال أو السلوك المخالف عبر روم الدعم أو التكت.\n\n"
        "**5) الإدارة والعقوبات**\n"
        "• اتبع تعليمات المشرفين، وقدّم اعتراضك بأدب عبر التكت.\n"
        "• يمنع التحايل على العقوبات أو استخدام حسابات بديلة لتجاوزها.\n"
        "• تختلف العقوبة حسب المخالفة، وقد تشمل حذف المحتوى أو التحذير أو الميوت أو الحظر.\n"
        "• يمنع استغلال الثغرات أو تعطيل البوتات أو أدوات الحماية.\n\n"
        "✅ استمتع، تعاون مع اللاعبين، وساعدنا نحافظ على مجتمع آمن وممتع للجميع."
    )
    await send_message(session, api_base, channel_id, rules)
    return True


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
        ("📌・البداية", view_history, read_only_deny, [
            (0, "👋・الترحيب"), (0, "📜・القوانين"),
            (5, "📣・إعلانات-المجتمع"), (0, "🧭・دليل-السيرفر"),
            (0, "🎭・اختيار-الرتب"), (0, "📊・استطلاع-الرأي")
        ]),
        ("🎫・الدعم-الفني", chat_allow, "0", [
            (0, "🎫・فتح-تكت"), (0, "📜・قوانين-الدعم"),
            (0, "🧾・سجل-التكت"), (15, "📨・منتدى-طلبات-المساعدة")
        ]),
        ("🎉・الفعاليات", chat_allow, "0", [
            (5, "🎉・إعلانات-الفعاليات"), (0, "🏅・نتائج-المسابقات"),
            (0, "🎁・الهدايا"), (0, "🗓️・جدول-الفعاليات")
        ]),
        ("🎥・المحتوى-والإبداع", chat_allow, "0", [
            (0, "📺・البث-والستريم"), (0, "✂️・مونتاج"),
            (0, "🖼️・تصميم"), (16, "📷・معرض-لقطات-اللعب"),
            (5, "🔴・إعلانات-البث")
        ]),
        ("💬・المجتمع", chat_allow, "0", [
            (0, "💬・شات-عام"), (0, "☕・سوالف"), (0, "😂・ميمز"),
            (16, "🖼️・معرض-الصور"), (16, "🎞️・معرض-المقاطع"),
            (0, "🎨・إبداعات"), (0, "🤖・مساعدة-الأعضاء"),
            (15, "💡・منتدى-الاقتراحات"), (15, "❓・منتدى-الأسئلة")
        ]),
        ("🤖・البوت-والذكاء", chat_allow, "0", [
            (0, "🤖・أوامر-البوت"), (0, "🧠・اسأل-الذكاء"),
            (0, "🛠️・دعم-البوت")
        ]),
        ("🎮・عالم-الألعاب", chat_allow, "0", [
            (15, "🎮・منتدى-نقاش-الألعاب"), (0, "🕹️・ألعاب-جماعية"),
            (0, "🏆・تحديات-ومنافسات"), (0, "📅・تنظيم-اللعب"),
            (15, "👥・البحث-عن-فريق"), (5, "📰・أخبار-الألعاب"),
            (0, "💻・ألعاب-PC"), (0, "🎯・ألعاب-تصويب"),
            (0, "🏎️・ألعاب-سباق"), (0, "⚽・ألعاب-رياضة"),
            (0, "🧩・ألعاب-خفيفة"), (0, "📱・ألعاب-جوال"),
            (0, "🎲・ألعاب-متنوعة"), (0, "🧠・نصائح-واستراتيجيات")
        ]),
        ("🔊・الرومات-الصوتية", voice_allow, "0", [
            (2, "🔊・جلسة-عامة"), (2, "🎮・قيم-ونلعب"),
            (2, "👥・تجميع-فريق"), (2, "☕・سوالف-هادية"),
            (2, "🎵・استراحة"), (2, "🎙️・بودكاست"),
            (2, "🔒・غرفة-خاصة"), (2, "➕・أنشئ-غرفتك")
        ]),
        ("🛡️・مركز-الإدارة", "0", hidden_deny, [
            (0, "🛡️・شات-الإدارة"), (0, "📩・الشكاوى"),
            (0, "🚨・بلاغات"), (0, "📝・سجل-الإدارة"),
            (0, "📋・طلبات-الدعم")
        ]),
    ]

    created_channels = 0
    existing_channels = 0
    failed_items = []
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
            failed_items.append(category_name)
            continue

        overwrite = await api_request(
            session, api_base, "PUT",
            f"/v1/channels/{category['id']}/permissions/{guild_id}",
            {"type": 0, "allow": allow, "deny": deny}
        )
        if overwrite is None:
            print(f"Could not set permissions for category: {category_name}")

        for channel_spec in children:
            channel_type, channel_name = channel_spec[:2]
            extra_fields = channel_spec[2] if len(channel_spec) > 2 else {}
            if channel_by_name.get(channel_name):
                existing_channels += 1
                continue
            body = {"type": channel_type, "name": channel_name, "parent_id": category["id"]}
            body.update(extra_fields)
            if channel_type == 2:
                body.update({"bitrate": 64000, "user_limit": 10})
            elif channel_type == 15:
                body.setdefault("topic", "افتح منشوراً جديداً للنقاش، واكتب عنواناً واضحاً والتزم بالاحترام.")
                body.setdefault("default_auto_archive_duration", 1440)
            elif channel_type == 16:
                body.setdefault("topic", "شارك الصور ومقاطع اللعب والإبداعات المتعلقة بالمجتمع.")
                body.setdefault("default_auto_archive_duration", 1440)
            created = await api_request(
                session, api_base, "POST", f"/v1/guilds/{guild_id}/channels", body
            )
            if created:
                channel_by_name[channel_name] = created
                created_channels += 1
                # Fluxer documents a limit of 10 channel creations per minute.
                await asyncio.sleep(6.2)
            else:
                failed_items.append(channel_name)

    created_roles = 0
    existing_roles = 0
    role_plan = [
        ("👑・Owner", 0xF1C40F), ("💎・Co Owner", 0x3498DB),
        ("🏛️・Founder", 0x5DADE2), ("⚜️・CEO", 0xF7DC6F),
        ("🛡️・Executive", 0x9B59B6), ("🤖・Bot Manager", 0x1ABC9C),
        ("🔱・Head Admin", 0xC0392B), ("⚔️・High Admin", 0x922B21),
        ("🛡️・Admin", 0xE67E22), ("🔨・Moderator", 0xF4D03F),
        ("🎯・Trial Moderator", 0xF9E79F), ("💠・Head Staff", 0x3498DB),
        ("🔰・Staff", 0x27AE60), ("👑・Royal", 0x8E44AD),
        ("💎・Legendary", 0x2980B9), ("🔥・Elite", 0xC0392B),
        ("🌟・MVP", 0x2471A3), ("🏆・VIP", 0xD4AC0D),
        ("💫・Special Member", 0x76D7C4), ("🎥・Streamer", 0xAF7AC5),
        ("▶️・YouTuber", 0xE74C3C), ("🎵・TikToker", 0xE84393),
        ("🎨・Creator", 0xBB8FCE), ("🤝・Friend", 0xF7DC6F),
        ("💰・Store Customer", 0x58D68D), ("👤・Member", 0x95A5A6),
        ("🌱・New Member", 0xD5D8DC), ("🥇・Event Winner", 0xD4AC0D),
        ("🎁・Giveaway Winner", 0xF5B041), ("🔥・Active Member", 0xE67E22),
        ("💬・Chat Champion", 0x5DADE2), ("🎖️・Trusted", 0x7DCEA0),
        ("🚫・Retired Staff", 0x7B7D7D),
        ("🎫・Ticket Support", 0xE67E22),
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
            await asyncio.sleep(0.8)


    rules_channel = channel_by_name.get("📜・القوانين")
    if rules_channel:
        await ensure_server_rules(session, api_base, rules_channel["id"])

    ticket_panel = channel_by_name.get("🎫・فتح-تكت")
    if ticket_panel:
        await ensure_ticket_panel(session, api_base, guild_id, ticket_panel["id"])
    laws_channel = channel_by_name.get("📜・قوانين-الدعم")
    if laws_channel and created_channels:
        await send_message(
            session, api_base, laws_channel["id"],
            "📜 **قوانين الدعم الفني**\n"
            "1. يمنع فتح تكت بدون سبب واضح.\n"
            "2. يمنع إزعاج فريق الدعم أو تكرار الطلب.\n"
            "3. اشرح المشكلة بوضوح واحترام.\n"
            "4. لا تشارك كلمات المرور أو بياناتك الخاصة.\n"
            "5. استخدم نوع التكت المناسب لطلبك."
        )

    welcome_channel = channel_by_name.get("👋・الترحيب")
    if welcome_channel and created_channels:
        await send_message(
            session, api_base, welcome_channel["id"],
            "👋 روم الترحيب جاهز! الرسائل فيه للأعضاء الجدد والبوت فقط."
        )

    summary = (f"✅ انتهى فحص الإعداد. أُنشئ {created_channels} روم/تصنيف و{created_roles} رتبة. "
               f"الموجود مسبقًا: {existing_channels} روم/تصنيف و{existing_roles} رتبة.")
    if failed_items:
        summary += "\n⚠️ تعذر إنشاء العناصر التالية: " + "، ".join(failed_items[:20])
        summary += "\nراجع سجل تشغيل البوت لمعرفة سبب رفض API."
    elif created_channels == 0 and created_roles == 0:
        summary = "✅ كل الرومات والرتب موجودة مسبقًا. لم يتم إنشاء نسخ مكررة."
    return summary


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
        "📌・البداية", "📜・القوانين", "🧭・دليل-السيرفر", "🎭・اختيار-الرتب", "📊・استطلاع-الرأي",
        "💬・المجتمع", "☕・سوالف", "😂・ميمز", "📸・مشاركة-الصور", "🎬・مقاطع-وفيديو", "🎨・إبداعات", "🤖・مساعدة-الأعضاء", "❓・أسئلة",
        "🎮・عالم-الألعاب", "🎮・نقاش-الألعاب", "🕹️・ألعاب-جماعية", "🏆・تحديات-ومنافسات", "📅・تنظيم-اللعب", "👥・ابحث-عن-فريق", "📰・أخبار-الألعاب", "💻・ألعاب-PC", "🎯・ألعاب-تصويب", "🏎️・ألعاب-سباق", "⚽・ألعاب-رياضة", "🧩・ألعاب-خفيفة", "📱・ألعاب-جوال", "🎲・ألعاب-متنوعة", "🧠・نصائح-واستراتيجيات",
        "🎥・المحتوى-والإبداع", "📺・البث-والستريم", "✂️・مونتاج", "🖼️・تصميم", "📷・لقطات-اللعب", "🔴・إعلانات-البث",
        "🎉・الفعاليات", "🎉・إعلانات-الفعاليات", "🏅・نتائج-المسابقات", "🎁・الهدايا", "🗓️・جدول-الفعاليات",
        "🤖・البوت-والذكاء", "🧠・اسأل-الذكاء", "🛠️・دعم-البوت",
        "🔊・الرومات-الصوتية", "🎮・قيم-ونلعب", "👥・تجميع-فريق", "☕・سوالف-هادية", "🎵・استراحة", "🎙️・بودكاست", "🔒・غرفة-خاصة", "➕・أنشئ-غرفتك",
        "🎫・الدعم-الفني", "🎫・فتح-تكت", "📜・قوانين-الدعم", "🧾・سجل-التكت",
        "📣・إعلانات-المجتمع", "🖼️・معرض-الصور", "🎞️・معرض-المقاطع",
        "💡・منتدى-الاقتراحات", "❓・منتدى-الأسئلة", "🎮・منتدى-نقاش-الألعاب",
        "👥・البحث-عن-فريق", "📷・معرض-لقطات-اللعب", "📨・منتدى-طلبات-المساعدة",
        "🛡️・مركز-الإدارة", "🚨・بلاغات", "📝・سجل-الإدارة", "📋・طلبات-الدعم",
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
    role_names = {
        "👑・المالك", "🛡️・الإدارة", "🔨・مشرف", "💎・VIP", "🎮・لاعب", "👤・عضو",
        "👑・Owner", "💎・Co Owner", "🏛️・Founder", "⚜️・CEO", "🛡️・Executive",
        "🤖・Bot Manager", "🔱・Head Admin", "⚔️・High Admin", "🛡️・Admin",
        "🔨・Moderator", "🎯・Trial Moderator", "💠・Head Staff", "🔰・Staff",
        "👑・Royal", "💎・Legendary", "🔥・Elite", "🌟・MVP", "🏆・VIP",
        "💫・Special Member", "🎥・Streamer", "▶️・YouTuber", "🎵・TikToker",
        "🎨・Creator", "🤝・Friend", "💰・Store Customer", "🌱・New Member",
        "🥇・Event Winner", "🎁・Giveaway Winner", "🔥・Active Member",
        "💬・Chat Champion", "🎖️・Trusted", "🚫・Retired Staff", "🎫・Ticket Support"
    }
    roles = await api_request(session, api_base, "GET", f"/v1/guilds/{guild_id}/roles")
    deleted_roles = 0
    if roles is not None:
        for role in roles:
            if role.get("name") in role_names and not role.get("managed"):
                result = await api_request(session, api_base, "DELETE", f"/v1/guilds/{guild_id}/roles/{role['id']}")
                if result is not None:
                    deleted_roles += 1
                    await asyncio.sleep(0.5)
    return f"🗑️ حذفت {deleted} روم/تصنيف و{deleted_roles} رتبة من إعداد البوت فقط. قاعدة البيانات وإعدادات البوت لم تُمس."


PERMISSIONS_FILE = "command_permissions.json"

def load_command_permissions():
    try:
        with open(PERMISSIONS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}

def save_command_permissions(data):
    temp = PERMISSIONS_FILE + ".tmp"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(temp, PERMISSIONS_FILE)

def is_command_admin(guild_id, user_id, owner_id):
    if str(user_id) == str(owner_id):
        return True
    saved = load_command_permissions()
    return str(user_id) in saved.get(str(guild_id), [])

# Chat greetings and escalating anti-insult moderation.
MODERATION_FILE = "moderation_warnings.json"

ARABIC_INSULTS = {
    "كلب", "حيوان", "حمار", "غبي", "احمق", "قحبه", "شرموط", "شرموطه",
    "منيوك", "خول", "عرص", "زب", "كس", "طيز", "يلعن", "ابن الكلب",
    "ابن الشرموطه", "كسمك", "كس امك", "نيك", "متناك", "قواد"
}
ENGLISH_INSULTS = {
    "fuck", "fucker", "fucking", "motherfucker", "shit", "bullshit",
    "bitch", "bastard", "asshole", "dickhead", "cunt", "whore", "slut"
}
GREETINGS = {
    "السلام عليكم", "السلام عليكم ورحمة الله وبركاته", "مرحبا", "مرحبا",
    "اهلا", "اهلا وسهلا", "هلا", "هلا والله", "يا هلا", "صباح الخير",
    "مساء الخير", "hi", "hello", "hey", "heya", "good morning", "good evening"
}

def normalize_chat_text(value):
    value = unicodedata.normalize("NFKC", str(value or "")).lower()
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = value.replace("ـ", "")
    value = value.translate(str.maketrans({"أ":"ا", "إ":"ا", "آ":"ا", "ى":"ي", "ة":"ه"}))
    value = re.sub(r"[^a-z0-9\u0600-\u06ff]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()

SPAM_WARNING_FILE = "spam_warnings.json"
SPAM_WINDOW_SECONDS = 8
SPAM_MAX_MESSAGES = 5
SPAM_DUPLICATE_LIMIT = 3
SPAM_TRACKER = {}

def is_spam_message(guild_id, channel_id, user_id, content):
    now = asyncio.get_running_loop().time()
    key = f"{guild_id}:{channel_id}:{user_id}"
    state = SPAM_TRACKER.setdefault(key, {"times": [], "recent": []})
    state["times"] = [t for t in state["times"] if now - t <= SPAM_WINDOW_SECONDS]
    state["recent"] = [s for s in state["recent"] if now - s[0] <= SPAM_WINDOW_SECONDS]
    normalized = normalize_chat_text(content)
    state["times"].append(now)
    state["recent"].append((now, normalized))
    duplicate_count = sum(1 for _, value in state["recent"] if value and value == normalized)
    return len(state["times"]) > SPAM_MAX_MESSAGES or duplicate_count >= SPAM_DUPLICATE_LIMIT

async def moderate_spam_message(session, api_base, guild_id, channel_id, message_id, user_id, content):
    if not is_spam_message(guild_id, channel_id, user_id, content):
        return False
    guild = await api_request(session, api_base, "GET", f"/v1/guilds/{guild_id}")
    if not guild or str(guild.get("owner_id")) == str(user_id) or is_command_admin(guild_id, user_id, guild.get("owner_id")):
        return False
    deleted = await api_request(session, api_base, "DELETE",
        f"/v1/channels/{channel_id}/messages/{message_id}")
    warnings = load_spam_warnings()
    key = f"{guild_id}:{user_id}"
    count = int(warnings.get(key, 0)) + 1
    warnings[key] = count
    save_spam_warnings(warnings)
    notice = (f"⚠️ <@{user_id}> تم حذف رسالتك بسبب السبام أو تكرار الرسائل. "
              f"هذا التحذير رقم {count}. خفف سرعة الإرسال ولا تكرر نفس الرسالة.")
    if deleted is None:
        notice += "\\n⚠️ لم أستطع حذف الرسالة؛ تحقق من صلاحية إدارة الرسائل."
    await send_message(session, api_base, channel_id, notice)
    return True

def load_spam_warnings():
    try:
        with open(SPAM_WARNING_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}

def save_spam_warnings(data):
    temp = SPAM_WARNING_FILE + ".tmp"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(temp, SPAM_WARNING_FILE)

LINK_WARNING_FILE = "link_ad_warnings.json"
URL_PATTERN = re.compile(r"(?:https?://|www\.|discord\.gg/|discord(?:app)?\.com/invite/|(?:[a-z0-9-]+\.)+(?:com|net|org|gg|io|me|app|dev|site|xyz|store|tv|co)(?:/|\b))", re.IGNORECASE)
AD_PHRASES = (
    "تعالوا سيرفري", "ادخلوا سيرفري", "انضموا لسيرفري", "سيرفري الجديد",
    "اعلان سيرفر", "سيرفرنا", "رابط سيرفري", "تابعوني", "زوروا موقعي",
    "join my server", "join our server", "my server", "our discord server"
)

def contains_link_or_ad(content):
    text = str(content or "")
    normalized = normalize_chat_text(text)
    return bool(URL_PATTERN.search(text)) or any(normalize_chat_text(p) in normalized for p in AD_PHRASES)

def load_link_warnings():
    try:
        with open(LINK_WARNING_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}

def save_link_warnings(data):
    temp = LINK_WARNING_FILE + ".tmp"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(temp, LINK_WARNING_FILE)

async def moderate_links_and_ads(session, api_base, guild_id, channel_id, message_id, user_id, content):
    if not contains_link_or_ad(content):
        return False
    guild = await api_request(session, api_base, "GET", f"/v1/guilds/{guild_id}")
    if not guild or str(guild.get("owner_id")) == str(user_id) or is_command_admin(guild_id, user_id, guild.get("owner_id")):
        return False

    deleted = await api_request(session, api_base, "DELETE",
        f"/v1/channels/{channel_id}/messages/{message_id}")
    warnings = load_link_warnings()
    key = f"{guild_id}:{user_id}"
    count = int(warnings.get(key, 0)) + 1
    warnings[key] = count
    save_link_warnings(warnings)

    notice = (f"⚠️ <@{user_id}> تم حذف رسالتك لأنها تحتوي على رابط أو ترويج لسيرفر/موقع. "
              f"هذا التحذير رقم {count}. يمنع نشر الروابط والإعلانات دون إذن الإدارة.")
    if deleted is None:
        notice += "\\n⚠️ لم أستطع حذف الرسالة؛ تحقق من صلاحية إدارة الرسائل."
    await send_message(session, api_base, channel_id, notice)
    return True

def contains_serious_insult(content):
    normalized = normalize_chat_text(content)
    padded = " " + normalized + " "
    for phrase in ARABIC_INSULTS | ENGLISH_INSULTS:
        term = normalize_chat_text(phrase)
        if term and (" " + term + " ") in padded:
            return True
    return False

def greeting_reply(content):
    normalized = normalize_chat_text(content)
    if not normalized:
        return None
    for greeting in sorted(GREETINGS, key=len, reverse=True):
        term = normalize_chat_text(greeting)
        if normalized == term or normalized.startswith(term + " "):
            return "وعليكم السلام ورحمة الله وبركاته 🌟" if term.startswith("السلام عليكم") else "أهلاً وسهلاً! نورت السيرفر 💙"
    return None

def load_moderation_warnings():
    try:
        with open(MODERATION_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}

def save_moderation_warnings(data):
    temp = MODERATION_FILE + ".tmp"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(temp, MODERATION_FILE)

async def moderate_chat_message(session, api_base, guild_id, channel_id, message_id, user_id, content):
    if not contains_serious_insult(content):
        return False
    guild = await api_request(session, api_base, "GET", f"/v1/guilds/{guild_id}")
    if not guild or str(guild.get("owner_id")) == str(user_id) or is_command_admin(guild_id, user_id, guild.get("owner_id")):
        return False

    deleted = await api_request(session, api_base, "DELETE",
        f"/v1/channels/{channel_id}/messages/{message_id}")
    warnings = load_moderation_warnings()
    key = f"{guild_id}:{user_id}"
    count = int(warnings.get(key, 0)) + 1
    warnings[key] = count
    save_moderation_warnings(warnings)

    if count == 1:
        until = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(timespec="seconds").replace("+00:00", "Z")
        action = await api_request(session, api_base, "PATCH",
            f"/v1/guilds/{guild_id}/members/{user_id}",
            {"communication_disabled_until": until, "timeout_reason": "إساءة لفظية - المخالفة الأولى"})
        notice = f"⚠️ <@{user_id}> تم حذف رسالتك بسبب الإساءة اللفظية. هذا التحذير الأول، وتم إسكاتك 5 دقائق. المخالفة القادمة ستؤدي إلى عقوبة أشد."
    elif count == 2:
        until = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(timespec="seconds").replace("+00:00", "Z")
        action = await api_request(session, api_base, "PATCH",
            f"/v1/guilds/{guild_id}/members/{user_id}",
            {"communication_disabled_until": until, "timeout_reason": "إساءة لفظية - المخالفة الثانية"})
        notice = f"🚨 <@{user_id}> هذا تحذيرك الثاني والأخير. تم إسكاتك ساعة، وإذا تكررت الإساءة سيتم حظرك من السيرفر."
    else:
        action = await api_request(session, api_base, "PUT",
            f"/v1/guilds/{guild_id}/bans/{user_id}",
            {"reason": "تكرار الإساءة اللفظية بعد التحذيرات", "delete_message_seconds": 86400})
        notice = f"⛔ <@{user_id}> تم حظرك بسبب تكرار الإساءة اللفظية بعد التحذيرات."

    if deleted is None:
        await send_message(session, api_base, channel_id, "⚠️ رصد البوت إساءة لفظية لكنه لم يستطع حذف الرسالة. تحقق من صلاحية إدارة الرسائل.")
    if action is None:
        await send_message(session, api_base, channel_id, notice + "\n⚠️ لم تنجح العقوبة تلقائياً؛ يحتاج الأمر إلى تدخل المشرفين والتحقق من صلاحيات البوت.")
    else:
        await send_message(session, api_base, channel_id, notice)
    return True

async def clear_channel_messages(session, api_base, channel_id):
    deleted = 0
    before = None
    while True:
        query = f"?limit=100" + (f"&before={before}" if before else "")
        messages = await api_request(session, api_base, "GET", f"/v1/channels/{channel_id}/messages{query}")
        if messages is None or not isinstance(messages, list):
            return None if deleted == 0 else deleted
        if not messages:
            break
        oldest_id = messages[-1].get("id")
        for msg in messages:
            mid = msg.get("id")
            if not mid:
                continue
            result = await api_request(session, api_base, "DELETE", f"/v1/channels/{channel_id}/messages/{mid}")
            if result is not None:
                deleted += 1
            await asyncio.sleep(0.2)
        if not oldest_id or len(messages) < 100:
            break
        before = oldest_id
    return deleted

async def set_channel_writable(session, api_base, guild_id, channel_id, writable):
    allow = str(2048 if writable else 0)
    deny = str(0 if writable else 2048)
    result = await api_request(
        session, api_base, "PUT",
        f"/v1/channels/{channel_id}/permissions/{guild_id}",
        {"type": 0, "allow": allow, "deny": deny}
    )
    return result is not None


TICKETS_FILE = "tickets.json"
TICKET_TYPES = {
    "🛠️": "مشكلة-تقنية",
    "🚨": "شكوى",
    "❓": "استفسار",
    "📩": "طلب-مساعدة",
    "💡": "اقتراح",
    "👑": "التواصل-مع-الإدارة",
}
TICKET_PANEL_FILE = "ticket_panel.json"

def load_ticket_panels():
    try:
        with open(TICKET_PANEL_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}

def save_ticket_panels(data):
    temp = TICKET_PANEL_FILE + ".tmp"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(temp, TICKET_PANEL_FILE)

async def ensure_ticket_panel(session, api_base, guild_id, channel_id):
    panels = load_ticket_panels()
    embed = {
        "title": "🎫 الدعم الفني | مركز التذاكر",
        "description": (
            "مرحباً بك في مركز الدعم الفني!\n"
            "اختر نوع طلبك من التفاعلات أسفل هذه الرسالة، وسيفتح لك البوت تذكرة خاصة لا يراها إلا أنت وفريق الدعم.\n\n"
            "**أنواع التذاكر**\n"
            "🛠️ **مشكلة تقنية** — مشكلة في البوت أو السيرفر.\n"
            "🚨 **شكوى** — للإبلاغ عن مخالفة أو مشكلة مع عضو.\n"
            "❓ **استفسار** — سؤال يحتاج إلى توضيح.\n"
            "📩 **طلب مساعدة** — تحتاج إلى مساعدة من الفريق.\n"
            "💡 **اقتراح** — فكرة لتطوير المجتمع.\n"
            "👑 **التواصل مع الإدارة** — طلب يخص الإدارة."
        ),
        "color": 5793266,
        "fields": [
            {
                "name": "📌 قبل فتح التذكرة",
                "value": (
                    "• اشرح طلبك بوضوح واحترام.\n"
                    "• أرفق صورة أو تفاصيل تساعد الفريق على فهم المشكلة.\n"
                    "• لا تكرر التذكرة لنفس الموضوع؛ تابع داخل تذكرتك الحالية.\n"
                    "• لا تشارك كلمات المرور أو رموز التحقق أو بياناتك الخاصة.\n"
                    "• يمنع السبام أو إزعاج فريق الدعم."
                ),
                "inline": False
            },
            {
                "name": "🔒 الخصوصية",
                "value": "التذكرة خاصة بصاحبها وفريق الدعم، ولا تظهر رسائلها في روم فتح التذاكر.",
                "inline": False
            }
        ],
        "footer": {"text": "مجتمع الألعاب • فريق الدعم الفني"}
    }

    existing_id = panels.get(str(guild_id))
    if existing_id:
        existing = await api_request(
            session, api_base, "GET",
            f"/v1/channels/{channel_id}/messages/{existing_id}"
        )
        if existing:
            updated = await api_request(
                session, api_base, "PATCH",
                f"/v1/channels/{channel_id}/messages/{existing_id}",
                {"content": "", "embeds": [embed]}
            )
            if updated is not None:
                print("Ticket panel embed updated.")
                return

    panel = await api_request(
        session, api_base, "POST", f"/v1/channels/{channel_id}/messages",
        {"embeds": [embed]}
    )
    if not panel or not panel.get("id"):
        print("Could not create ticket selection embed.")
        return
    panels[str(guild_id)] = str(panel["id"])
    save_ticket_panels(panels)
    from urllib.parse import quote
    for emoji in TICKET_TYPES:
        await api_request(
            session, api_base, "PUT",
            f"/v1/channels/{channel_id}/messages/{panel['id']}/reactions/{quote(emoji, safe='')}/@me"
        )
        await asyncio.sleep(0.2)


def load_tickets():
    try:
        with open(TICKETS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}

def save_tickets(data):
    temp = TICKETS_FILE + ".tmp"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(temp, TICKETS_FILE)

async def open_ticket(session, api_base, guild_id, user_id, user_name, ticket_type, support_role_id, parent_id, log_channel_id):
    existing = load_tickets()
    for channel_id, info in existing.items():
        if str(info.get("guild_id")) == str(guild_id) and str(info.get("owner_id")) == str(user_id) and not info.get("closed"):
            return None, "DUPLICATE_TICKET:" + str(channel_id)
    safe_name = "".join(ch for ch in str(user_name) if ch.isalnum() or ch in "-_")[:18] or "member"
    room_name = "🎫-" + ticket_type + "-" + safe_name
    overwrites = [
        {"id": str(guild_id), "type": 0, "allow": "0", "deny": "68608"},
        {"id": str(user_id), "type": 1, "allow": "68608", "deny": "0"},
    ]
    if BOT_USER_ID:
        overwrites.append({"id": str(BOT_USER_ID), "type": 1, "allow": "68608", "deny": "0"})
    if support_role_id:
        overwrites.append({"id": str(support_role_id), "type": 0, "allow": "68608", "deny": "0"})
    channel = await api_request(
        session, api_base, "POST", f"/v1/guilds/{guild_id}/channels",
        {"type": 0, "name": room_name, "parent_id": parent_id, "permission_overwrites": overwrites}
    )
    if not channel or not channel.get("id"):
        return None, "تعذر إنشاء التكت. تأكد من صلاحيات إدارة الرومات والرتب."
    channel_id = str(channel["id"])
    existing[channel_id] = {
        "guild_id": str(guild_id), "owner_id": str(user_id),
        "type": ticket_type, "closed": False
    }
    save_tickets(existing)
    await send_message(
        session, api_base, channel_id,
        f"🎫 أهلاً <@{user_id}>! تم فتح تكت **{ticket_type}** بنجاح.\n"
        "🛡️ فريق الدعم سيتابع طلبك هنا.\n"
        "📌 اشرح المشكلة أو طلبك بالتفصيل، ولا تفتح تكت آخر لنفس الموضوع.\n"
        "🔒 لإغلاق التكت اكتب: !اغلاق"
    )
    if log_channel_id:
        await send_message(session, api_base, log_channel_id, f"🎫 تم فتح تكت جديد: <#{channel_id}> بواسطة <@{user_id}> — {ticket_type}")
    return channel, "تم فتح التكت."

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
AI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
AI_CONVERSATIONS_FILE = "ai_conversations.json"

def load_ai_conversations():
    try:
        with open(AI_CONVERSATIONS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}

def save_ai_conversations(data):
    temp = AI_CONVERSATIONS_FILE + ".tmp"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(temp, AI_CONVERSATIONS_FILE)

async def ask_ai(session, prompt, conversation_key):
    if not OPENAI_API_KEY:
        return "ميزة الذكاء الاصطناعي غير مفعّلة. أضف OPENAI_API_KEY كمتغير بيئة في إعدادات Startup لدى الاستضافة."

    conversations = load_ai_conversations()
    history = conversations.get(str(conversation_key), [])
    if not isinstance(history, list):
        history = []

    system_prompt = (
        "أنت مساعد مجتمع ألعاب عربي. أجب بالعربية الواضحة وباختصار، وافهم سياق المحادثة السابقة. "
        "احتفظ بسياق المهام التي يذكرها المستخدم: إذا بدأ مهمة ثم انتقل لمهمة أخرى، "
        "لا تعتبر المهمة الأولى منتهية؛ تذكر أنها معلّقة وارجع إليها عندما يطلب المستخدم أو عندما يصبح ذلك مناسباً. "
        "ميّز بوضوح بين المهام المكتملة والمعلّقة، واسأل سؤالاً واحداً عند غموض المطلوب. "
        "لا تدّعِ تنفيذ أي إجراء خارج قدراتك، ولا تخترع نتائج. التزم بمحتوى مناسب للمراهقين."
    )
    messages = [{"role": "system", "content": system_prompt}]
    messages.extend(history[-12:])
    messages.append({"role": "user", "content": prompt[:4000]})

    headers = {"Authorization": f"Bearer {OPENAI_API_KEY}", "Content-Type": "application/json"}
    body = {"model": AI_MODEL, "messages": messages, "temperature": 0.6, "max_tokens": 500}
    try:
        async with session.post("https://api.openai.com/v1/chat/completions", headers=headers, json=body) as response:
            data = await response.json()
            if response.status >= 400:
                print(f"AI request failed ({response.status}): {data}")
                return "تعذر الاتصال بخدمة الذكاء الاصطناعي حالياً."
            answer = data["choices"][0]["message"]["content"].strip()
            history.extend([
                {"role": "user", "content": prompt[:4000]},
                {"role": "assistant", "content": answer[:4000]}
            ])
            conversations[str(conversation_key)] = history[-12:]
            save_ai_conversations(conversations)
            return answer
    except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, IndexError, TypeError, OSError):
        return "ما قدرت أوصل لخدمة الذكاء الاصطناعي حالياً."

async def presence_loop(ws):
    while True:
        await asyncio.sleep(60)
        try:
            await ws.send_json({
                "op": 3,
                "d": {"status": "online", "afk": False, "mobile": False}
            })
            print("Presence online reasserted.")
        except Exception as exc:
            print(f"Presence update failed: {exc!r}")
            return


async def heartbeat_loop(ws, interval, sequence_ref):
    while True:
        await asyncio.sleep(interval)
        await ws.send_json({"op": 1, "d": sequence_ref["sequence"]})


async def run():
    if not TOKEN:
        raise RuntimeError("Missing FLUXER_BOT_TOKEN. Add it in Silly Development > Startup > Environment Variables, then save and restart the server.")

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

        async with session.ws_connect(ws_url, heartbeat=None, max_msg_size=8 * 1024 * 1024) as ws:
            sequence_ref = {"sequence": None}
            heartbeat_task = None
            presence_task = None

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
                                    },
                                    "presence": {
                                        "status": "online",
                                        "afk": False,
                                        "mobile": False
                                    }
                                }
                            })
                            print("Identify sent; waiting for Ready.")

                        elif op == 1:
                            await ws.send_json({"op": 1, "d": sequence_ref["sequence"]})

                        elif op == 7:
                            print("Gateway requested reconnect (opcode 7).")
                            break

                        elif op == 9:
                            print(f"Gateway invalid session (opcode 9): {payload.get('d')!r}")

                        elif op == 0:
                            if isinstance(payload.get("s"), int):
                                sequence_ref["sequence"] = payload["s"]

                            event = payload.get("t")
                            data = payload.get("d") or {}

                            if event == "READY":
                                global BOT_USER_ID
                                user = data.get("user", {})
                                BOT_USER_ID = user.get("id")
                                print(f"Bot online as {user.get('username', 'unknown')}.")
                                await ws.send_json({
                                    "op": 3,
                                    "d": {"status": "online", "afk": False, "mobile": False}
                                })
                                print("Presence update sent: online.")
                                if presence_task:
                                    presence_task.cancel()
                                presence_task = asyncio.create_task(presence_loop(ws))

                            elif event == "MESSAGE_REACTION_ADD":
                                guild_id = data.get("guild_id")
                                user_id = str(data.get("user_id") or "")
                                channel_id = str(data.get("channel_id") or "")
                                message_id = str(data.get("message_id") or "")
                                emoji = (data.get("emoji") or {}).get("name")
                                panels = load_ticket_panels()
                                if (guild_id and user_id and message_id
                                        and panels.get(str(guild_id)) == message_id
                                        and emoji in TICKET_TYPES):
                                    ticket_type = TICKET_TYPES[emoji].replace("-", " ")
                                    channels = await api_request(session, api_base, "GET", f"/v1/guilds/{guild_id}/channels")
                                    roles = await api_request(session, api_base, "GET", f"/v1/guilds/{guild_id}/roles")
                                    support_role = next((r for r in (roles or []) if r.get("name") == "🎫・Ticket Support"), None)
                                    category = next((c for c in (channels or []) if c.get("name") == "🎫・الدعم-الفني"), None)
                                    logs = next((c for c in (channels or []) if c.get("name") == "🧾・سجل-التكت"), None)
                                    member = data.get("member") or {}
                                    user = member.get("user") or {}
                                    user_name = member.get("nick") or user.get("username") or "عضو"
                                    if category:
                                        room, result_message = await open_ticket(
                                            session, api_base, guild_id, user_id, user_name,
                                            ticket_type, support_role.get("id") if support_role else None,
                                            category.get("id"), logs.get("id") if logs else None
                                        )
                                        if not room:
                                            if result_message.startswith("DUPLICATE_TICKET:"):
                                                existing_channel_id = result_message.split(":", 1)[1]
                                                await send_direct_message(
                                                    session, api_base, user_id,
                                                    "ℹ️ عندك تكت مفتوح بالفعل: <#" + existing_channel_id + ">\\n"
                                                    "ادخل على التكت الحالي وكمل طلبك هناك. ما في داعي تفتح تكت ثاني."
                                                )
                                            else:
                                                await send_message(session, api_base, channel_id, "ℹ️ " + result_message)
                                    else:
                                        await send_message(session, api_base, channel_id, "❌ قسم الدعم غير موجود. شغّل !setup.")
                            elif event == "MESSAGE_CREATE":
                                author = data.get("author") or {}
                                content = (data.get("content") or "").strip()
                                channel_id = data.get("channel_id")
                                guild_id = data.get("guild_id")
                                if author.get("bot") or not channel_id:
                                    continue

                                if guild_id:
                                    message_id = data.get("id")
                                    user_id = str(author.get("id") or "")
                                    if message_id and user_id:
                                        handled = await moderate_spam_message(
                                            session, api_base, guild_id, channel_id,
                                            message_id, user_id, content
                                        )
                                        if not handled:
                                            handled = await moderate_links_and_ads(
                                                session, api_base, guild_id, channel_id,
                                                message_id, user_id, content
                                            )
                                        if not handled:
                                            handled = await moderate_chat_message(
                                                session, api_base, guild_id, channel_id,
                                                message_id, user_id, content
                                            )
                                        if handled:
                                            continue
                                    reply = greeting_reply(content)
                                    if reply:
                                        await send_message(session, api_base, channel_id, reply)

                                if (content.startswith("!") or content in ("مسح", "ف", "ق")) and not guild_id:
                                    continue
                                if ((content.startswith("!") and not content.startswith(("!اسأل ", "!ai ", "!تكت ")) and content != "!اغلاق") or content in ("مسح", "ف", "ق")) and guild_id:
                                    guild_info = await api_request(session, api_base, "GET", f"/v1/guilds/{guild_id}")
                                    if not guild_info or not is_command_admin(guild_id, author.get("id"), guild_info.get("owner_id")):
                                        await send_message(session, api_base, channel_id, "⛔ ما عندك صلاحية لاستخدام أوامر البوت.")
                                        continue

                                if content == "!اغلاق":
                                    tickets = load_tickets()
                                    info = tickets.get(str(channel_id))
                                    if not info or info.get("closed"):
                                        await send_message(session, api_base, channel_id, "هذا الروم ليس تكت مفتوحاً.")
                                    else:
                                        roles_data = await api_request(session, api_base, "GET", f"/v1/guilds/{guild_id}/roles")
                                        support = next((r for r in (roles_data or []) if r.get("name") == "🎫・Ticket Support"), None)
                                        member_data = await api_request(session, api_base, "GET", f"/v1/guilds/{guild_id}/members/{author.get('id')}")
                                        member_roles = (member_data or {}).get("roles", [])
                                        allowed = str(author.get("id")) == str(info.get("owner_id")) or (support and str(support.get("id")) in [str(x) for x in member_roles]) or str(author.get("id")) == str((await api_request(session, api_base, "GET", f"/v1/guilds/{guild_id}")).get("owner_id"))
                                        if not allowed:
                                            await send_message(session, api_base, channel_id, "⛔ إغلاق التكت لصاحبه أو فريق الدعم فقط.")
                                        else:
                                            tickets[str(channel_id)]["closed"] = True
                                            save_tickets(tickets)
                                            await api_request(session, api_base, "PUT", f"/v1/channels/{channel_id}/permissions/{info['owner_id']}", {"type": 1, "allow": "0", "deny": "2048"})
                                            await send_message(session, api_base, channel_id, "🔒 تم إغلاق التكت. فريق الدعم يستطيع إعادة فتحه أو حذفه يدوياً.")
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
                                        "!reset-confirm — تأكيد حذف رومات ورتب البوت وإعادة إنشائها\\n"
                                        "🎫 اختر نوع التكت بالتفاعل مع الرمز المناسب في روم فتح التكت\\n"
                                        "!اغلاق — إغلاق التكت الحالي\\n"
                                        "!اعطاء_صلاحية @عضو — منح صلاحيات الإدارة للأوامر\\n"
                                        "!سحب_صلاحية @عضو — سحب الصلاحية\\n"
                                        "مسح — حذف رسائل الروم (آخر 100 رسالة)\\nف — فتح الكتابة\\nق — قفل الكتابة"
                                    )
                                elif content.startswith("!اسأل "):
                                    memory_key = f"{guild_id or 'dm'}:{channel_id}:{author.get('id')}"
                                    answer = await ask_ai(session, content[6:].strip(), memory_key)
                                    await send_message(session, api_base, channel_id, answer)
                                elif content.startswith("!ai "):
                                    memory_key = f"{guild_id or 'dm'}:{channel_id}:{author.get('id')}"
                                    answer = await ask_ai(session, content[4:].strip(), memory_key)
                                    await send_message(session, api_base, channel_id, answer)
                                elif content.lower() in ("!setup", "!إعداد"):
                                    if guild_id:
                                        await send_message(session, api_base, channel_id, "⏳ عم أفحص الرومات والرتب...")
                                        result = await setup_guild(session, api_base, guild_id, author.get("id"))
                                        await send_message(session, api_base, channel_id, result)
                                elif content.lower() == "!reset":
                                    if guild_id:
                                        await send_message(
                                            session, api_base, channel_id,
                                            "⚠️ للتأكيد: اكتب !reset-confirm لحذف رومات وتصنيفات ورتب البوت المحددة ثم إعادة إنشائها. لن ألمس قاعدة البيانات أو إعدادات التشغيل أو الرومات والرتب الأخرى."
                                        )
                                elif content == "مسح":
                                    count = await clear_channel_messages(session, api_base, channel_id)
                                    await send_message(session, api_base, channel_id, f"🧹 تم حذف {count} رسالة من الروم." if count is not None else "❌ تعذر جلب الرسائل أو حذفها. افحص صلاحيات البوت.")
                                elif content == "ف":
                                    ok = await set_channel_writable(session, api_base, guild_id, channel_id, True)
                                    await send_message(session, api_base, channel_id, "🔓 تم فتح الروم للجميع." if ok else "❌ تعذر فتح الروم.")
                                elif content == "ق":
                                    ok = await set_channel_writable(session, api_base, guild_id, channel_id, False)
                                    await send_message(session, api_base, channel_id, "🔒 تم قفل الكتابة عن الأعضاء." if ok else "❌ تعذر قفل الروم.")
                                elif content.startswith("!اعطاء_صلاحية"):
                                    if str(author.get("id")) != str(guild_info.get("owner_id")):
                                        await send_message(session, api_base, channel_id, "⛔ المالك فقط يستطيع منح الصلاحيات.")
                                    else:
                                        import re
                                        match = re.search(r"<@!?([0-9]+)>", content)
                                        if not match:
                                            await send_message(session, api_base, channel_id, "استخدم: !اعطاء_صلاحية @الشخص")
                                        else:
                                            saved = load_command_permissions()
                                            members = saved.setdefault(str(guild_id), [])
                                            target = match.group(1)
                                            if target not in members:
                                                members.append(target)
                                            save_command_permissions(saved)
                                            await send_message(session, api_base, channel_id, "✅ تم منح صلاحية أوامر المسح والفتح والقفل.")
                                elif content.startswith("!سحب_صلاحية"):
                                    if str(author.get("id")) != str(guild_info.get("owner_id")):
                                        await send_message(session, api_base, channel_id, "⛔ المالك فقط يستطيع سحب الصلاحيات.")
                                    else:
                                        import re
                                        match = re.search(r"<@!?([0-9]+)>", content)
                                        if not match:
                                            await send_message(session, api_base, channel_id, "استخدم: !سحب_صلاحية @الشخص")
                                        else:
                                            saved = load_command_permissions()
                                            saved[str(guild_id)] = [x for x in saved.get(str(guild_id), []) if x != match.group(1)]
                                            save_command_permissions(saved)
                                            await send_message(session, api_base, channel_id, "✅ تم سحب الصلاحية.")
                                elif content == "!قائمة_الصلاحيات":
                                    saved = load_command_permissions()
                                    members = saved.get(str(guild_id), [])
                                    await send_message(session, api_base, channel_id, "المصرح لهم: " + (", ".join(members) if members else "لا يوجد"))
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
                                    member_id = user.get("id")
                                    await send_message(
                                        session, api_base, welcome["id"],
                                        f"🎉 أهلاً وسهلاً بك <@{member_id}>!\n"
                                        f"❤️ نورت السيرفر، نتمنى لك وقتًا ممتعًا.\n"
                                        f"👥 صار عدد أعضاء السيرفر: {member_count}"
                                    )

                    elif message.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                        print(
                            "Gateway connection closed. "
                            f"close_code={ws.close_code!r}, "
                            f"exception={ws.exception()!r}, "
                            f"message_type={message.type!r}"
                        )
                        break
            finally:
                if heartbeat_task:
                    heartbeat_task.cancel()
                    try:
                        await heartbeat_task
                    except asyncio.CancelledError:
                        pass
                if presence_task:
                    presence_task.cancel()
                    try:
                        await presence_task
                    except asyncio.CancelledError:
                        pass


async def run_forever():
    """Keep the bot alive and reconnect after gateway/network failures."""
    delay = 5
    while True:
        try:
            await run()
            print("Gateway session ended; reconnecting.")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"Bot connection failed: {type(exc).__name__}: {exc}")
        await asyncio.sleep(delay)
        delay = min(delay * 2, 60)


if __name__ == "__main__":
    try:
        asyncio.run(run_forever())
    except KeyboardInterrupt:
        print("Bot stopped.")
