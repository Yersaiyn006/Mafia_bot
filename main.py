import asyncio
import sys
import owner_features as owner
import admin_ui
import reliable_runtime
import night_rules
import safe_economy
import localization
import logging
import copy
import html as html_utils
import json
import os
import random
import time
import re
from pathlib import Path


from aiogram import Bot, Dispatcher, F, BaseMiddleware
from aiogram.filters import Command
from aiogram.types import (
    Message,
    CallbackQuery,
    LabeledPrice,
    PreCheckoutQuery,
    BotCommand,
    BotCommandScopeDefault,
    BotCommandScopeAllGroupChats,
    ChatPermissions,
    ChatMemberUpdated,
    EphemeralMessageParameters,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder
from dotenv import load_dotenv
from aiohttp import web, ClientSession
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
from database import init_db, close_db, get_pool, create_tables
from admin_bridge import ensure_admin_bridge_tables, queue_role_snapshots, queue_night_event
from aiogram.types import FSInputFile


# =========================================================
# CONFIG
# =========================================================

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")

if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN не найден в .env")

PROVIDER_TOKEN = os.getenv("PROVIDER_TOKEN", "")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
owner.install(sys.modules[__name__])
admin_ui.install(sys.modules[__name__])
runtime = reliable_runtime.install(sys.modules[__name__])

BOT_USERNAME = None
BOT_DISPLAY_NAME = "Mafia"

games = {}
chat_settings = {}
leave_cooldowns = {}
pending_chat_give = {}
ACKED_CALLBACKS = set()

BASE_DIR = Path(__file__).resolve().parent
NIGHT_GIF_PATH = BASE_DIR / "assets" / "night.mp4"
MORNING_GIF_PATH = BASE_DIR / "assets" / "morning.mp4"

NIGHT_TIME = 30
DISCUSSION_TIME = 30
VOTING_TIME = 60

MIN_PLAYERS = 4
MAX_PLAYERS = 20
REGISTRATION_EXTEND_SECONDS = 30


# =========================================================
# ROLES
# =========================================================

ROLE_TOWNIE = "townie"
ROLE_DON = "don"
ROLE_MAFIA = "mafia"
ROLE_DETECTIVE = "detective"
ROLE_SERGEANT = "sergeant"
ROLE_DOCTOR = "doctor"
ROLE_MANIAC = "maniac"
ROLE_HOOKER = "hooker"
ROLE_LAWYER = "lawyer"
ROLE_SUICIDE = "suicide"
ROLE_HOBO = "hobo"
ROLE_LUCKY = "lucky"
ROLE_KAMIKAZE = "kamikaze"
ROLE_JOURNALIST = "journalist"
ROLE_BODYGUARD = "bodyguard"
ROLE_MAYOR = "mayor"

ROLE_NAMES = {
    ROLE_TOWNIE: "👨🏼 Мирный житель",
    ROLE_DON: "🤵🏻 Дон",
    ROLE_MAFIA: "🤵🏼 Мафия",
    ROLE_DETECTIVE: "🕵🏻 Комиссар Каттани",
    ROLE_SERGEANT: "👮🏼‍♂️ Сержант",
    ROLE_DOCTOR: "👨🏼‍⚕️ Доктор",
    ROLE_MANIAC: "🔪 Маньяк",
    ROLE_HOOKER: "💃 Любовница",
    ROLE_LAWYER: "👨🏼‍💼 Адвокат",
    ROLE_SUICIDE: "🤦🏼‍♂️ Самоубийца",
    ROLE_HOBO: "🧙🏼‍♂️ Бомж",
    ROLE_LUCKY: "🤞 Счастливчик",
    ROLE_KAMIKAZE: "💣 Камикадзе",
    ROLE_JOURNALIST: "📰 Журналист",
    ROLE_BODYGUARD: "🛡 Телохранитель",
    ROLE_MAYOR: "🏛 Мэр",
}

ROLE_EMOJI = {
    ROLE_TOWNIE: "👨🏼",
    ROLE_DON: "🤵🏻",
    ROLE_MAFIA: "🤵🏼",
    ROLE_DETECTIVE: "🕵🏻",
    ROLE_SERGEANT: "👮🏼‍♂️",
    ROLE_DOCTOR: "👨🏼‍⚕️",
    ROLE_MANIAC: "🔪",
    ROLE_HOOKER: "💃",
    ROLE_LAWYER: "👨🏼‍💼",
    ROLE_SUICIDE: "🤦🏼‍♂️",
    ROLE_HOBO: "🧙🏼‍♂️",
    ROLE_LUCKY: "🤞",
    ROLE_KAMIKAZE: "💣",
    ROLE_JOURNALIST: "📰",
    ROLE_BODYGUARD: "🛡",
    ROLE_MAYOR: "🏛",
}

SPECIAL_ROLE_ORDER = [
    ROLE_DETECTIVE,
    ROLE_DOCTOR,
    ROLE_SERGEANT,
    ROLE_LAWYER,
    ROLE_JOURNALIST,
    ROLE_HOBO,
    ROLE_LUCKY,
    ROLE_MANIAC,
    ROLE_HOOKER,
    ROLE_SUICIDE,
    ROLE_KAMIKAZE,
]


def is_mafia_role(role):
    """Actual armed mafia members who participate in the nightly kill."""
    return role in (ROLE_DON, ROLE_MAFIA)


def is_mafia_team_role(role):
    """Roles that win with the mafia. Lawyer is mafia-aligned but does not know them."""
    return role in (ROLE_DON, ROLE_MAFIA, ROLE_LAWYER)


def role_team(role):
    """Team used by Journalist comparisons."""
    if is_mafia_team_role(role):
        return "mafia"
    if role == ROLE_MANIAC:
        return "maniac"
    if role == ROLE_SUICIDE:
        return "suicide"
    return "town"


# =========================================================
# PER-CHAT SETTINGS / LOCALIZATION
# =========================================================

LANGUAGES = [
    ("ru", "🇷🇺 Русский"), ("en", "🇺🇸 English"),
    ("uk", "🇺🇦 Українська"), ("be", "🇧🇾 Беларуская"),
    ("de", "🇩🇪 Deutsch"), ("fr", "🇫🇷 Le Français"),
    ("it", "🇮🇹 Italiano"), ("es", "🇪🇸 Español"),
    ("pl", "🇵🇱 Polski"), ("lv", "🇱🇻 Latvian"),
    ("cs", "🇨🇿 Čeština"), ("uz", "🇺🇿 O'zbek"),
    ("kaa", "🇺🇿 Qaraqalpaq"), ("az", "🇦🇿 Azərbaycan"),
    ("hy", "🇦🇲 Հայերեն"), ("ka", "🇬🇪 ქართული"),
    ("tr", "🇹🇷 Türkçe"), ("tt", "🇷🇺 Татарча"),
    ("kk", "🇰🇿 Қазақша"), ("ky", "🇰🇬 Кыргызча"),
    ("tg", "🇹🇯 Забони тоҷикӣ"), ("ko", "🇰🇷 한국어"),
    ("hi", "🇮🇳 हिन्दी"), ("zh", "🇨🇳 中文"),
    ("ar", "🇸🇦 عربي"), ("id", "🇮🇩 Indonesian"),
    ("ro", "🇷🇴 Română"), ("ms", "🇲🇾 Melayu"),
    ("pt", "🇧🇷 Português"), ("vi", "🇻🇳 Tiếng Việt"),
    ("bn", "🇧🇩 বাংলা"), ("ur", "🇵🇰 اردو"),
]

PROFILE_LANGUAGES = [("ru", "🇷🇺 Русский"), ("en", "🇺🇸 English"), ("kk", "🇰🇿 Қазақша")]

SETTINGS_I18N = {
    "ru": {"private":"👁 Only visible to you", "title":"Какие параметры вы хотите изменить?", "roles":"🎭 Роли", "timings":"🕐 Тайминги", "mute":"🙊 Молчанка", "misc":"🛠 Разное", "language":"🇷🇺 Язык / Language", "exit":"🔙 Выход", "back":"⬅️ Назад", "yes":"Да", "no":"Нет", "saved":"✅ Настройки сохранены", "choose_role":"Какую роль вы хотите настроить?", "choose_timing":"Выберите какие тайминги необходимо изменить:", "choose_misc":"Выберите какие из дополнительных настроек вы хотите изменить", "choose_lang":"Выберите язык / Choose language", "choose_mute":"Отключение возможности писать сообщения в чате"},
    "kk": {"private":"👁 Тек саған көрінеді", "title":"Қай параметрлерді өзгерткің келеді?", "roles":"🎭 Рөлдер", "timings":"🕐 Уақыттар", "mute":"🙊 Үнсіздік", "misc":"🛠 Басқа", "language":"🇰🇿 Тіл / Language", "exit":"🔙 Шығу", "back":"⬅️ Артқа", "yes":"Иә", "no":"Жоқ", "saved":"✅ Баптаулар сақталды", "choose_role":"Қай рөлді баптағың келеді?", "choose_timing":"Қай уақыт параметрін өзгерткің келеді?", "choose_misc":"Қосымша баптауды таңда", "choose_lang":"Тілді таңдаңыз / Choose language", "choose_mute":"Чатқа хабарлама жазу мүмкіндігін өшіру"},
    "en": {"private":"👁 Only visible to you", "title":"Which settings do you want to change?", "roles":"🎭 Roles", "timings":"🕐 Timings", "mute":"🙊 Mute", "misc":"🛠 Misc", "language":"🇺🇸 Language", "exit":"🔙 Exit", "back":"⬅️ Back", "yes":"Yes", "no":"No", "saved":"✅ Settings saved", "choose_role":"Which role do you want to configure?", "choose_timing":"Choose the timing to change:", "choose_misc":"Choose an additional setting to change", "choose_lang":"Choose language", "choose_mute":"Disable the ability to write messages in chat"},
}

# For all other languages the entire settings tree stays functional and uses
# concise English fallback labels. The selected language is still stored per chat.
def stx(lang, key):
    base = SETTINGS_I18N.get(lang)
    if base and key in base:
        return base[key]
    source = SETTINGS_I18N["ru"].get(key, SETTINGS_I18N["en"].get(key, key))
    return DYNAMIC_LABELS.get(lang, {}).get(source, SETTINGS_I18N["en"].get(key, source))


TRANSLATION_CACHE = {}
_OFFLINE_PHRASES = None
DYNAMIC_LABELS = {}


def detect_game_source_language(text):
    """The bot's authored game strings are RU/KK/EN. Never let an external
    translator guess Uzbek for a short Cyrillic phrase."""
    plain = re.sub(r"<[^>]+>", " ", str(text or "")).lower()

    # Unique Kazakh letters are decisive.
    if re.search(r"[әғқңөұүһі]", plain):
        return "kk"

    # Common Kazakh game/UI words that may contain no unique Kazakh letters.
    kk_words = {
        "ойын", "ойыншы", "ойыншылар", "дауыс", "беру", "түн", "күн",
        "таңда", "таңдады", "өлді", "өлтірді", "тірі", "құрбан",
        "мафия", "дәрігер", "бейбіт", "тұрғын", "қорғаушы", "кезек",
        "басталды", "аяқталды", "қалды", "үшін", "сен", "сіз", "кім",
        "және", "немесе", "келесі", "хабарлама", "жібер", "қосылды"
    }
    words = set(re.findall(r"[а-яёәғқңөұүһі]+", plain))
    if len(words & kk_words) >= 2:
        return "kk"

    # Latin-only authored strings in the project are English.
    if re.search(r"[a-z]", plain) and not re.search(r"[а-яёәғқңөұүһі]", plain):
        return "en"

    return "ru"


async def auto_translate(text, target_lang):
    """Strict RU/KK localization. Source language is explicit, never auto/Uzbek."""
    if not text or not target_lang:
        return text
    global _OFFLINE_PHRASES
    if _OFFLINE_PHRASES is None:
        _OFFLINE_PHRASES = localization.Phrasebook(sys.modules[__name__])
    offline = _OFFLINE_PHRASES.translate(str(text), target_lang)
    if offline is not None:
        return offline

    target_lang = "kk" if target_lang == "kk" else "ru" if target_lang == "ru" else target_lang
    source_lang = detect_game_source_language(text)

    if source_lang == target_lang:
        return text

    cache_key = (source_lang, target_lang, text)
    if cache_key in TRANSLATION_CACHE:
        return TRANSLATION_CACHE[cache_key]

    protected = {}
    work = str(text)

    # Protect complete Telegram mention anchors first, then remaining HTML tags.
    chunks = re.findall(r"<a\b[^>]*>.*?</a>|<[^>]+>", work, flags=re.I | re.S)
    for i, chunk in enumerate(dict.fromkeys(chunks)):
        token = f"ZXHTMLTOKEN{i}ZX"
        protected[token] = chunk
        work = work.replace(chunk, token)

    try:
        async with ClientSession() as session:
            async with session.get(
                "https://translate.googleapis.com/translate_a/single",
                params={"client":"gtx", "sl":source_lang, "tl":target_lang, "dt":"t", "q":work},
                timeout=2.0,
            ) as resp:
                if resp.status != 200:
                    return text
                data = await resp.json(content_type=None)
        translated = "".join(part[0] for part in (data[0] or []) if part and part[0])
        translated = translated or work
        if any(token not in translated for token in protected):
            translated = text
        else:
            for token, chunk in protected.items():
                translated = translated.replace(token, chunk)
        if re.search(r"ZX(?:PLAYERNAME|HTML)TOKEN\d+ZX", translated):
            translated = text
    except Exception:
        translated = text
    TRANSLATION_CACHE[cache_key] = translated
    return translated


async def ensure_language_pack(lang):
    if lang in DYNAMIC_LABELS:
        return
    if lang == "ru":
        DYNAMIC_LABELS[lang] = {}
        return
    sources = []
    sources.extend(SETTINGS_I18N["ru"].values())
    sources.extend(ROLE_SETTING_LABELS.values() if "ROLE_SETTING_LABELS" in globals() else [])
    sources.extend(TIMING_LABELS.values() if "TIMING_LABELS" in globals() else [])
    sources.extend(MUTE_OPTIONS.values() if "MUTE_OPTIONS" in globals() else [])
    sources.extend(MISC_OPTIONS.values() if "MISC_OPTIONS" in globals() else [])
    sources.extend(BOOL_DESCRIPTIONS.values() if "BOOL_DESCRIPTIONS" in globals() else [])
    sources.extend([
        "🎭 Роль", "🤵🏻 Дон ищет 🕵🏻 Комиссара Каттани", "🔀 Порядок ролей",
        "♻️ Сбросить порядок", "Авто", "Выберите количество мафии.",
        "Чем выше роль в списке, тем раньше она появится в партии. На малом составе выпадают только первые.",
        "⬆️/⬇️ — поменять роль местами с соседом.",
        "➕ Войти", "🚪 Выйти", "🔄 Обновить", "▶️ Начать", "❌ Отменить игру",
        "🚫 Пропустить действие", "🚫 Пропустить голос",
        "Выключено", "30 мин.", "1 ч.", "2 ч.", "3 ч.", "6 ч.", "12 ч.", "24 ч.",
    ])
    # unique, preserve order
    unique = list(dict.fromkeys(sources))
    pack = {}
    # Translate in small batches. The separator is deliberately artificial and
    # survives Google Translate in practice; fallback keeps the original text.
    sep = "\nZXQSEPZXQ\n"
    for i in range(0, len(unique), 12):
        batch = unique[i:i+12]
        joined = sep.join(batch)
        translated = await auto_translate(joined, lang)
        parts = translated.split("ZXQSEPZXQ")
        if len(parts) == len(batch):
            for src, dst in zip(batch, parts):
                pack[src] = dst.strip()
        else:
            for src in batch:
                pack[src] = await auto_translate(src, lang)
    DYNAMIC_LABELS[lang] = pack


def ui_label(lang, text):
    return DYNAMIC_LABELS.get(lang, {}).get(text, text)


async def localize_game_text(game, text):
    """Translate prose, never allow a machine translator to corrupt player names.

    The old ZXPLAYERNAMETOKEN placeholders were translated themselves, so
    nicknames appeared as ZXPLAYERNAMETOKEN5ZX in the group chat.
    """
    if not text:
        return text
    if any(str(text).startswith(prefix) for prefix in (
        "🤵🏻 <b>Регистрация открыта</b>",
        "🤵🏻 <b>Ойынға тіркелу ашық</b>",
        "🤵🏻 <b>Registration is open</b>",
    )):
        return text
    lang = game_lang(game) if game else "ru"
    if lang == detect_game_source_language(text):
        return text
    if not game:
        return await auto_translate(text, lang)

    work = str(text)
    protected = {}
    names = sorted(
        {str(p.get("name", "")) for p in game.get("players", {}).values()
         if len(str(p.get("name", "")).strip()) >= 2},
        key=len, reverse=True,
    )
    for i, name in enumerate(names):
        # Digits are much less likely to be translated or respelled than
        # alphabetic placeholder names. Never replace substrings inside words.
        token = f"9876543210{i:04d}0123456789"
        pattern = re.compile(r"(?<!\w)" + re.escape(name) + r"(?!\w)")
        if pattern.search(work):
            work = pattern.sub(lambda _: token, work)
            protected[token] = name

    translated = await auto_translate(work, lang)
    # A lost/modified marker means the translated text is unsafe. Fall back to
    # original rather than ever exposing internal placeholders or wrong names.
    if any(token not in translated for token in protected):
        return text
    for token, name in protected.items():
        translated = translated.replace(token, name)
    if "ZXPLAYERNAMETOKEN" in translated or "9876543210" in translated:
        return text
    return translated


def resolve_game_for_chat(chat_id):
    game = games.get(chat_id)
    if game is not None:
        return game
    for current in games.values():
        if chat_id in current.get("players", {}):
            return current
    return None


async def localize_for_chat(chat_id, text):
    if text is None:
        return text
    # Lobby is authored in the chosen language and contains HTML user mentions.
    # Translating it again previously corrupted Telegram nicknames.
    if any(text.startswith(prefix) for prefix in (
        "🤵🏻 <b>Регистрация открыта</b>",
        "🤵🏻 <b>Ойынға тіркелу ашық</b>",
        "🤵🏻 <b>Registration is open</b>",
    )):
        return text

    game = resolve_game_for_chat(chat_id)
    if game is not None:
        return await localize_game_text(game, text)

    if chat_id in chat_settings:
        lang = get_chat_settings(chat_id).get("language", "ru")
        return await auto_translate(text, lang)

    return text


async def fast_ack(callback, text=None):
    if len(ACKED_CALLBACKS) > 5000:
        ACKED_CALLBACKS.clear()
    try:
        await callback.answer(text)
        ACKED_CALLBACKS.add(callback.id)
    except Exception:
        pass


async def localized_callback_answer(callback, text=None, **kwargs):
    if callback.id in ACKED_CALLBACKS:
        if text and kwargs.get("show_alert"):
            await bot.send_message(callback.from_user.id,text)
        return
    if text is not None:
        chat_id = callback.message.chat.id if callback.message else callback.from_user.id
        text = await localize_for_chat(chat_id, text)
    return await callback.answer(text, **kwargs)


async def localized_message_answer(message, text, **kwargs):
    text = await localize_for_chat(message.chat.id, text)
    return await bot.send_message(message.chat.id, text, **kwargs)


def strip_emoji(text):
    # Good-enough Unicode emoji remover for the optional no-emoji mode.
    return re.sub(
        r"[\U0001F1E6-\U0001F1FF\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F]",
        "", text
    )


async def send_localized_message(chat_id, text, **kwargs):
    game = games.get(chat_id)
    if game is None:
        for current in games.values():
            if chat_id in current.get("players", {}):
                game = current
                break
    if game is not None:
        cfg = game_cfg(game)
        text = await localize_game_text(game, text)
        if not cfg.get("show_emoji", True):
            text = strip_emoji(text)
        if cfg.get("protect_content", False):
            kwargs.setdefault("protect_content", True)
    elif chat_id in chat_settings:
        # Commands such as /top and /balance must still follow the group's
        # selected language even when no game is currently running.
        cfg = get_chat_settings(chat_id)
        lang = cfg.get("language", "ru")
        if lang != "ru":
            text = await auto_translate(text, lang)
        if not cfg.get("show_emoji", True):
            text = strip_emoji(text)
        if cfg.get("protect_content", False):
            kwargs.setdefault("protect_content", True)
    return await bot.send_message(chat_id, text, **kwargs)

ROLE_SETTING_ORDER = [
    # Verified current TrueMafia progression (2026): 4,6,8,...,20 players.
    ROLE_DOCTOR, ROLE_DETECTIVE, ROLE_SUICIDE, ROLE_HOBO, ROLE_HOOKER,
    ROLE_SERGEANT, ROLE_MANIAC, ROLE_LAWYER, ROLE_JOURNALIST,
]

# Extra verified TrueMafia town roles are handled by their own mechanics/settings.
TRUE_MAFIA_EXTRA_ROLES = [ROLE_LUCKY, ROLE_KAMIKAZE, ROLE_BODYGUARD, ROLE_MAYOR]
ROLE_SETTINGS_UI_ORDER = ROLE_SETTING_ORDER + TRUE_MAFIA_EXTRA_ROLES
LEGACY_ROLE_SETTING_ORDER = [
    ROLE_DETECTIVE, ROLE_DOCTOR, ROLE_SUICIDE, ROLE_HOOKER, ROLE_MANIAC,
    ROLE_HOBO, ROLE_SERGEANT, ROLE_LAWYER, ROLE_LUCKY, ROLE_KAMIKAZE,
    ROLE_JOURNALIST, ROLE_BODYGUARD, ROLE_MAYOR,
]


ROLE_SETTING_LABELS = {role: ROLE_NAMES[role] for role in ROLE_SETTINGS_UI_ORDER}


TIMING_OPTIONS = {
    "registration": [30,45,60,75,90,120,180,240,300,360],
    "night": [30,45,60,75,90,120,180,240,300,360],
    "voting": [60],
    "confirmation": [5,10,15,20,30,45,60],
}
TIMING_LABELS = {
    "registration":"🕐 Регистрация", "night":"🕐 Ночь",
    "voting":"🕐 Голосование", "confirmation":"🕐 Подтверждение",
    "leave_limit":"🕐 Ограничение выхода",
}
LEAVE_OPTIONS = [(0,"Выключено"),(1800,"30 мин."),(3600,"1 ч."),(7200,"2 ч."),(10800,"3 ч."),(21600,"6 ч."),(43200,"12 ч."),(86400,"24 ч.")]

MUTE_OPTIONS = {
    "mute_dead":"🙊 Для убитых", "mute_hooker":"🙊 Для жертв Любовницы",
    "mute_sleeping":"🙊 Для спящих", "mute_nonplayers":"🙊 Для неиграющих",
}

MISC_OPTIONS = {
    "admin_only_start":"👑 Админ запускает игру",
    "pin_registration":"📌 Пин регистрации",
    "buffs":"🚀 Включение бафов",
    "show_killers":"☠️ Показывать исполнителей",
    "delete_media":"🖼 Удаление медиа",
    "moderator_features":"🏅 Функции модератора",
    "mafia_count":"🤵🏻 Кол-во мафии",
    "secret_voting":"🙋 Тайное голосование",
    "confirmation_quorum":"⚖️ Кворум подтверждения",
    "show_targets":"🎃 Показывать цели",
    "show_roles":"🕵🏻 Показывать роли",
    "show_emoji":"😨 Показывать emoji",
    "friendly_fire":"☠️ Убийство союзников",
    "action_notifications":"🚨 Оповещение о действиях",
    "profanity_filter":"🙊 Фильтр мата",
    "skip_night":"🚫🌃 Пропуск ночного действия",
    "skip_voting":"🚫🌇 Пропуск дневного голосования",
    "protect_content":"✍️ Защита контента",
    "journalist_article":"📰 Статья Журналиста",
}

BOOL_DESCRIPTIONS = {
    "admin_only_start":"Разрешить запускать новую игру только администраторам?",
    "pin_registration":"Требуется ли закреплять (пин) сообщение о регистрации?",
    "buffs":"Требуется ли включить дополнительные возможности для игроков?",
    "show_killers":"Требуется ли отображать в чате роль того, кто совершил убийство?",
    "delete_media":"Требуется ли удалять публикуемые пользователями фото, видео и аудио?",
    "moderator_features":"Требуется ли включить дополнительные функции модератора?",
    "secret_voting":"Требуется ли скрывать выбор игроков до завершения голосования?",
    "show_targets":"Требуется ли показывать цели ночных действий?",
    "show_roles":"Требуется ли показывать роль погибшего или исключённого игрока?",
    "show_emoji":"Требуется ли использовать emoji в игровых сообщениях?",
    "friendly_fire":"Разрешить мафии выбирать союзников целью убийства?",
    "action_notifications":"Отправлять ли игрокам подтверждения их действий?",
    "profanity_filter":"Требуется ли удалять сообщения с матом во время игры?",
    "skip_night":"Разрешить игроку пропустить своё ночное действие?",
    "skip_voting":"Разрешить живому игроку пропустить дневное голосование?",
    "protect_content":"Включать защиту контента в игровых сообщениях, где это возможно?",
    "journalist_article":"Публиковать ли статью Журналиста утром?",
    "mute_dead":"Запрещать ли убитым игрокам писать сообщения в чате?",
    "mute_hooker":"Запрещать ли жертве Любовницы писать в чат до утра?",
    "mute_sleeping":"Запрещать ли живым игрокам писать в чат ночью?",
    "mute_nonplayers":"Запрещать ли неиграющим пользователям писать во время игры?",
}


def default_chat_settings():
    return {
        "owner_id": None,
        "language": "ru",
        "enabled_roles": {**{r: True for r in ROLE_SETTING_ORDER}, ROLE_LUCKY: True, ROLE_KAMIKAZE: True, ROLE_JOURNALIST: False, ROLE_BODYGUARD: False, ROLE_MAYOR: False},
        "don_checks_commissar": False,  # legacy setting, disabled: Don only votes for kills
        "role_order": list(ROLE_SETTING_ORDER),
        "timings": {"registration":60, "night":45, "day":45, "voting":60, "confirmation":10, "leave_limit":3600},
        "mute_dead": True, "mute_hooker": True, "mute_sleeping": True, "mute_nonplayers": True,
        "admin_only_start": True, "pin_registration": False, "buffs": True,
        "show_killers": True, "delete_media": False, "moderator_features": True,
        "mafia_count": 0, "secret_voting": False, "show_targets": False,
        "show_roles": True, "show_emoji": True, "friendly_fire": False,
        "action_notifications": True,
        "confirmation_quorum": 0,
        "profanity_filter": False, "skip_night": False, "skip_voting": False,
        "protect_content": False, "journalist_article": True,
    }


def _merge_settings(raw):
    base = default_chat_settings()
    if not isinstance(raw, dict):
        return base
    for k,v in raw.items():
        if k == "timings" and isinstance(v, dict):
            base["timings"].update(v)
        elif k == "enabled_roles" and isinstance(v, dict):
            base["enabled_roles"].update({rk: rv for rk, rv in v.items() if rk in set(ROLE_SETTING_ORDER + TRUE_MAFIA_EXTRA_ROLES)})
        elif k == "role_order" and isinstance(v, list):
            valid=[x for x in v if x in ROLE_SETTING_ORDER]
            # Migrate untouched pre-v5 groups to the corrected True Mafia-style order.
            if valid == LEGACY_ROLE_SETTING_ORDER:
                base["role_order"] = list(ROLE_SETTING_ORDER)
            else:
                base["role_order"] = valid + [x for x in ROLE_SETTING_ORDER if x not in valid]
        else:
            base[k]=v
    return base


def get_chat_settings(chat_id):
    if chat_id is None:
        return default_chat_settings()
    if chat_id not in chat_settings:
        chat_settings[chat_id] = default_chat_settings()
    return chat_settings[chat_id]


async def ensure_group_settings_table():
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS mafia_group_settings (
                chat_id BIGINT PRIMARY KEY,
                settings JSONB NOT NULL DEFAULT '{}'::jsonb,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)


async def load_group_settings():
    await ensure_group_settings_table()
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("SELECT chat_id, settings FROM mafia_group_settings")
    chat_settings.clear()
    for row in rows:
        raw = row["settings"]
        if isinstance(raw, str):
            try: raw=json.loads(raw)
            except Exception: raw={}
        chat_settings[int(row["chat_id"])] = _merge_settings(dict(raw or {}))


async def save_chat_settings(chat_id):
    cfg=get_chat_settings(chat_id)
    pool=await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("""
            INSERT INTO mafia_group_settings(chat_id, settings, updated_at)
            VALUES($1, $2::jsonb, NOW())
            ON CONFLICT(chat_id) DO UPDATE SET settings=EXCLUDED.settings, updated_at=NOW()
        """, chat_id, json.dumps(cfg, ensure_ascii=False))


def game_cfg(game):
    chat_id=game.get("chat_id")
    if game.get("started"):
        return game.get("settings",default_chat_settings())
    return get_chat_settings(chat_id) if chat_id is not None else game.get("settings",default_chat_settings())


def game_lang(game):
    return game_cfg(game).get("language", "ru")


async def promote_sergeant_if_needed(game):
    if not game.get("commissioner_was_assigned", False):
        return None
    has_commissar = any(p.get("alive") and p.get("role") == ROLE_DETECTIVE for p in game["players"].values())
    if has_commissar:
        return None
    for pid, player in game["players"].items():
        if player.get("alive") and player.get("role") == ROLE_SERGEANT:
            player["role"] = ROLE_DETECTIVE
            try:
                await send_localized_message(
                    pid,
                    "Теперь ты Комиссар Каттани"
                )
            except Exception:
                pass
            return pid
    return None


async def promote_mafia_if_needed(game):
    """If the Don dies, promote one living ordinary mafioso to Don."""
    if any(p.get("alive") and p.get("role") == ROLE_DON for p in game["players"].values()):
        return None
    candidates = [
        (pid, p) for pid, p in game["players"].items()
        if p.get("alive") and p.get("role") == ROLE_MAFIA
    ]
    if not candidates:
        return None
    new_don_id, new_don = random.choice(candidates)
    new_don["role"] = ROLE_DON
    for mafia_id, mafia_player in game["players"].items():
        if mafia_player.get("alive") and is_mafia_role(mafia_player.get("role")):
            try:
                await send_localized_message(
                    mafia_id,
                    f"{new_don['name']} - новый Дон"
                )
            except Exception:
                pass
    return new_don_id


async def is_group_admin(chat_id, user_id):
    """Check actual Telegram group privileges, independent of the saved settings owner.

    A group can have several administrators. owner_id controls the settings UI,
    not the right to start, stop or extend a game.
    """
    if not user_id:
        return False
    try:
        member = await bot.get_chat_member(chat_id, user_id)
        return getattr(member.status, "value", member.status) in ("creator", "administrator")
    except Exception:
        return False


async def is_settings_admin(chat_id, user_id):
    """Every current Telegram admin can manage this group's settings.

    owner_id is historical metadata, never an exclusive permission grant.
    Recheck membership on every callback so demoted admins lose access.
    """
    return bool(isinstance(chat_id, int) and chat_id < 0 and user_id
                and await is_group_admin(chat_id, user_id))


def mark(v):
    return "◼" if v else "◻"


def settings_home_keyboard(chat_id):
    cfg=get_chat_settings(chat_id); lang=cfg.get("language","ru")
    b=InlineKeyboardBuilder()
    b.button(text=stx(lang,"roles"), callback_data=f"st:roles:{chat_id}")
    b.button(text=stx(lang,"timings"), callback_data=f"st:timings:{chat_id}")
    b.button(text=stx(lang,"mute"), callback_data=f"st:mute:{chat_id}")
    b.button(text=stx(lang,"misc"), callback_data=f"st:misc:{chat_id}")
    b.button(text=stx(lang,"language"), callback_data=f"st:lang:{chat_id}")
    b.button(text=stx(lang,"exit"), callback_data=f"st:exit:{chat_id}")
    b.adjust(1)
    return b.as_markup()


def settings_roles_keyboard(chat_id):
    cfg=get_chat_settings(chat_id); lang=cfg.get("language","ru")
    b=InlineKeyboardBuilder()
    for role in ROLE_SETTINGS_UI_ORDER:
        label=ui_label(lang, ROLE_SETTING_LABELS[role])
        b.button(text=f"{ui_label(lang, '🎭 Роль')} {label}", callback_data=f"st:role:{role}:{chat_id}")
    b.button(text=stx(lang,"back"), callback_data=f"st:home:{chat_id}")
    b.adjust(1)
    return b.as_markup()


def yesno_keyboard(chat_id, key, current, back_to="misc"):
    cfg=get_chat_settings(chat_id); lang=cfg.get("language","ru")
    b=InlineKeyboardBuilder()
    b.button(text=f"{stx(lang,'yes')} {mark(current is True)}", callback_data=f"st:setbool:{key}:1:{chat_id}")
    b.button(text=f"{stx(lang,'no')} {mark(current is False)}", callback_data=f"st:setbool:{key}:0:{chat_id}")
    b.button(text=stx(lang,"back"), callback_data=f"st:{back_to}:{chat_id}")
    b.adjust(1)
    return b.as_markup()


def timing_menu_keyboard(chat_id):
    cfg=get_chat_settings(chat_id); lang=cfg.get("language","ru")
    b=InlineKeyboardBuilder()
    for key,label in TIMING_LABELS.items():
        b.button(text=ui_label(lang, label), callback_data=f"st:timing:{key}:{chat_id}")
    b.button(text=stx(lang,"back"), callback_data=f"st:home:{chat_id}")
    b.adjust(1)
    return b.as_markup()


def timing_values_keyboard(chat_id,key):
    cfg=get_chat_settings(chat_id); lang=cfg.get("language","ru")
    cur=cfg["timings"].get(key,0); b=InlineKeyboardBuilder()
    if key=="leave_limit":
        vals=LEAVE_OPTIONS
    else:
        vals=[(v,f"{v}") for v in TIMING_OPTIONS[key]]
    for val,label in vals:
        label = ui_label(lang, label)
        b.button(text=f"{label} {mark(cur==val)}", callback_data=f"st:settime:{key}:{val}:{chat_id}")
    b.button(text=stx(lang,"back"), callback_data=f"st:timings:{chat_id}")
    b.adjust(2 if len(vals)>5 else 1)
    return b.as_markup()


def mute_menu_keyboard(chat_id):
    cfg=get_chat_settings(chat_id); lang=cfg.get("language","ru")
    b=InlineKeyboardBuilder()
    for key,label in MUTE_OPTIONS.items():
        b.button(text=ui_label(lang, label), callback_data=f"st:bool:{key}:mute:{chat_id}")
    b.button(text=stx(lang,"back"), callback_data=f"st:home:{chat_id}")
    b.adjust(1)
    return b.as_markup()


def misc_menu_keyboard(chat_id):
    cfg=get_chat_settings(chat_id); lang=cfg.get("language","ru")
    b=InlineKeyboardBuilder()
    for key,label in MISC_OPTIONS.items():
        if key=="confirmation_quorum":
            b.button(text=ui_label(lang,label),callback_data=f"st:quorum:{chat_id}")
        elif key=="mafia_count":
            b.button(text=ui_label(lang, label), callback_data=f"st:mafiacount:{chat_id}")
        else:
            b.button(text=ui_label(lang, label), callback_data=f"st:bool:{key}:misc:{chat_id}")
    b.button(text=stx(lang,"back"), callback_data=f"st:home:{chat_id}")
    b.adjust(1)
    return b.as_markup()


def confirmation_quorum_keyboard(chat_id):
    cfg=get_chat_settings(chat_id);b=InlineKeyboardBuilder();lang=cfg.get("language","ru")
    for value in (0,25,50,75,100):
        label=({"ru":"Без кворума","kk":"Кворумсыз","en":"No quorum"}.get(lang,"No quorum") if value==0 else f"{value}%")
        b.button(text=f"{label} {mark(cfg.get('confirmation_quorum',0)==value)}",callback_data=f"st:setquorum:{value}:{chat_id}")
    b.button(text=stx(lang,"back"),callback_data=f"st:misc:{chat_id}");b.adjust(1)
    return b.as_markup()


def language_settings_keyboard(chat_id):
    cfg=get_chat_settings(chat_id); lang=cfg.get("language","ru")
    b=InlineKeyboardBuilder()
    for code,label in LANGUAGES:
        b.button(text=f"{label} {mark(lang==code)}", callback_data=f"st:setlang:{code}:{chat_id}")
    b.button(text=stx(lang,"back"), callback_data=f"st:home:{chat_id}")
    b.adjust(2)
    return b.as_markup()


def mafia_count_keyboard(chat_id):
    cfg=get_chat_settings(chat_id); lang=cfg.get("language","ru"); cur=int(cfg.get("mafia_count",0)); b=InlineKeyboardBuilder()
    for n in range(0,9):
        label=ui_label(lang, "Авто") if n==0 else str(n)
        b.button(text=f"{label} {mark(cur==n)}", callback_data=f"st:setmafia:{n}:{chat_id}")
    b.button(text=stx(lang,"back"), callback_data=f"st:misc:{chat_id}")
    b.adjust(3,3,3,1)
    return b.as_markup()


def role_order_keyboard(chat_id):
    cfg=get_chat_settings(chat_id); lang=cfg.get("language","ru"); b=InlineKeyboardBuilder()
    for idx,role in enumerate(cfg["role_order"]):
        b.button(text=f"{idx+1}. {ui_label(lang, ROLE_SETTING_LABELS[role])}", callback_data=f"st:nop:{chat_id}")
        b.button(text="⬆️", callback_data=f"st:rup:{role}:{chat_id}")
        b.button(text="⬇️", callback_data=f"st:rdown:{role}:{chat_id}")
    b.button(text=ui_label(lang, "♻️ Сбросить порядок"), callback_data=f"st:rreset:{chat_id}")
    b.button(text=stx(lang,"back"), callback_data=f"st:roles:{chat_id}")
    b.adjust(*([3]*len(cfg["role_order"])),1,1)
    return b.as_markup()


async def settings_edit(message, chat_id, text, reply_markup=None, parse_mode=None):
    lang = get_chat_settings(chat_id).get("language", "ru")
    if lang != "ru":
        text = await auto_translate(text, lang)
    await safe_edit_message(message, text, reply_markup, parse_mode=parse_mode)


async def send_settings_home(user_id, chat_id, edit_message=None, ephemeral=False, ephemeral_params=None):
    cfg=get_chat_settings(chat_id); lang=cfg.get("language","ru")
    try:
        chat=await bot.get_chat(chat_id); title=chat.title or str(chat_id)
    except Exception:
        title=str(chat_id)
    text=f"<b>{esc(title)}</b>\n{stx(lang,'title')}"
    if edit_message:
        await safe_edit_message(edit_message,text,settings_home_keyboard(chat_id),parse_mode="HTML")
    elif ephemeral:
        await bot.send_message(
            chat_id, text, reply_markup=settings_home_keyboard(chat_id), parse_mode="HTML",
            ephemeral_message_parameters=(ephemeral_params or EphemeralMessageParameters(receiver_user_id=user_id)),
        )
    else:
        await bot.send_message(user_id,text,reply_markup=settings_home_keyboard(chat_id),parse_mode="HTML")


@dp.my_chat_member()
async def remember_bot_adder(event: ChatMemberUpdated):
    if event.chat.type not in ("group", "supergroup"):
        return
    old = event.old_chat_member.status
    new = event.new_chat_member.status
    added = old in ("left", "kicked") and new in ("member", "administrator")
    promoted = old == "member" and new == "administrator"
    if not (added or promoted):
        return
    if added:
        cfg = get_chat_settings(event.chat.id)
        cfg["owner_id"] = event.from_user.id
        await save_chat_settings(event.chat.id)
        await admin_ui.welcome(sys.modules[__name__], event.chat.id, rights=new == "administrator")
    elif promoted:
        lang = get_chat_settings(event.chat.id)["language"]
        await bot.send_message(event.chat.id, admin_ui.text(lang, "rights"), parse_mode="HTML")
    if new == "administrator" and not await owner.rental_active(event.chat.id):
        await admin_ui.rental_card(sys.modules[__name__], event.chat.id)


@dp.message(Command("settings"))
async def settings_command(message: Message):
    if message.chat.type not in ("group","supergroup"):
        await localized_message_answer(message, "⚠️ /settings нужно открыть из группы, чтобы настройки были привязаны именно к ней.")
        return
    chat_id=message.chat.id
    if not message.from_user or not await is_settings_admin(chat_id,message.from_user.id):
        await localized_message_answer(message, "❌ Настройки доступны только владельцу/администратору группы.")
        return
    cfg=get_chat_settings(chat_id)
    await ensure_language_pack(cfg.get("language", "ru"))
    try:
        params = message.as_ephemeral_message_parameters() or EphemeralMessageParameters(receiver_user_id=message.from_user.id)
        await send_settings_home(message.from_user.id, chat_id, ephemeral=True, ephemeral_params=params)
    except Exception:
        try:
            await send_settings_home(message.from_user.id, chat_id)
            await localized_message_answer(message, "⚙️ Telegram не принял ephemeral-сообщение, поэтому настройки открыты в личке.")
        except Exception:
            await localized_message_answer(message, "❌ Не удалось открыть настройки. Убедись, что бот администратор группы и ты запускал его в личке.")


@dp.callback_query(lambda c: c.data and c.data.startswith("st:"))
async def settings_callbacks(callback: CallbackQuery):
    parts=callback.data.split(":")
    action=parts[1]
    try:
        chat_id=int(parts[-1])
    except Exception:
        await localized_callback_answer(callback, "Ошибка настроек",show_alert=True); return
    origin = getattr(getattr(callback, "message", None), "chat", None)
    if chat_id >= 0 or (origin and origin.type in ("group", "supergroup") and origin.id != chat_id):
        await localized_callback_answer(callback, "❌ Настройки относятся к другой группе.", show_alert=True); return
    if not callback.from_user or not await is_settings_admin(chat_id,callback.from_user.id):
        await localized_callback_answer(callback, "Нет доступа",show_alert=True); return
    cfg=get_chat_settings(chat_id); lang=cfg.get("language","ru")
    arity={"home":3,"roles":3,"role":4,"doncheck":3,"timings":3,"timing":4,"settime":5,
           "mute":3,"misc":3,"bool":5,"setbool":5,"mafiacount":3,"setmafia":4,"lang":3,
           "setlang":4,"roleorder":3,"rup":4,"rdown":4,"rreset":3,"nop":3,"exit":3,"quorum":3,"setquorum":4}
    valid=action in arity and len(parts)==arity[action]
    if valid and action=="timing":valid=parts[2] in TIMING_LABELS
    if valid and action=="settime":
        allowed=[v for v,_ in LEAVE_OPTIONS] if parts[2]=="leave_limit" else TIMING_OPTIONS.get(parts[2],[])
        valid=parts[3].isdigit() and int(parts[3]) in allowed
    if valid and action=="bool":valid=parts[2] in BOOL_DESCRIPTIONS and parts[3] in ("mute","misc","roles")
    if valid and action=="setbool":
        key=parts[2]
        valid=parts[3] in ("0","1") and (key in BOOL_DESCRIPTIONS or (key.startswith("role.") and key[5:] in ROLE_SETTINGS_UI_ORDER))
    if valid and action=="setquorum":valid=parts[2] in ("0","25","50","75","100")
    if valid and action=="setmafia":valid=parts[2].isdigit() and 0<=int(parts[2])<=8
    if valid and action in ("role","rup","rdown"):valid=parts[2] in ROLE_SETTINGS_UI_ORDER
    if not valid:
        await localized_callback_answer(callback,"❌ Ошибка настроек",show_alert=True)
        return

    if action=="home":
        await send_settings_home(callback.from_user.id,chat_id,callback.message)
    elif action=="roles":
        await settings_edit(callback.message, chat_id,stx(lang,'choose_role'),settings_roles_keyboard(chat_id))
    elif action=="role":
        role=parts[2]; cur=bool(cfg["enabled_roles"].get(role,True))
        label=ROLE_SETTING_LABELS.get(role,role)
        await settings_edit(callback.message, chat_id,f"Требуется ли включить роль {label}?",yesno_keyboard(chat_id,f"role.{role}",cur,"roles"))
    elif action=="doncheck":
        await settings_edit(callback.message, chat_id,
                            "🤵🏻 Дон участвует в выборе жертвы вместе с мафией. "
                            "Отдельной проверки Комиссара у Дона нет.",
                            settings_roles_keyboard(chat_id))
    elif action=="timings":
        await settings_edit(callback.message, chat_id,stx(lang,'choose_timing'),timing_menu_keyboard(chat_id))
    elif action=="timing":
        key=parts[2]
        if key=="leave_limit":
            prompt="Выберите длительность, в течение которой пользователь не сможет присоединяться к игре, если он досрочно покинул предыдущую игру."
        else:
            prompt=f"Выберите длительность: {TIMING_LABELS.get(key,key)} (сек.)"
        await settings_edit(callback.message, chat_id,f"{prompt}",timing_values_keyboard(chat_id,key))
    elif action=="settime":
        key=parts[2]; val=int(parts[3]); cfg["timings"][key]=val; await save_chat_settings(chat_id)
        await settings_edit(callback.message, chat_id,f"{TIMING_LABELS.get(key,key)}",timing_values_keyboard(chat_id,key))
    elif action=="mute":
        await settings_edit(callback.message, chat_id,stx(lang,'choose_mute'),mute_menu_keyboard(chat_id))
    elif action=="misc":
        await settings_edit(callback.message, chat_id,stx(lang,'choose_misc'),misc_menu_keyboard(chat_id))
    elif action=="bool":
        key=parts[2]; back=parts[3]
        await settings_edit(callback.message, chat_id,f"{BOOL_DESCRIPTIONS.get(key,key)}",yesno_keyboard(chat_id,key,bool(cfg.get(key)),back))
    elif action=="setbool":
        key=parts[2]; val=parts[3]=="1"
        if key.startswith("role."):
            role=key.split(".",1)[1]; cfg["enabled_roles"][role]=val; back="roles"
        else:
            cfg[key]=val; back="roles" if key=="don_checks_commissar" else ("mute" if key.startswith("mute_") else "misc")
        await save_chat_settings(chat_id)
        if key.startswith("role."):
            role=key.split(".",1)[1]; label=ROLE_SETTING_LABELS.get(role,role); prompt=f"Требуется ли включить роль {label}?"; cur=val
        elif key=="don_checks_commissar":
            prompt="Каждую ночь Дон проверяет, не 🕵🏻 Комиссар Каттани ли игрок. Требуется включить эту возможность?"; cur=val
        else:
            prompt=BOOL_DESCRIPTIONS.get(key,key); cur=val
        await settings_edit(callback.message, chat_id,f"{prompt}",yesno_keyboard(chat_id,key,cur,back))
    elif action in ("quorum","setquorum"):
        if action=="setquorum":
            cfg["confirmation_quorum"]=int(parts[2]);await save_chat_settings(chat_id)
        prompt={"ru":"Какая доля живых незаблокированных игроков должна участвовать в подтверждении казни? При недоборе кворума казнь отменяется.",
                "kk":"Дарға асуды растауға тірі, тосқауыл қойылмаған ойыншылардың қанша пайызы қатысуы керек? Кворум жиналмаса, дарға асу тоқтатылады.",
                "en":"What percentage of eligible living players must participate in execution confirmation? Without quorum, execution is cancelled."}.get(lang,"Choose the execution confirmation quorum.")
        await settings_edit(callback.message,chat_id,prompt,confirmation_quorum_keyboard(chat_id))
    elif action=="mafiacount":
        await settings_edit(callback.message, chat_id,f"Выберите количество мафии. «Авто» рассчитывает число по размеру игры.",mafia_count_keyboard(chat_id))
    elif action=="setmafia":
        cfg["mafia_count"]=int(parts[2]); await save_chat_settings(chat_id)
        await settings_edit(callback.message, chat_id,f"Выберите количество мафии.",mafia_count_keyboard(chat_id))
    elif action=="lang":
        await settings_edit(callback.message, chat_id,stx(lang,'choose_lang'),language_settings_keyboard(chat_id))
    elif action=="setlang":
        code=parts[2]
        if code not in dict(LANGUAGES): await localized_callback_answer(callback, "❌",show_alert=True); return
        cfg["language"]=code; await save_chat_settings(chat_id)
        await ensure_language_pack(code)
        await settings_edit(callback.message, chat_id,f"{stx(code,'choose_lang')}",language_settings_keyboard(chat_id))
    elif action=="roleorder":
        await settings_edit(callback.message, chat_id,f"Чем выше роль в списке, тем раньше она появится в партии. На малом составе выпадают только первые.\n\n⬆️/⬇️ — поменять роль местами с соседом.",role_order_keyboard(chat_id))
    elif action in ("rup","rdown"):
        role=parts[2]; order=cfg["role_order"]
        if role in order:
            i=order.index(role); j=i-1 if action=="rup" else i+1
            if 0<=j<len(order): order[i],order[j]=order[j],order[i]; await save_chat_settings(chat_id)
        await settings_edit(callback.message, chat_id,f"Чем выше роль в списке, тем раньше она появится в партии.\n\n⬆️/⬇️ — поменять роль местами с соседом.",role_order_keyboard(chat_id))
    elif action=="rreset":
        cfg["role_order"]=list(ROLE_SETTING_ORDER); await save_chat_settings(chat_id)
        await settings_edit(callback.message, chat_id,f"Порядок сброшен.",role_order_keyboard(chat_id))
    elif action=="nop":
        pass
    elif action=="exit":
        await save_chat_settings(chat_id)
        await settings_edit(callback.message, chat_id,stx(lang,"saved"),None)
    await localized_callback_answer(callback, )



# =========================================================
# WEEKLY TOP / CHAT CRYSTALS
# =========================================================

async def ensure_extra_tables():
    """Tables used by /top, /balance and /give.

    They are created automatically, so schema.sql does not need a manual edit.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS mafia_game_results (
                id BIGSERIAL PRIMARY KEY,
                chat_id BIGINT NOT NULL,
                user_id BIGINT NOT NULL,
                player_name TEXT NOT NULL,
                won BOOLEAN NOT NULL DEFAULT FALSE,
                played_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_mafia_game_results_chat_week
            ON mafia_game_results (chat_id, played_at DESC)
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS mafia_chat_economy (
                chat_id BIGINT PRIMARY KEY,
                diamonds BIGINT NOT NULL DEFAULT 0,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS mafia_next_game_alerts (
                chat_id BIGINT NOT NULL,
                user_id BIGINT NOT NULL,
                PRIMARY KEY (chat_id, user_id)
            )
        """)


async def get_chat_diamonds(chat_id):
    pool = await get_pool()
    async with pool.acquire() as conn:
        value = await conn.fetchval(
            "SELECT diamonds FROM mafia_chat_economy WHERE chat_id=$1",
            chat_id,
        )
    return int(value or 0)


async def add_chat_diamonds(chat_id, amount):
    amount = int(amount)
    pool = await get_pool()
    async with pool.acquire() as conn:
        value = await conn.fetchval("""
            INSERT INTO mafia_chat_economy(chat_id, diamonds, updated_at)
            VALUES($1, $2, NOW())
            ON CONFLICT(chat_id) DO UPDATE
            SET diamonds = mafia_chat_economy.diamonds + EXCLUDED.diamonds,
                updated_at = NOW()
            RETURNING diamonds
        """, chat_id, amount)
    return int(value or 0)


async def record_game_results(chat_id, game, winner_side):
    """Store one row per participant so /top can count weekly wins per group."""
    pool = await get_pool()
    rows = []
    for user_id, player in game["players"].items():
        role = player.get("role")
        if not role:
            continue
        rows.append((
            chat_id,
            user_id,
            player.get("name") or str(user_id),
            bool((winner_side and is_winning_role(role, winner_side)) or user_id in game.get("personal_winners", set())),
        ))
    if not rows:
        return
    async with pool.acquire() as conn:
        await conn.executemany("""
            INSERT INTO mafia_game_results(chat_id, user_id, player_name, won, played_at)
            VALUES($1, $2, $3, $4, NOW())
        """, rows)


async def weekly_top(chat_id, limit=10):
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT user_id,
                   (ARRAY_AGG(player_name ORDER BY played_at DESC))[1] AS player_name,
                   COUNT(*) FILTER (WHERE won) AS wins,
                   COUNT(*) AS games
            FROM mafia_game_results
            WHERE chat_id=$1
              AND played_at >= NOW() - INTERVAL '7 days'
            GROUP BY user_id
            HAVING COUNT(*) FILTER (WHERE won) > 0
            ORDER BY wins DESC, games ASC, player_name ASC
            LIMIT $2
        """, chat_id, int(limit))
    return rows


async def set_next_game_alert(chat_id, user_id, enabled):
    pool = await get_pool()
    async with pool.acquire() as conn:
        if enabled:
            await conn.execute("""
                INSERT INTO mafia_next_game_alerts(chat_id, user_id)
                VALUES($1, $2) ON CONFLICT DO NOTHING
            """, chat_id, user_id)
        else:
            await conn.execute("""
                DELETE FROM mafia_next_game_alerts WHERE chat_id=$1 AND user_id=$2
            """, chat_id, user_id)


def next_chat_link(chat_id, title, chat=None):
    username = getattr(chat, "username", None) if chat else None
    url = f"https://t.me/{username}" if username else (
        f"https://t.me/c/{str(chat_id)[4:]}/1" if str(chat_id).startswith("-100") else None
    )
    label = esc(title)
    return f'<a href="{url}">{label}</a>' if url else label


async def send_next_game_confirmation(user_id, chat_id, title, chat=None):
    label = next_chat_link(chat_id, title, chat)
    lang = get_lang(user_id)
    heading = {
        "ru": "Ждём оповещение о новой регистрации в чате",
        "kk": "Чаттағы жаңа тіркелу туралы хабарламаны күтеміз",
        "en": "Waiting for a new registration notification in",
    }.get(lang, "Waiting for a new registration notification in")
    await bot.send_message(user_id, f"{heading}\n{label}", parse_mode="HTML", disable_web_page_preview=True)


@dp.message(Command("next"))
async def next_game_command(message: Message):
    if message.chat.type not in ("group", "supergroup"):
        await localized_message_answer(message, "Используй /next в группе, о следующей игре которой хочешь узнать.")
        return
    uid = message.from_user.id
    get_user(uid, message.from_user.full_name)
    try:
        await send_next_game_confirmation(uid, message.chat.id, message.chat.title or "Mafia", message.chat)
    except Exception:
        await localized_message_answer(message, "❌ Сначала открой бота в личке и нажми /start, затем повтори /next в этой группе.")
        return
    await set_next_game_alert(message.chat.id, uid, True)
    await localized_message_answer(message, "📩 Сообщу тебе в личку, когда в этой группе откроется новая регистрация.")


async def notify_next_game_subscribers(chat_id, chat_title):
    game = games.get(chat_id)
    if not game or game.get("started") or game.get("phase") != "lobby":
        return
    token = game.setdefault("next_alert_token", os.urandom(6).hex())
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("SELECT user_id FROM mafia_next_game_alerts WHERE chat_id=$1", chat_id)
    try:
        chat = await bot.get_chat(chat_id)
    except Exception:
        chat = None
    label = next_chat_link(chat_id, chat_title, chat)
    lang = game_lang(game)
    text = {
        "kk": f"<b>Назар аударыңыз!</b>\n{label} чатында жаңа ойын басталып жатыр",
        "ru": f"<b>Внимание!</b>\nВ чате {label} начинается новая игра",
        "en": f"<b>Attention!</b>\nA new game is starting in {label}",
    }.get(lang, f"<b>Attention!</b>\nA new game is starting in {label}")
    join_label, cancel_label = {
        "kk": ("🤵🏻 Қосылу", "🚫 Болдырмау"),
        "ru": ("🤵🏻 Присоединиться", "🚫 Отмена"),
        "en": ("🤵🏻 Join", "🚫 Cancel"),
    }.get(lang, ("🤵🏻 Join", "🚫 Cancel"))
    builder = InlineKeyboardBuilder()
    builder.button(text=join_label, callback_data=f"next_join:{chat_id}:{token}")
    builder.button(text=cancel_label, callback_data=f"next_skip:{chat_id}:{token}")
    builder.adjust(2)
    for row in rows:
        uid = row["user_id"]
        if games.get(chat_id) is not game or game.get("started") or game.get("phase") != "lobby":
            break
        if await owner.is_banned(uid):
            continue
        try:
            await bot.send_message(uid, text, parse_mode="HTML", reply_markup=builder.as_markup(), disable_web_page_preview=True)
        except Exception as exc:
            print(f"[NEXT GAME ALERT] user={uid}: {exc!r}")
            # Keep the subscription when delivery fails.
            continue
        await set_next_game_alert(chat_id, uid, False)


@dp.callback_query(lambda c: c.data and (c.data.startswith("next_join:") or c.data.startswith("next_skip:")))
async def next_game_join_callback(callback: CallbackQuery):
    if not callback.message or callback.message.chat.type != "private":
        await callback.answer("Открой уведомление в личке.", show_alert=True)
        return
    try:
        action, raw_chat, token = callback.data.split(":")
        chat_id = int(raw_chat)
    except (ValueError, AttributeError):
        await callback.answer("Неверная кнопка", show_alert=True)
        return
    if action == "next_skip":
        await callback.answer()
        await callback.message.edit_reply_markup(reply_markup=None)
        return
    game = games.get(chat_id)
    def current():
        return (games.get(chat_id) is game and game is not None
                and not game.get("started") and game.get("phase") == "lobby"
                and game.get("next_alert_token") == token
                and (game.get("registration_deadline") or float("inf")) > time.time())
    if not current():
        await callback.answer("⏱ Регистрация в эту партию уже завершена.", show_alert=True)
        return
    uid = callback.from_user.id
    try:
        member = await bot.get_chat_member(chat_id, uid)
        status = getattr(member.status, "value", member.status)
        present = status in ("member", "administrator", "creator") or (status == "restricted" and getattr(member, "is_member", False))
    except Exception:
        present = False
    if not present:
        await callback.answer("Сначала вступи в эту группу, затем нажми «Присоединиться».", show_alert=True)
        return
    # Recheck after the Telegram request: registration can finish while awaiting it.
    if not current():
        await callback.answer("⏱ Регистрация в эту партию уже завершена.", show_alert=True)
        return
    if uid in game["players"]:
        await callback.answer("Ты уже присоединился к этой игре.", show_alert=True)
        return
    if len(game["players"]) >= MAX_PLAYERS:
        await callback.answer(f"В партии уже {MAX_PLAYERS} игроков.", show_alert=True)
        return
    until = leave_cooldowns.get((chat_id, uid), 0)
    if until > time.time():
        await callback.answer(f"После выхода подожди ещё {int(until-time.time())+1} сек.", show_alert=True)
        return
    get_user(uid, callback.from_user.full_name)
    game["players"][uid] = {
        "name": callback.from_user.full_name, "username": callback.from_user.username,
        "alive": True, "role": None, "ability_used": False,
        "shield_used": False, "documents_used": False, "self_heal_used": False,
    }
    await callback.answer({"kk": "✅ Ойынға қосылдың!", "ru": "✅ Ты присоединился!", "en": "✅ You joined!"}.get(game_lang(game), "✅ You joined!"))
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    remaining = max(0, int((game.get("registration_deadline") or time.time()) - time.time()))
    await update_registration_lobby(chat_id, game, remaining)
    await send_localized_message(uid, "✅ Ты зарегистрирован в партии. Жди начала игры — роль придёт сюда.")


@dp.callback_query(lambda c: c.data and c.data.startswith("next_alert:"))
async def next_game_alert_callback(callback: CallbackQuery):
    try:
        _, mode, chat_text = callback.data.split(":", 2)
        chat_id = int(chat_text)
    except (ValueError, AttributeError):
        await callback.answer("Invalid notification", show_alert=True)
        return
    if mode not in ("on", "off"):
        await callback.answer("Invalid notification", show_alert=True)
        return
    await set_next_game_alert(chat_id, callback.from_user.id, mode == "on")
    lang = get_lang(callback.from_user.id)
    answer = {
        "kk": "🔔 Хабарлама қосылды" if mode == "on" else "🔕 Хабарлама өшірілді",
        "ru": "🔔 Сообщу о следующей игре" if mode == "on" else "🔕 Уведомление отменено",
        "en": "🔔 Next-game alert enabled" if mode == "on" else "🔕 Alert disabled",
    }.get(lang, "🔔 Alert updated")
    await callback.answer(answer)
    if callback.message:
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass


def finished_game_keyboard(chat_id, user_id):
    lang = get_lang(user_id)
    b = InlineKeyboardBuilder()
    b.button(text={"kk": "🛒 Дүкен", "ru": "🛒 Магазин", "en": "🛒 Shop"}.get(lang, "🛒 Shop"), callback_data="menu:shop")
    b.button(text={"kk": "💵 Сатып алу", "ru": "Купить 💵", "en": "Buy 💵"}.get(lang, "Buy 💵"), callback_data="menu:buy_money")
    b.button(text={"kk": "💎 Сатып алу", "ru": "Купить 💎", "en": "Buy 💎"}.get(lang, "Buy 💎"), callback_data="menu:buy_diamond")
    b.button(text={"kk": "🔔 Келесі ойын туралы хабарлау", "ru": "🔔 Оповестить о новой игре", "en": "🔔 Notify me of next game"}.get(lang, "🔔 Next game"), callback_data=f"next_alert:on:{chat_id}")
    b.adjust(1, 2, 1)
    return b.as_markup()


# A Telegram message is not automatically invalidated when a phase changes.
# Track private prompts, and remove their inline buttons on phase completion.
PHASE_LATE_TEXT = {
    "kk": "⏱ Сен кешіктің. Бұл таңдау аяқталды.",
    "ru": "⏱ Ты опоздал(а). Время выбора истекло.",
    "en": "⏱ Too late. This selection has ended.",
}


def late_text(game):
    return PHASE_LATE_TEXT.get(game_lang(game), PHASE_LATE_TEXT["en"])


def track_phase_prompt(game, message, phase):
    if message is None:
        return
    game.setdefault("phase_prompts", []).append({
        "chat_id": message.chat.id, "message_id": message.message_id,
        "phase": phase, "round_id": game["round_id"],
        "text": message.text or "", "completed": False,
    })


def prompt_is_current(game, message, phase):
    if message is None:
        return False
    return any(
        not p["completed"] and p["phase"] == phase
        and p["round_id"] == game["round_id"]
        and p["chat_id"] == message.chat.id
        and p["message_id"] == message.message_id
        for p in game.get("phase_prompts", [])
    )


def update_phase_prompt_text(game, message, text):
    if not message:
        return
    for prompt in game.get("phase_prompts", []):
        if prompt["chat_id"] == message.chat.id and prompt["message_id"] == message.message_id:
            prompt["text"] = text


def complete_phase_prompt(game, message):
    if not message:
        return
    for prompt in game.get("phase_prompts", []):
        if prompt["chat_id"] == message.chat.id and prompt["message_id"] == message.message_id:
            prompt["completed"] = True


async def close_phase_prompts(game, phase=None):
    prompts = game.get("phase_prompts", [])
    targets = [p for p in prompts if not p["completed"] and (phase is None or p["phase"] == phase)]
    for p in targets:
        p["completed"] = True
    async def close(p):
        try:
            # Keep the question in the same bubble; replace buttons with text.
            old = p["text"]
            new = f"{old}\n\n{late_text(game)}" if old else late_text(game)
            await bot.edit_message_text(new, chat_id=p["chat_id"], message_id=p["message_id"], reply_markup=None)
        except Exception:
            try:
                await bot.edit_message_reply_markup(chat_id=p["chat_id"], message_id=p["message_id"], reply_markup=None)
            except Exception:
                pass
    await run_limited(targets, close)
    game["phase_prompts"] = [p for p in prompts if not p["completed"]]


async def reject_expired_choice(callback, game=None):
    if callback.message and callback.message.chat.type == "private":
        # Old buttons may outlive a game or a Render restart. Close on click.
        if callback.message.reply_markup:
            try:
                text = callback.message.text or ""
                lang = game_lang(game) if game else get_lang(callback.from_user.id)
                closed_text = PHASE_LATE_TEXT.get(lang, PHASE_LATE_TEXT["en"])
                if "⏱" not in text[-90:]:
                    text += "\n\n" + closed_text
                await callback.message.edit_text(text, reply_markup=None)
            except Exception:
                try:
                    await callback.message.edit_reply_markup(reply_markup=None)
                except Exception:
                    pass
    lang = game_lang(game) if game else get_lang(callback.from_user.id)
    msg = {
        "kk": "⏱ Бұл дауыс беру аяқталды",
        "ru": "⏱ Голосование или выбор уже завершены",
        "en": "⏱ This vote or selection has ended",
    }.get(lang, "⏱ Selection closed")
    await callback.answer(msg, show_alert=False)


# =========================================================
# GAME STATE
# =========================================================

def create_game_state(creator_id, chat_id=None):

    return {
        "creator_id": creator_id,
        "chat_id": chat_id,
        "settings": copy.deepcopy(get_chat_settings(chat_id)) if chat_id is not None else default_chat_settings(),
        "players": {},
        "started": False,
        "phase": "lobby",
        "day": 0,
        "started_at": None,
        "round_id": 0,
        "night_actions": {
            "mafia": {},
            "doctor": {},
            "detective": {},
            "sergeant": {},
            "maniac": {},
            "hooker": {},
            "lawyer": {},
            "journalist": {},
            "hobo": {},
            "bodyguard": {},
        },
        "detective_modes": {},
        "journalist_first": {},
        "hooked_day": set(),
        "pending_kamikaze": None,
        "personal_winners": set(),
        "execution_candidate": None,
        "execution_votes": {},
        "votes": {},
        "night_deaths": [],
        "night_death_sources": {},
        "journalist_reports": [],
        "lawyer_protect_target": None,
        "timer_task": None,
        "registration_deadline": None,
        "lobby_message_id": None,
    }


# =========================================================
# COMMON HELPERS
# =========================================================

def get_player_id(game, target):

    for player_id, player in game["players"].items():
        if player is target:
            return player_id
    return None


def alive_players(game):
    return [p for p in game["players"].values() if p["alive"]]


def alive_player_ids(game):
    return [pid for pid, p in game["players"].items() if p["alive"]]


def alive_by_role(game, role):
    return [
        p for p in game["players"].values()
        if p["alive"] and p["role"] == role
    ]


def alive_mafia(game):
    return [
        p for p in game["players"].values()
        if p["alive"] and is_mafia_role(p["role"])
    ]


def get_name(game, player_id):
    player = game["players"].get(player_id)
    if not player:
        return "Неизвестный игрок"
    return player["name"]


def short_name(name):
    if len(name) <= 30:
        return name
    return name[:27] + "..."


def esc(text):
    """Экранирует текст для безопасной вставки в HTML-сообщение."""
    return html_utils.escape(str(text), quote=False)


def mention(user_id, name):
    """Кликабельное имя игрока — открывает его Telegram-профиль по ID.
    Используется только в текстах, отправляемых с parse_mode='HTML'."""

    clean_name = str(name or "Игрок")
    if re.search(r"ZX(?:PLAYERNAME|HTML)TOKEN\d+ZX", clean_name):
        clean_name = f"Игрок {str(user_id)[-4:]}"
    return f'<a href="tg://user?id={user_id}">{esc(clean_name)}</a>'




def stable_player_label(game, player_id):
    """Actual Telegram display name, without a confusing ordinal or ID tail.

    Identical names are distinguished only when needed, using @username or
    the final digits of Telegram user ID as a last resort.
    """
    player = game["players"][player_id]
    name = " ".join(str(player.get("name") or "Игрок").split())
    if re.search(r"ZX(?:PLAYERNAME|HTML)TOKEN\d+ZX", name):
        name = f"Игрок {str(player_id)[-4:]}"
    # Avoid truncating names in the roster; Telegram button widths are limited.
    if len(name) > 48:
        name = name[:45] + "…"
    duplicates = sum(
        1 for p in game["players"].values()
        if " ".join(str(p.get("name") or "Игрок").split()) ==
           " ".join(str(player.get("name") or "Игрок").split())
    )
    if duplicates > 1:
        username = player.get("username")
        identifier = "@" + username if username else "·" + str(player_id)[-4:]
        name = f"{name} {identifier}"
    return name

# =========================================================
# SHARED RUNTIME HELPERS (restored from working v5 baseline)
# =========================================================

async def run_limited(items, worker, concurrency=7):
    sem=asyncio.Semaphore(concurrency)
    async def run(item):
        async with sem:return await worker(item)
    results=await asyncio.gather(*(run(item) for item in items),return_exceptions=True)
    errors=[result for result in results if isinstance(result,BaseException)]
    if errors:
        for error in errors:logging.getLogger("mafia.runtime").error("Parallel operation failed: %s",type(error).__name__)
        raise errors[0]
    return results


async def remove_message_later(chat_id, message_id, delay=7):
    await asyncio.sleep(delay)
    try:
        await bot.delete_message(chat_id, message_id)
    except Exception:
        pass


async def safe_edit_message(message, text=None, reply_markup=None, parse_mode=None):
    try:
        if text is not None and getattr(message, "chat", None) and message.chat.type in ("group", "supergroup"):
            text = await localize_for_chat(message.chat.id, text)
        if getattr(message, "ephemeral_message_id", None):
            if text is not None:
                await message.edit_ephemeral_text(
                    text=text, reply_markup=reply_markup, parse_mode=parse_mode
                )
            else:
                await message.edit_ephemeral_reply_markup(reply_markup=reply_markup)
            return
        if text is not None:
            await message.edit_text(
                text,
                reply_markup=reply_markup,
                parse_mode=parse_mode
            )
        else:
            await message.edit_reply_markup(reply_markup=reply_markup)
    except Exception:
        pass


async def cancel_timer(game):
    task = game.get("timer_task")
    if task:
        # Timer callbacks often transition into the next phase themselves.
        # Never cancel the coroutine that is currently executing that transition.
        if task is not asyncio.current_task() and not task.done():
            task.cancel()
        game["timer_task"] = None


def start_timer(game, coroutine):
    task = runtime.spawn(coroutine, game.get("chat_id"), "game timer")
    game["timer_task"] = task


def format_registration_time(seconds):
    seconds = max(0, int(seconds))
    minutes, secs = divmod(seconds, 60)
    if minutes and secs:
        return f"{minutes} мин. {secs} сек."
    if minutes:
        return f"{minutes} мин."
    return f"{secs} сек."


async def bot_game_admin_check(chat_id):
    """The game needs admin rights because it deletes/restricts messages and may pin lobby posts."""
    try:
        me = await bot.get_me()
        member = await bot.get_chat_member(chat_id, me.id)
        if member.status == "creator":
            return True, []
        if member.status != "administrator":
            return False, ["статус администратора"]
        missing = []
        if not bool(getattr(member, "can_delete_messages", False)):
            missing.append("удаление сообщений")
        if not bool(getattr(member, "can_restrict_members", False)):
            missing.append("блокировка/ограничение пользователей")
        if not bool(getattr(member, "can_pin_messages", False)):
            missing.append("закрепление сообщений")
        return not missing, missing
    except Exception:
        return False, ["права администратора"]


def admin_required_text(missing=None):
    details = ""
    if missing:
        details = "\n\nНе хватает: " + ", ".join(missing) + "."
    return (
        "⚠️ Для начала игры дай мне права администратора:\n"
        "☑️ удалять сообщения\n"
        "☑️ блокировать/ограничивать пользователей\n"
        "☑️ закреплять сообщения"
        + details
    )


async def update_registration_lobby(chat_id, game, remaining=None):
    """Refresh only the clean lobby card. Countdown notices are separate messages."""
    message_id = game.get("lobby_message_id")
    if not message_id:
        return
    text = lobby_text(game)
    if remaining is not None and not game.get("started"):
        text += f"\n\n⏳ До окончания регистрации {format_registration_time(remaining)}"
    try:
        text = await localize_game_text(game, text)
        await bot.edit_message_text(
            text=text,
            chat_id=chat_id,
            message_id=message_id,
            reply_markup=lobby_keyboard(game),
            parse_mode="HTML",
        )
    except Exception:
        pass


async def registration_timeout(chat_id, round_id):
    last_display = None
    next_notice_at = time.time() + 30
    try:
        while True:
            game = games.get(chat_id)
            if not game or game.get("started") or game.get("phase") != "lobby" or game.get("round_id") != round_id:
                return
            deadline = game.get("registration_deadline")
            if deadline is None:
                deadline = time.time() + int(game_cfg(game)["timings"].get("registration", 60))
                game["registration_deadline"] = deadline
            remaining = max(0, int(deadline - time.time()))
            if remaining <= 0:
                break
            display = remaining // 30
            if last_display is None or time.time() >= next_notice_at:
                async with runtime.lock(chat_id):
                    if games.get(chat_id) is not game or game.get("started") or game.get("phase") != "lobby":
                        return
                    await update_registration_lobby(chat_id, game, remaining)
                    if last_display is not None:
                        notice = await send_localized_message(
                            chat_id,
                            lobby_text(game) + f"\n\n⏳ До окончания регистрации {format_registration_time(remaining)}",
                            parse_mode="HTML",
                        )
                        game.setdefault("registration_notice_ids", []).append(notice.message_id)
                last_display = display
                next_notice_at = time.time() + 30
            await asyncio.sleep(1)
    except asyncio.CancelledError:
        return
    async with runtime.lock(chat_id):
        game = games.get(chat_id)
        if not game or game.get("started") or game.get("phase") != "lobby" or game.get("round_id") != round_id:
            return
        if len(game["players"]) < MIN_PLAYERS:
            await send_localized_message(chat_id, f"Недостаточно игроков для начала игры. Минимум {MIN_PLAYERS}.")
            await cleanup_registration_messages(chat_id, game)
            games.pop(chat_id, None)
            return
        ok, missing = await bot_game_admin_check(chat_id)
        if not ok:
            await send_localized_message(chat_id, admin_required_text(missing))
            game["registration_deadline"] = None
            return
        await start_real_game(chat_id)


async def cleanup_registration_messages(chat_id, game):
    ids = [game.pop("countdown_message_id", None), game.pop("lobby_message_id", None)]
    ids.extend(game.pop("registration_notice_ids", []))
    async def delete_one(mid):
        try:
            await bot.delete_message(chat_id, mid)
        except Exception:
            pass
    await run_limited([mid for mid in ids if mid], delete_one)


async def set_member_muted(chat_id, user_id, muted):
    game=games.get(chat_id)
    if game is None:
        return
    managed=game.setdefault("managed_permissions",{})
    if not muted:
        previous=managed.get(user_id,managed.get(str(user_id)))
        if previous is None:
            return
        await runtime.restore_permissions(chat_id,user_id,previous)
        managed.pop(user_id,None);managed.pop(str(user_id),None)
        await runtime.checkpoint(chat_id,game)
        return
    if user_id in managed or str(user_id) in managed:
        return
    member=await bot.get_chat_member(chat_id,user_id)
    status=getattr(member.status,"value",member.status)
    if status in ("administrator","creator","left","kicked"):
        return
    if status == "restricted":
        original={key:bool(getattr(member,key,False)) for key in ChatPermissions.model_fields}
        until=getattr(member,"until_date",None)
        until=int(until.timestamp()) if hasattr(until,"timestamp") else int(until or 0)
    else:
        chat=await bot.get_chat(chat_id)
        if not chat.permissions:
            raise RuntimeError("Не удалось прочитать исходные права группы")
        original=chat.permissions.model_dump(exclude_none=True);until=0
    managed[user_id]={"permissions":original,"until_date":until}
    # Write-ahead journal: recovery remains possible even if the process dies after restrict.
    await runtime.checkpoint(chat_id,game)
    await bot.restrict_chat_member(chat_id,user_id,permissions=ChatPermissions(can_send_messages=False),use_independent_chat_permissions=True)


async def apply_night_mutes(chat_id, game):
    cfg = game_cfg(game)
    ids = set()
    if cfg.get("mute_sleeping"):
        ids.update(alive_player_ids(game))
    if cfg.get("mute_dead"):
        ids.update(pid for pid, p in game["players"].items() if not p.get("alive"))
    await run_limited(ids, lambda pid: set_member_muted(chat_id, pid, True))


async def clear_day_mutes(chat_id, game):
    cfg = game_cfg(game)
    if cfg.get("mute_sleeping"):
        ids = [pid for pid,p in game["players"].items() if p.get("alive") and pid not in game.get("hooked_day", set())]
        await run_limited(ids, lambda pid: set_member_muted(chat_id, pid, False))


async def clear_expired_hooker_block(chat_id, game):
    """The previous Hooker effect ends when the next night begins."""
    for pid in list(game.get("hooked_day", set())):
        player = game["players"].get(pid)
        if player and player.get("alive"):
            await set_member_muted(chat_id, pid, False)
    game["hooked_day"] = set()


# =========================================================
# LOBBY KEYBOARD
# =========================================================

def lobby_keyboard(game=None):
    """True Mafia-style lobby: one clean Join button, nothing else."""
    builder = InlineKeyboardBuilder()
    lang = game_lang(game) if game else "ru"
    if game and BOT_USERNAME and game.get("chat_id") is not None:
        builder.button(
            text=ui_label(lang, "🤵🏻 Присоединиться"),
            url=f"https://t.me/{BOT_USERNAME}?start=join_{game['chat_id']}"
        )
    else:
        builder.button(
            text=ui_label(lang, "🤵🏻 Присоединиться"),
            callback_data="join_game"
        )
    builder.adjust(1)
    return builder.as_markup()


def _player_count_ru(count: int) -> str:
    if count % 10 == 1 and count % 100 != 11:
        return "игрок"
    if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        return "игрока"
    return "игроков"


def lobby_text(game):
    """Compact registration card matching the reference True Mafia layout."""
    players = game["players"]
    lang = game_lang(game)
    count = len(players)

    # Base text is written per supported primary language so the lobby stays natural
    # instead of producing the old stacked list / "Итого" block. Other languages
    # are translated by the existing localization layer.
    if lang == "kk":
        title = "🤵🏻 <b>Ойынға тіркелу ашық</b>"
        registered = "<b>Тіркелгендер:</b>"
        total = f"Қазір {count} ойыншы тіркелді."
    elif lang == "en":
        title = "🤵🏻 <b>Registration is open</b>"
        registered = "<b>Registered:</b>"
        total = f"{count} player{'s' if count != 1 else ''} registered so far."
    else:
        title = "🤵🏻 <b>Регистрация открыта</b>"
        registered = "<b>Зарегистрировались:</b>"
        total = f"Пока зарегистрировано {count} {_player_count_ru(count)}."

    names = ", ".join(
        mention(player_id, stable_player_label(game, player_id))
        for player_id, player in players.items()
    )

    if names:
        return f"{title}\n\n{registered}\n{names}\n\n{total}"
    return f"{title}\n\n{registered}\n\n{total}"


# =========================================================
# START
# =========================================================

@dp.message(Command("start"))
async def start(message: Message):

    user_id = message.from_user.id
    get_user(user_id, message.from_user.full_name)

    if message.chat.type in ["group", "supergroup"]:
        chat_id = message.chat.id
        game = games.get(chat_id)
        if game and not game.get("started"):
            ok, missing = await bot_game_admin_check(chat_id)
            if not ok:
                await localized_message_answer(message, admin_required_text(missing))
                return
            cfg = game_cfg(game)
            if cfg.get("admin_only_start", True) and not await is_group_admin(chat_id, message.from_user.id):
                await localized_message_answer(message, "❌ Только администратор может начать игру.")
                return
            if len(game["players"]) < MIN_PLAYERS:
                await localized_message_answer(message, f"❌ Нужно минимум {MIN_PLAYERS} игрока.")
                return
            # start_real_game sends the single persistent True Mafia-style card.
            await start_real_game(chat_id)
            return
        await localized_message_answer(message, 
            "🎭 МАФИЯ\n\n"
            "Используй /game, чтобы создать игру в этой группе.\n\n"
            "После начала игры все личные действия будут приходить в личные сообщения."
        )
        return

    payload = (message.text or "").split(maxsplit=1)
    payload = payload[1] if len(payload) == 2 else ""
    if payload == "buy_diamond":
        await message.answer(t(user_id, "diamond_menu_title") + "\n\n" + t(user_id, "diamond_menu_subtitle"), reply_markup=diamond_keyboard(user_id))
        return
    if payload.startswith("contribute_"):
        try:
            await admin_ui.contribute(sys.modules[__name__], message, int(payload[len("contribute_"):]))
        except (ValueError, TypeError, admin_ui.TelegramBadRequest, admin_ui.TelegramForbiddenError):
            await message.answer("❌ Неверная ссылка группы или бот больше не имеет к ней доступа.")
        return

    # Deep-link from the group lobby: https://t.me/<bot>?start=join_<chat_id>
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) == 2 and parts[1].startswith("join_"):
        try:
            target_chat_id = int(parts[1][5:])
        except ValueError:
            target_chat_id = None

        game = games.get(target_chat_id) if target_chat_id is not None else None
        if not game or game.get("started") or game.get("phase") != "lobby":
            await localized_message_answer(message, "❌ Регистрация в эту игру уже завершена.")
            return
        if user_id in game["players"]:
            await localized_message_answer(message, "Ты уже присоединился к этой игре.")
            return
        if len(game["players"]) >= MAX_PLAYERS:
            await localized_message_answer(message, f"❌ В одной игре максимум {MAX_PLAYERS} игроков.")
            return

        until = leave_cooldowns.get((target_chat_id, user_id), 0)
        if until > time.time():
            left = int(until - time.time())
            await localized_message_answer(message, f"⏳ После досрочного выхода нужно подождать ещё {left} сек.")
            return

        game["players"][user_id] = {
            "name": message.from_user.full_name,
            "username": message.from_user.username,
            "alive": True,
            "role": None,
            "ability_used": False,
            "shield_used": False,
            "documents_used": False,
            "self_heal_used": False,
        }
        try:
            chat = await bot.get_chat(target_chat_id)
            chat_title = chat.title or "этой группе"
        except Exception:
            chat_title = "этой группе"

        remaining = max(0, int((game.get("registration_deadline") or time.time()) - time.time()))
        try:
            await update_registration_lobby(target_chat_id, game, remaining)
        except Exception:
            pass

        await localized_message_answer(message, 
            f"Ты присоединился к игре в <b>{esc(chat_title)}</b> и 🤵🏻 <b>{esc(BOT_DISPLAY_NAME)}</b>",
            parse_mode="HTML",
        )
        return

    await localized_message_answer(message, 
        t(user_id, "greeting"),
        reply_markup=main_menu_keyboard(user_id),
    )


@dp.message(Command("profile"))
async def profile_command(message: Message):

    user_id = message.from_user.id
    get_user(user_id, message.from_user.full_name)

    await localized_message_answer(message, 
        profile_text(user_id),
        reply_markup=profile_keyboard(user_id),
        parse_mode="HTML",
    )


@dp.message(Command("shop"))
async def shop_command(message: Message):

    user_id = message.from_user.id
    get_user(user_id, message.from_user.full_name)

    await localized_message_answer(message, 
        shop_text(user_id),
        reply_markup=shop_keyboard(user_id),
    )


# =========================================================
# CREATE GAME
# =========================================================

async def create_game(message: Message):

    if message.chat.type not in ["group", "supergroup"]:
        await localized_message_answer(message, "❌ Создать игру можно только в группе.")
        return

    chat_id = message.chat.id
    if not await owner.rental_active(chat_id):
        await admin_ui.rental_card(sys.modules[__name__], chat_id)
        return

    if chat_id in games:
        if games[chat_id].get("phase")=="aborted":
            await localized_message_answer(message,"⚠️ Предыдущая партия отменена. Ещё выполняется восстановление прав участников; повтори /game позже.")
            return
        await localized_message_answer(message, "❌ В этой группе уже есть активная игра.")
        return

    ok, missing = await bot_game_admin_check(chat_id)
    if not ok:
        await localized_message_answer(message, admin_required_text(missing))
        return

    get_user(message.from_user.id, message.from_user.full_name)
    cfg = get_chat_settings(chat_id)
    if cfg.get("admin_only_start", True) and not await is_group_admin(chat_id, message.from_user.id):
        await localized_message_answer(message, "❌ В этой группе запуск новой игры разрешён только администраторам.")
        return

    games[chat_id] = create_game_state(message.from_user.id, chat_id)
    game = games[chat_id]
    game["round_id"] += 1

    registration_seconds = int(cfg["timings"].get("registration", 60))
    game["registration_deadline"] = time.time() + registration_seconds
    sent = await localized_message_answer(message, 
        lobby_text(game),
        reply_markup=lobby_keyboard(game),
        parse_mode="HTML"
    )
    game["lobby_message_id"] = sent.message_id
    if cfg.get("pin_registration"):
        try:
            await bot.pin_chat_message(chat_id, sent.message_id, disable_notification=True)
        except Exception:
            pass
    start_timer(game, registration_timeout(chat_id, game["round_id"]))
    runtime.spawn(notify_next_game_subscribers(chat_id, message.chat.title or "Mafia"), label="next-game notifications")


# =========================================================
# JOIN
# =========================================================

@dp.callback_query(lambda c: c.data == "join_game")
async def join_game(callback: CallbackQuery):

    chat_id = callback.message.chat.id

    if chat_id not in games:
        await localized_callback_answer(callback, "❌ Игра больше не существует.", show_alert=True)
        return

    game = games[chat_id]

    if game["started"]:
        await localized_callback_answer(callback, "❌ Игра уже началась.", show_alert=True)
        return

    user_id = callback.from_user.id
    get_user(user_id, callback.from_user.full_name)

    until = leave_cooldowns.get((chat_id, user_id), 0)
    if until > time.time():
        left = int(until - time.time())
        await localized_callback_answer(callback, f"⏳ После досрочного выхода нужно подождать ещё {left} сек.", show_alert=True)
        return

    if user_id in game["players"]:
        await localized_callback_answer(callback, "Ты уже участвуешь.", show_alert=True)
        return

    if len(game["players"]) >= MAX_PLAYERS:
        await localized_callback_answer(callback, f"❌ В одной игре максимум {MAX_PLAYERS} игроков.", show_alert=True)
        return

    game["players"][user_id] = {
        "name": callback.from_user.full_name,
        "username": callback.from_user.username,
        "alive": True,
        "role": None,
        "ability_used": False,
        "shield_used": False,
        "documents_used": False,
        "self_heal_used": False,
    }

    await fast_ack(callback, "Ты присоединился")
    await safe_edit_message(
        callback.message,
        lobby_text(game),
        lobby_keyboard(game),
        parse_mode="HTML"
    )
    try:
        chat = await bot.get_chat(chat_id)
        chat_title = chat.title or "этой группе"
        await send_localized_message(
            user_id,
            f"Ты присоединился к игре в <b>{esc(chat_title)}</b> и 🤵🏻 <b>{esc(BOT_DISPLAY_NAME)}</b>",
            parse_mode="HTML",
        )
    except Exception:
        # Telegram does not let a bot initiate a private chat before the user has opened it.
        pass

    await localized_callback_answer(callback, "✅ Ты присоединился!")


# =========================================================
# LEAVE
# =========================================================

@dp.callback_query(lambda c: c.data == "leave_game")
async def leave_game(callback: CallbackQuery):

    chat_id = callback.message.chat.id

    if chat_id not in games:
        await localized_callback_answer(callback, "❌ Игра не существует.", show_alert=True)
        return

    game = games[chat_id]

    if game["started"]:
        await localized_callback_answer(callback, "❌ Игра уже началась.", show_alert=True)
        return

    user_id = callback.from_user.id

    if user_id not in game["players"]:
        await localized_callback_answer(callback, "Ты не участвуешь.", show_alert=True)
        return

    was_creator = (user_id == game["creator_id"])
    # TrueMafia: leaving during registration is never punished.
    del game["players"][user_id]

    if was_creator:
        if game["players"]:
            game["creator_id"] = next(iter(game["players"]))
        else:
            del games[chat_id]
            await safe_edit_message(
                callback.message,
                "🎭 Лобби закрыто.\n\nВсе игроки вышли из игры."
            )
            await localized_callback_answer(callback, "🚪 Игра закрыта.")
            return

    await fast_ack(callback, "Ты присоединился")
    await safe_edit_message(
        callback.message,
        lobby_text(game),
        lobby_keyboard(game),
        parse_mode="HTML"
    )
    await localized_callback_answer(callback, "🚪 Ты вышел из игры.")


# =========================================================
# REFRESH LOBBY
# =========================================================

@dp.callback_query(lambda c: c.data == "refresh_lobby")
async def refresh_lobby(callback: CallbackQuery):

    chat_id = callback.message.chat.id

    if chat_id not in games:
        await localized_callback_answer(callback, "❌ Игра не существует.", show_alert=True)
        return

    game = games[chat_id]

    if game["started"]:
        await localized_callback_answer(callback, "Игра уже началась.")
        return

    await fast_ack(callback, "Ты присоединился")
    await safe_edit_message(
        callback.message,
        lobby_text(game),
        lobby_keyboard(game),
        parse_mode="HTML"
    )
    await localized_callback_answer(callback, "🔄 Обновлено.")


# =========================================================
# CANCEL GAME
# =========================================================

@dp.callback_query(lambda c: c.data == "cancel_game")
async def cancel_game(callback: CallbackQuery):

    chat_id = callback.message.chat.id

    if chat_id not in games:
        await localized_callback_answer(callback, "❌ Игра не существует.", show_alert=True)
        return

    game = games[chat_id]

    can_cancel = owner.owner_only_id(callback.from_user.id) or callback.from_user.id == game["creator_id"]
    if game_cfg(game).get("moderator_features", True):
        can_cancel = can_cancel or await is_group_admin(chat_id, callback.from_user.id)
    if not can_cancel:
        await localized_callback_answer(callback, "❌ Отменить игру может создатель или администратор.", show_alert=True)
        return

    if game.get("started") or callback.message.message_id != game.get("lobby_message_id"):
        await localized_callback_answer(callback, "❌ Эта кнопка регистрации устарела.", show_alert=True)
        return
    await localized_callback_answer(callback, "Игра отменена.")
    await cancel_group_game(chat_id)


# =========================================================
# START GAME
# =========================================================

@dp.callback_query(lambda c: c.data == "start_game")
async def start_game(callback: CallbackQuery):

    chat_id = callback.message.chat.id

    if chat_id not in games:
        await localized_callback_answer(callback, "❌ Игра не найдена.", show_alert=True)
        return

    game = games[chat_id]

    ok, missing = await bot_game_admin_check(chat_id)
    if not ok:
        await localized_callback_answer(callback, "❌ Сначала выдай боту права администратора.", show_alert=True)
        await send_localized_message(chat_id, admin_required_text(missing))
        return

    cfg = game_cfg(game)
    if cfg.get("admin_only_start", True):
        if not await is_group_admin(chat_id, callback.from_user.id):
            await localized_callback_answer(callback, "❌ Только администратор может начать игру.", show_alert=True)
            return
    elif callback.from_user.id not in game["players"]:
        await localized_callback_answer(callback, "❌ Сначала войди в игру.", show_alert=True)
        return

    if len(game["players"]) < MIN_PLAYERS:
        await localized_callback_answer(callback, f"❌ Нужно минимум {MIN_PLAYERS} игрока.", show_alert=True)
        return

    if game["started"]:
        await localized_callback_answer(callback, "❌ Игра уже началась.", show_alert=True)
        return

    await localized_callback_answer(callback, "🎭 Игра начинается...")
    await start_real_game(chat_id)


# =========================================================
# ROLES DISTRIBUTION
# =========================================================

def _auto_mafia_count(count):
    """Balanced bands requested for this bot: roughly one mafia per 3-4 players."""
    if count <= 6:
        return 1
    if count <= 8:
        return 2
    if count <= 11:
        return 3
    if count <= 14:
        return 4
    if count <= 17:
        return 5
    return 6


def get_roles(count, cfg=None):
    cfg = cfg or default_chat_settings()
    configured = int(cfg.get("mafia_count", 0) or 0)
    mafia_count = configured if configured > 0 else _auto_mafia_count(count)
    # Never let mafia start at parity or above.
    mafia_count = min(mafia_count, max(1, (count - 1) // 2))
    non_mafia_count = count - mafia_count

    roles = [ROLE_DON] + [ROLE_MAFIA] * (mafia_count - 1)

    enabled = cfg.get("enabled_roles", {})
    configured_order = cfg.get("role_order") or ROLE_SETTING_ORDER
    ordered = [
        r for r in list(dict.fromkeys(configured_order + ROLE_SETTING_ORDER))
        if r in ROLE_SETTING_ORDER and enabled.get(r, True)
    ]

    # True Mafia-style progression: 4 players -> 1 special role, then +1 every 2 players.
    # 4/5:1, 6/7:2, ... 18/19:8, 20:9. Remaining non-mafia are Townies.
    special_slots = max(0, min(len(ordered), (count - 2) // 2))
    selected = ordered[:special_slots]

    # True Mafia introduced Kamikaze as an extra Town replacement from 8 players.
    if count >= 8 and enabled.get(ROLE_KAMIKAZE, True) and ROLE_KAMIKAZE not in selected:
        selected.append(ROLE_KAMIKAZE)

    # Optional extras. Exact TrueMafia appearance thresholds are not publicly
    # verified; these are explicit project defaults, not claimed official rules.
    for extra, minimum in ((ROLE_LUCKY, 10), (ROLE_BODYGUARD, 12), (ROLE_MAYOR, 20)):
        if count >= minimum and enabled.get(extra, False) and extra not in selected:
            selected.append(extra)

    # Preserve at least one regular townsperson whenever possible.
    selected = selected[:max(0, non_mafia_count - 1)]
    roles += selected
    roles += [ROLE_TOWNIE] * (non_mafia_count - len(selected))
    return roles


ROLE_DESCRIPTIONS_RU = {
    ROLE_TOWNIE: "Твоя задача вычислить мафию и на городском собрании линчевать виновных.",
    ROLE_DON: "Ты руководишь мафией и выбираешь жертву вместе с семьёй. Твой голос считается за два, а при равенстве голосов твой выбор решающий.",
    ROLE_MAFIA: "Твоя задача подчиняться Дону и убивать всех, кто стоит на твоём пути. Однажды ты тоже сможешь стать Доном.",
    ROLE_DETECTIVE: "Главный городской защитник и гроза мафии...",
    ROLE_SERGEANT: "Помощник комиссара Каттани. Он будет информировать тебя о своих действиях и держать в курсе событий. Если комиссар погибнет - ты займёшь его место.",
    ROLE_DOCTOR: "Тебе решать кого спасти этой ночью...",
    ROLE_MANIAC: "Все вокруг должны умереть, кроме тебя, конечно :)",
    ROLE_HOOKER: "Тебе нужно выжить в этом суровом мире. Используй свои навыки, чтобы обезвредить любого персонажа на одни сутки :)",
    ROLE_LAWYER: "Ты играешь на стороне мафии. Защищай выбранного игрока от проверки Комиссара.",
    ROLE_SUICIDE: "Твоя цель - добиться того, чтобы город линчевал тебя на дневном голосовании.",
    ROLE_HOBO: "Ночью наблюдай за выбранным игроком и узнавай, кто приходил к нему.",
    ROLE_LUCKY: "Твоя задача вычислить мафию и на городском собрании линчевать засранцев. Если повезёт, при покушении ты останешься жив.",
    ROLE_KAMIKAZE: "Если тебя повесят днём, выбери одного игрока, которого заберёшь с собой. Если тебя убьют выстрелом ночью, ты автоматически заберёшь с собой стрелявшего.",
    ROLE_JOURNALIST: "Ночью сравнивай двух игроков и узнавай, играют ли они на одной стороне.",
    ROLE_BODYGUARD: "Ночью защищай выбранного игрока. Если на него нападут, ты примешь удар на себя.",
    ROLE_MAYOR: "На дневном голосовании твой голос считается за два."
}

ROLE_DESCRIPTIONS_EN = {
    ROLE_DON: (
        "You are the Don of the mafia.\n\n"
        "Each night choose a victim together with the rest of the mafia.\n\n"
        "Your vote counts as two; if the weighted vote is tied, your choice breaks the tie."
    ),
    ROLE_MAFIA: (
        "You are part of the mafia team.\n\n"
        "Each night choose a player to eliminate together with the other mafia members.\n\n"
        "Goal: wipe out the townsfolk."
    ),
    ROLE_DETECTIVE: (
        "Each night investigate one player.\n\n"
        "Each night choose either to investigate one player and learn their role, or shoot one player."
    ),
    ROLE_SERGEANT: (
        "You are Commissioner Cattani’s assistant.\n\n"
        "You receive every result from the Commissioner, and if the Commissioner dies, you are promoted and become the new Commissioner."
    ),
    ROLE_DOCTOR: (
        "Each night choose a player to heal.\n\n"
        "If that player is attacked, they survive. You may heal yourself only once per game."
    ),
    ROLE_MANIAC: (
        "You are the Maniac.\n\n"
        "Each night, independently of the mafia, choose a victim.\n\n"
        "Goal: be the last one left alive."
    ),
    ROLE_HOOKER: (
        "Each night choose a player to distract.\n\n"
        "If you survive the night, the chosen player cannot act that night or during the entire next day, including voting."
    ),
    ROLE_LAWYER: (
        "Each night choose a client. You play for the mafia side but do not know who the mafia members are.\n\n"
        "If the Commissioner checks your client, the client appears innocent."
    ),
    ROLE_SUICIDE: (
        "You have no night actions.\n\n"
        "Your goal is to get voted out during the day. If that happens, you win."
    ),
    ROLE_HOBO: (
        "Each night choose a player to watch.\n\n"
        "You learn the names of everyone who actually visited that player, but not their roles."
    ),
    ROLE_LUCKY: (
        "You are a lucky townsfolk.\n\n"
        "Whenever someone attempts to kill you, you have a chance to survive."
    ),
    ROLE_KAMIKAZE: (
        "If you are executed by daytime vote, choose one player to take with you. If you are shot at night, you automatically take the shooter with you."
    ),
    ROLE_JOURNALIST: (
        "Each night choose two living players.\n\n"
        "You learn only whether they are on the same side or different sides; their roles stay secret."
    ),
    ROLE_BODYGUARD: (
        "Each night choose a player to guard. If they are attacked, you take the hit instead."
    ),
    ROLE_MAYOR: (
        "You are the Mayor. During daytime voting your vote counts as two."
    ),
}

ROLE_DESCRIPTIONS_KK = {
    ROLE_DON: (
        "Сен — мафияның Донсың.\n\n"
        "Әр түні басқа мафия мүшелерімен бірге құрбан таңда.\n\n"
        "Сенің дауысың екі дауысқа тең. Дауыстар саны тең болса, сенің таңдауың шешуші болады."
    ),
    ROLE_MAFIA: (
        "Сен мафия командасындасың.\n\n"
        "Әр түні басқа мафиозилермен бірге өлтіретін ойыншыны таңда.\n\n"
        "Мақсат: бейбіт тұрғындарды құрту."
    ),
    ROLE_DETECTIVE: (
        "Әр түні бір ойыншыны тексер.\n\n"
        "Әр түні таңда: бір ойыншыны тексеріп рөлін біл немесе бір ойыншыға оқ ат."
    ),
    ROLE_SERGEANT: (
        "Сен — Комиссар Каттанидің көмекшісісің.\n\n"
        "Комиссардың барлық тексеру нәтижелерін біліп отырасың. Комиссар қаза тапса, қызметің жоғарылап, жаңа Комиссар боласың."
    ),
    ROLE_DOCTOR: (
        "Әр түні емдеу үшін ойыншыны таңда.\n\n"
        "Егер сол ойыншыға шабуыл жасалса — ол аман қалады. Өзіңді ойын бойы тек бір рет емдей аласың."
    ),
    ROLE_MANIAC: (
        "Сен маньяксың.\n\n"
        "Әр түні мафиядан тәуелсіз түрде құрбан таңда.\n\n"
        "Мақсат: ойында жалғыз тірі қалу."
    ),
    ROLE_HOOKER: (
        "Әр түні ойыншыны алаңдату үшін таңда.\n\n"
        "Егер өзің түннен аман шықсаң, таңдаған ойыншы түнде де, келесі күн бойы да әрекет ете алмайды және дауыс бермейді."
    ),
    ROLE_LAWYER: (
        "Әр түні бір ойыншыны қорға. Сен мафия жағындасың, бірақ мафия мүшелерін білмейсің.\n\n"
        "Комиссар сенің қорғауыңдағы ойыншыны тексерсе, оны бейбіт тұрғын деп көреді."
    ),
    ROLE_SUICIDE: (
        "Сенде түнгі әрекеттер жоқ.\n\n"
        "Мақсатың — күндіз дауыс беру арқылы ойыннан шығарылу. Егер солай болса — жеңесің."
    ),
    ROLE_HOBO: (
        "Әр түні бақылау үшін бір ойыншыны таңда.\n\n"
        "Сол ойыншыға түнде кімдер шынымен келгенін көресің, бірақ олардың рөлдерін білмейсің."
    ),
    ROLE_LUCKY: (
        "Сен жолы болғыш бейбіт тұрғынсың.\n\n"
        "Саған қастандық жасалған сайын аман қалу мүмкіндігің бар."
    ),
    ROLE_KAMIKAZE: (
        "Күндіз дарға асылсаң, өзіңмен бірге бір ойыншыны таңдап аласың. Түнде оққа ұшсаң, атқан адам автоматты түрде сенімен бірге өледі."
    ),
    ROLE_JOURNALIST: (
        "Әр түні екі тірі ойыншыны таңда.\n\n"
        "Олардың бір командада немесе әртүрлі жақта екенін ғана білесің. Нақты рөлдері құпия қалады."
    ),
    ROLE_BODYGUARD: (
        "Жұмыс қарапайым: клиент пен оқтың арасында тұру. Ақысы аз, бірақ адал. Әр түні бір ойыншыны қорға; оған оқ атылса, оның орнына өзің қаза табасың."
    ),
    ROLE_MAYOR: (
        "Сен — Мэрсің. Күндізгі дауыс беруде сенің дауысың екі дауыс болып есептеледі."
    ),
}

ROLE_DESCRIPTIONS_BY_LANG = {
    "ru": ROLE_DESCRIPTIONS_RU,
    "en": ROLE_DESCRIPTIONS_EN,
    "kk": ROLE_DESCRIPTIONS_KK,
}

ROLE_DESCRIPTION_DEFAULT = {
    "ru": (
        "У тебя нет особых действий.\n\n"
        "Ищи мафию во время обсуждения и голосования."
    ),
    "en": (
        "You have no special actions.\n\n"
        "Look for the mafia during discussion and voting."
    ),
    "kk": (
        "Сенде арнайы әрекеттер жоқ.\n\n"
        "Мафияны талқылау мен дауыс беру кезінде тап."
    ),
}

ROLE_NAMES_EN = {
    ROLE_TOWNIE: "👨🏼 Townsfolk",
    ROLE_DON: "🤵🏻 Don",
    ROLE_MAFIA: "🤵🏼 Mafia",
    ROLE_DETECTIVE: "🕵🏻 Commissioner Cattani",
    ROLE_SERGEANT: "👮🏼‍♂️ Sergeant",
    ROLE_DOCTOR: "👨🏼‍⚕️ Doctor",
    ROLE_MANIAC: "🔪 Maniac",
    ROLE_HOOKER: "💃 Escort",
    ROLE_LAWYER: "👨🏼‍💼 Lawyer",
    ROLE_SUICIDE: "🤦🏼‍♂️ Suicidal",
    ROLE_HOBO: "🧙🏼‍♂️ Hobo",
    ROLE_LUCKY: "🤞 Lucky One",
    ROLE_KAMIKAZE: "💣 Kamikaze",
    ROLE_JOURNALIST: "📰 Journalist",
    ROLE_BODYGUARD: "🛡 Bodyguard",
    ROLE_MAYOR: "🏛 Mayor",
}

ROLE_NAMES_KK = {
    ROLE_TOWNIE: "👨🏼 Бейбіт тұрғын",
    ROLE_DON: "🤵🏻 Дон",
    ROLE_MAFIA: "🤵🏼 Мафия",
    ROLE_DETECTIVE: "🕵🏻 Комиссар Каттани",
    ROLE_SERGEANT: "👮🏼‍♂️ Сержант",
    ROLE_DOCTOR: "👨🏼‍⚕️ Дәрігер",
    ROLE_MANIAC: "🔪 Маньяк",
    ROLE_HOOKER: "💃 Көңілдес",
    ROLE_LAWYER: "👨🏼‍💼 Қорғаушы",
    ROLE_SUICIDE: "🤦🏼‍♂️ Суицид",
    ROLE_HOBO: "🧙🏼‍♂️ Бомж",
    ROLE_LUCKY: "🤞 Жолы болғыш",
    ROLE_KAMIKAZE: "💣 Камикадзе",
    ROLE_JOURNALIST: "📰 Журналист",
    ROLE_BODYGUARD: "🛡 Оққағар",
    ROLE_MAYOR: "🏛 Мэр",
}

ROLE_NAMES_BY_LANG = {
    "ru": ROLE_NAMES,
    "en": ROLE_NAMES_EN,
    "kk": ROLE_NAMES_KK,
}


def role_name(role, lang="ru"):
    """Локализованное название роли (для персональных сообщений и
    раздела «Роли» в меню)."""

    names = ROLE_NAMES_BY_LANG.get(lang, ROLE_NAMES_BY_LANG["ru"])

    return names.get(role, ROLE_NAMES.get(role, role))


def role_description(role, lang="ru"):
    """Локализованное описание роли. По умолчанию — русский (используется
    в старом коде и внутриигровых сообщениях в общем чате)."""

    texts = ROLE_DESCRIPTIONS_BY_LANG.get(lang, ROLE_DESCRIPTIONS_RU)

    return texts.get(
        role,
        ROLE_DESCRIPTION_DEFAULT.get(lang, ROLE_DESCRIPTION_DEFAULT["ru"])
    )


# =========================================================
# ЭКОНОМИКА / ПРОФИЛЬ ИГРОКА
# =========================================================

users = {}


_saved_users = {}


async def load_users_from_db():
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT telegram_id, name, money, diamonds, protection,
                   documents, active_role, language
            FROM users
            """
        )

    users.clear()
    for row in rows:
        users[row["telegram_id"]] = {
            "name": row["name"],
            "money": row["money"],
            "diamonds": row["diamonds"],
            "protection": row["protection"],
            "documents": row["documents"],
            "active_role": int(row["active_role"] or 0),
            "language": row["language"],
        }

    _saved_users.clear()
    _saved_users.update(copy.deepcopy(users))
    print(f"✅ Загружено пользователей из PostgreSQL: {len(users)}")


_WALLET_FIELDS = ("money","diamonds","protection","documents","active_role")


async def _persist_user(conn,uid,user):
    baseline=_saved_users.get(uid,user)
    values=[int(user.get(key,0)) for key in _WALLET_FIELDS]
    deltas=[value-int(baseline.get(key,0)) for key,value in zip(_WALLET_FIELDS,values)]
    if any(value<0 or value>2147483647 for value in values):
        raise ValueError("Некорректный баланс пользователя")
    row=await conn.fetchrow("""INSERT INTO users(telegram_id,name,money,diamonds,protection,documents,active_role,language)
      VALUES($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT(telegram_id) DO UPDATE SET
      name=EXCLUDED.name,money=users.money+$9,diamonds=users.diamonds+$10,
      protection=users.protection+$11,documents=users.documents+$12,
      active_role=((COALESCE(NULLIF(users.active_role,''),'0')::BIGINT)+$13)::TEXT,
      language=EXCLUDED.language,updated_at=NOW()
      WHERE users.money::BIGINT+$9 BETWEEN 0 AND 2147483647
        AND users.diamonds::BIGINT+$10 BETWEEN 0 AND 2147483647
        AND users.protection::BIGINT+$11 BETWEEN 0 AND 2147483647
        AND users.documents::BIGINT+$12 BETWEEN 0 AND 2147483647
        AND COALESCE(NULLIF(users.active_role,''),'0')::BIGINT+$13 BETWEEN 0 AND 2147483647
      RETURNING money,diamonds,protection,documents,active_role""",
      uid,user.get("name",""),values[0],values[1],values[2],values[3],str(values[4]),user.get("language","kk"),*deltas)
    if row is None:raise ValueError("Изменение баланса отклонено")
    saved=copy.deepcopy(user)
    for field in _WALLET_FIELDS:saved[field]=int(row[field] or 0)
    return saved


def _merge_saved_user(uid,captured,saved):
    current=users.get(uid)
    if current is not None:
        for field in _WALLET_FIELDS:
            current[field]=saved[field]+int(current.get(field,0))-int(captured.get(field,0))
    _saved_users[uid]=saved


@owner.serialized
async def save_user(user_id):
    user=copy.deepcopy(users.get(user_id))
    if not user:return
    pool=await get_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            saved=await _persist_user(conn,user_id,user)
    _merge_saved_user(user_id,user,saved)


@owner.serialized
async def save_users():
    """Only changed rows; delta updates never overwrite an acknowledged SQL receipt."""
    changed={uid:copy.deepcopy(user) for uid,user in list(users.items()) if _saved_users.get(uid)!=user}
    if not changed:return
    saved={};pool=await get_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            for uid,user in changed.items():saved[uid]=await _persist_user(conn,uid,user)
    for uid,user in changed.items():_merge_saved_user(uid,user,saved[uid])


def get_user(user_id, name=None):
    created_or_changed = False

    if user_id not in users:
        users[user_id] = {
            "name": name or "Ойыншы",
            "money": 0,
            "diamonds": 0,
            "protection": 0,
            "documents": 0,
            "active_role": 1,
            "language": "kk",
        }
        created_or_changed = True
    elif name and users[user_id].get("name") != name:
        users[user_id]["name"] = name
        created_or_changed = True

    # get_user используется во многих синхронных helper-функциях.
    # Поэтому сохраняем создание/смену имени фоново, не меняя механику бота.
    if created_or_changed:
        try:
            runtime.spawn(save_user(user_id), label="save user")
        except RuntimeError:
            pass

    return users[user_id]


# ---------------------------------------------------------
# ЛОКАЛИЗАЦИЯ
# ---------------------------------------------------------
# Поддерживаются только три языка: русский, английский и казахский.
# Все три полностью переведены (см. LOCALES ниже) и переключаются
# мгновенно — интерфейс сразу обновляется на выбранный язык.

# LANGUAGES are defined in the per-chat settings block above.

LOCALES = {
    "ru": {
        "greeting": "Привет!\nЯ 🕵🏻 бот-ведущий игры Мафия.",
        "btn_add_to_chat": "🕵🏻 Добавить игру в свой чат",
        "btn_join_chat": "🎲 Войти в чат",
        "btn_language": "🌐 Язык / Language",
        "btn_profile": "👤 Профиль",
        "btn_roles": "🎭 Роли",
        "btn_shop": "🏪 Магазин",
        "btn_buy_money": "Купить 💵",
        "btn_buy_diamond": "Купить 💎",
        "btn_back": "◀️ Назад",
        "profile_title": "👤 {name}",
        "profile_money": "💵 Деньги: {v}",
        "profile_diamond": "💎 Алмазы: {v}",
        "profile_protection": "🛡 Защита: {v}",
        "profile_documents": "📁 Документы: {v}",
        "profile_active_role": "🎭 Активная роль: {v}",
        "shop_title": "🏪 Что вы возьмёте сегодня?",
        "shop_documents": "📁 Документы",
        "shop_documents_desc": "Фальшивые документы могут пригодиться, "
        "если кто-то проверит вашу роль",
        "shop_protection": "🛡 Защита",
        "shop_protection_desc": "Один раз спасёт вам жизнь",
        "shop_active_role": "🎭 Активная роль",
        "shop_active_role_desc": "Даёт приоритет на получение случайной активной роли",
        "diamond_menu_title": "Сколько алмазов вы хотите купить?",
        "diamond_menu_subtitle": "Оплата возможна в любой валюте",
        "money_menu_title": "Сколько денег вы хотите купить?",
        "money_menu_subtitle": "Оплата возможна в любой валюте",
        "roles_title": "🎭 РОЛИ В ИГРЕ",
        "your_role_title": "🎭 ТВОЯ РОЛЬ",
        "lang_choose": "🌐 Выберите язык / Choose language",
        "lang_saved": "✅ Язык сохранён.",
        "join_none": "У тебя нет активных игр.\n\nДобавь бота в группу "
        "и нажми «Войти» в лобби.",
        "join_found": "Ты уже участвуешь в играх в этих чатах:\n\n{list}",
        "not_enough_money": "❌ Недостаточно денег. Пополни баланс в профиле.",
        "not_enough_diamonds": "❌ Недостаточно алмазов. Пополни баланс в профиле.",
        "bought": "✅ Покупка совершена: {item}",
        "payments_not_configured": "⚠️ Приём платежей пока не настроен "
        "владельцем бота (нужен PROVIDER_TOKEN от @BotFather).",
    },
    "kk": {
        "greeting": "Сәлем!\nМен 🕵🏻 Мафия ойынының жүргізуші-ботымын.",
        "btn_add_to_chat": "🕵🏻 Ойынды өз чатыңа қосу",
        "btn_join_chat": "🎲 Чатқа кіру",
        "btn_language": "🌐 Тіл / Language",
        "btn_profile": "👤 Бейін",
        "btn_roles": "🎭 Рөлдер",
        "btn_shop": "🏪 Дүкен",
        "btn_buy_money": "Сатып алу 💵",
        "btn_buy_diamond": "Сатып алу 💎",
        "btn_back": "◀️ Артқа",
        "profile_title": "👤 {name}",
        "profile_money": "💵 Ақша: {v}",
        "profile_diamond": "💎 Алмаз: {v}",
        "profile_protection": "🛡 Қорғаныс: {v}",
        "profile_documents": "📁 Құжаттар: {v}",
        "profile_active_role": "🎭 Белсенді рөл: {v}",
        "shop_title": "Бүгін не аласыз?",
        "shop_documents": "📁 Құжаттар",
        "shop_documents_desc": "Жалған құжаттар біреу рөліңізді "
        "тексергенде керек болып қалуы мүмкін",
        "shop_protection": "🛡 Қорғаныс",
        "shop_protection_desc": "Бір рет өміріңізді сақтап қалады",
        "shop_active_role": "🎭 Белсенді рөл",
        "shop_active_role_desc": "Кездейсоқ белсенді рөл алуға басымдық береді",
        "diamond_menu_title": "Қанша алмас сатып алғыңыз келеді?",
        "diamond_menu_subtitle": "Төлем кез-келген валютада жүзеге асырылуы мүмкін",
        "money_menu_title": "Қанша ақша сатып алғыңыз келеді?",
        "money_menu_subtitle": "Төлем кез-келген валютада жүзеге асырылуы мүмкін",
        "roles_title": "🎭 ОЙЫНДАҒЫ РӨЛДЕР",
        "your_role_title": "🎭 СЕНІҢ РӨЛІҢ",
        "lang_choose": "🌐 Тілді таңдаңыз / Choose language",
        "lang_saved": "✅ Тіл сақталды.",
        "join_none": "Сенде белсенді ойын жоқ.\n\nБотты топқа қосып, "
        "лоббиде «Войти» батырмасын бас.",
        "join_found": "Сен қазір мына чаттарда ойынға қатысасың:\n\n{list}",
        "not_enough_money": "❌ Ақша жеткіліксіз. Бейінде балансты толықтыр.",
        "not_enough_diamonds": "❌ Алмаз жеткіліксіз. Бейінде балансты толықтыр.",
        "bought": "✅ Сатып алу сәтті өтті: {item}",
        "payments_not_configured": "⚠️ Төлемдерді қабылдау әлі теңшелмеген "
        "(бот иесіне @BotFather арқылы PROVIDER_TOKEN керек).",
    },
    "en": {
        "greeting": "Hi!\nI'm the 🕵🏻 Mafia game host bot.",
        "btn_add_to_chat": "🕵🏻 Add the game to your chat",
        "btn_join_chat": "🎲 Enter chat",
        "btn_language": "🌐 Language / Язык",
        "btn_profile": "👤 Profile",
        "btn_roles": "🎭 Roles",
        "btn_shop": "🏪 Shop",
        "btn_buy_money": "Buy 💵",
        "btn_buy_diamond": "Buy 💎",
        "btn_back": "◀️ Back",
        "profile_title": "👤 {name}",
        "profile_money": "💵 Money: {v}",
        "profile_diamond": "💎 Diamonds: {v}",
        "profile_protection": "🛡 Protection: {v}",
        "profile_documents": "📁 Documents: {v}",
        "profile_active_role": "🎭 Active role: {v}",
        "shop_title": "🏪 What will you get today?",
        "shop_documents": "📁 Documents",
        "shop_documents_desc": "Fake documents may come in handy if "
        "someone checks your role",
        "shop_protection": "🛡 Protection",
        "shop_protection_desc": "Saves your life once",
        "shop_active_role": "🎭 Active role",
        "shop_active_role_desc": "Gives priority for a random active role",
        "diamond_menu_title": "How many diamonds would you like to buy?",
        "diamond_menu_subtitle": "Payment is possible in any currency",
        "money_menu_title": "How much money would you like to buy?",
        "money_menu_subtitle": "Payment is possible in any currency",
        "roles_title": "🎭 ROLES IN THE GAME",
        "your_role_title": "🎭 YOUR ROLE",
        "lang_choose": "🌐 Choose language / Тілді таңдаңыз",
        "lang_saved": "✅ Language saved.",
        "join_none": "You have no active games.\n\nAdd the bot to a "
        "group and press \"Join\" in the lobby.",
        "join_found": "You're already in games in these chats:\n\n{list}",
        "not_enough_money": "❌ Not enough money. Top up your balance in the profile.",
        "not_enough_diamonds": "❌ Not enough diamonds. Top up your balance in the profile.",
        "bought": "✅ Purchase complete: {item}",
        "payments_not_configured": "⚠️ Payments aren't configured yet by "
        "the bot owner (a PROVIDER_TOKEN from @BotFather is needed).",
    },
}


def get_lang(user_id):

    user = users.get(user_id)
    lang = user.get("language") if user else None

    if lang not in LOCALES:
        lang = "kk"

    return lang


def t(user_id, key, **kwargs):

    lang = get_lang(user_id)
    template = LOCALES.get(lang, LOCALES["kk"]).get(key)

    if template is None:
        template = LOCALES["kk"].get(key, key)

    if kwargs:
        return template.format(**kwargs)

    return template


# ---------------------------------------------------------
# ТОВАРЫ МАГАЗИНА
# ---------------------------------------------------------

SHOP_ITEMS = {
    "documents": {
        "stat": "documents",
        "cost": 150,
        "currency": "money",
        "name_key": "shop_documents",
        "desc_key": "shop_documents_desc",
    },
    "protection": {
        "stat": "protection",
        "cost": 100,
        "currency": "money",
        "name_key": "shop_protection",
        "desc_key": "shop_protection_desc",
    },
    "active_role": {
        "stat": "active_role",
        "cost": 1,
        "currency": "diamonds",
        "name_key": "shop_active_role",
        "desc_key": "shop_active_role_desc",
    },
}

DIAMOND_PACKAGES = [
    (1, 175),
    (5, 810),
    (10, 1475),
    (15, 2000),
    (30, 3550),
    (50, 5170),
]

MONEY_PACKAGES = [
    (500, 99),
    (1000, 179),
    (3000, 449),
    (5000, 699),
    (10000, 1199),
]


# ---------------------------------------------------------
# КЛАВИАТУРЫ / ТЕКСТЫ ГЛАВНОГО МЕНЮ
# ---------------------------------------------------------

def main_menu_keyboard(user_id, include_add_button=True):

    builder = InlineKeyboardBuilder()

    if include_add_button and BOT_USERNAME:
        builder.button(
            text=t(user_id, "btn_add_to_chat"),
            url=f"https://t.me/{BOT_USERNAME}?startgroup=true",
        )

    builder.button(text=t(user_id, "btn_join_chat"), callback_data="menu:join_chat")
    builder.button(text=t(user_id, "btn_language"), callback_data="menu:language")
    builder.button(text=t(user_id, "btn_profile"), callback_data="menu:profile")
    builder.button(text=t(user_id, "btn_roles"), callback_data="menu:roles")

    if include_add_button and BOT_USERNAME:
        builder.adjust(1, 1, 1, 2)
    else:
        builder.adjust(1, 1, 2)

    return builder.as_markup()


def language_keyboard():

    builder = InlineKeyboardBuilder()

    for code, label in PROFILE_LANGUAGES:
        builder.button(text=label, callback_data=f"lang:{code}")

    builder.button(text="◀️ Back / Назад / Артқа", callback_data="menu:back_main")

    # Три языка в один ряд, кнопка "назад" отдельным рядом снизу.
    builder.adjust(len(PROFILE_LANGUAGES), 1)

    return builder.as_markup()


def profile_text(user_id):

    profile = get_user(user_id)

    return (
        t(user_id, "profile_title", name=mention(user_id, profile["name"])) + f"\nID: <code>{user_id}</code>\n\n"
        + t(user_id, "profile_money", v=profile["money"]) + "\n"
        + t(user_id, "profile_diamond", v=profile["diamonds"]) + "\n\n"
        + t(user_id, "profile_protection", v=profile["protection"]) + "\n"
        + t(user_id, "profile_documents", v=profile["documents"]) + "\n"
        + t(user_id, "profile_active_role", v=profile["active_role"])
    )


def profile_keyboard(user_id):

    builder = InlineKeyboardBuilder()

    builder.button(text=t(user_id, "btn_shop"), callback_data="menu:shop")
    builder.button(text=t(user_id, "btn_buy_money"), callback_data="menu:buy_money")
    builder.button(text=t(user_id, "btn_buy_diamond"), callback_data="menu:buy_diamond")
    builder.button(text=t(user_id, "btn_back"), callback_data="menu:back_main")

    builder.adjust(1, 2, 1)

    return builder.as_markup()


def shop_text(user_id):

    text = t(user_id, "shop_title") + "\n\n"

    text += (
        t(user_id, "shop_documents") + "\n"
        + t(user_id, "shop_documents_desc") + "\n\n"
    )
    text += (
        t(user_id, "shop_protection") + "\n"
        + t(user_id, "shop_protection_desc") + "\n\n"
    )
    text += (
        t(user_id, "shop_active_role") + "\n"
        + t(user_id, "shop_active_role_desc")
    )

    return text


def shop_keyboard(user_id):

    builder = InlineKeyboardBuilder()

    builder.button(
        text=f"{t(user_id, 'shop_documents')} - 💵150",
        callback_data="shop:buy:documents",
    )
    builder.button(
        text=f"{t(user_id, 'shop_protection')} - 💵100",
        callback_data="shop:buy:protection",
    )
    builder.button(
        text=f"{t(user_id, 'shop_active_role')} - 💎1",
        callback_data="shop:buy:active_role",
    )
    builder.button(text=t(user_id, "btn_back"), callback_data="menu:profile")

    builder.adjust(1, 1, 1, 1)

    return builder.as_markup()


def diamond_keyboard(user_id):

    builder = InlineKeyboardBuilder()

    for amount, price in DIAMOND_PACKAGES:
        builder.button(
            text=f"{amount} — кристал — {price} тг",
            callback_data=f"diamond:buy:{amount}",
        )

    builder.button(text=t(user_id, "btn_back"), callback_data="menu:profile")

    builder.adjust(*([1] * (len(DIAMOND_PACKAGES) + 1)))

    return builder.as_markup()


def money_keyboard(user_id):

    builder = InlineKeyboardBuilder()

    for amount, price in MONEY_PACKAGES:
        builder.button(
            text=f"💵 {amount} ≈ {price} KZT",
            callback_data=f"money:buy:{amount}",
        )

    builder.button(text=t(user_id, "btn_back"), callback_data="menu:profile")

    builder.adjust(*([1] * (len(MONEY_PACKAGES) + 1)))

    return builder.as_markup()


ROLE_CAROUSEL = [
    ROLE_TOWNIE, ROLE_DON, ROLE_MAFIA, ROLE_DETECTIVE,
    ROLE_SERGEANT, ROLE_DOCTOR, ROLE_MANIAC, ROLE_HOOKER,
    ROLE_LAWYER, ROLE_SUICIDE, ROLE_HOBO, ROLE_LUCKY,
    ROLE_KAMIKAZE, ROLE_JOURNALIST, ROLE_BODYGUARD, ROLE_MAYOR,
]


def roles_list_text(user_id):
    lang = get_lang(user_id)

    if lang == "kk":
        return (
            "<b>Қолжетімді рөл тізімі</b>\n\n"
            "Рөлдің сипатын көру үшін атауын басыңыз"
        )

    if lang == "en":
        return (
            "<b>Available roles</b>\n\n"
            "Tap a role to see its description"
        )

    return (
        "<b>Список доступных ролей</b>\n\n"
        "Нажмите на название роли, чтобы посмотреть описание"
    )


def roles_list_keyboard(user_id):
    builder = InlineKeyboardBuilder()
    lang = get_lang(user_id)

    for index, role in enumerate(ROLE_CAROUSEL):
        builder.button(
            text=role_name(role, lang),
            callback_data=f"roles:page:{index}"
        )

    builder.button(
        text=t(user_id, "btn_back"),
        callback_data="menu:back_main"
    )

    builder.adjust(2, 2, 2, 2, 2, 2, 2, 1)
    return builder.as_markup()


def role_card_text(user_id, index):
    lang = get_lang(user_id)
    index %= len(ROLE_CAROUSEL)
    role = ROLE_CAROUSEL[index]

    if lang == "kk":
        return (
            f"<b>Сіз - {role_name(role, lang)}</b>\n"
            f"{role_description(role, lang)}"
        )

    if lang == "en":
        return (
            f"<b>You are - {role_name(role, lang)}</b>\n"
            f"{role_description(role, lang)}"
        )

    return (
        f"<b>Вы - {role_name(role, lang)}</b>\n"
        f"{role_description(role, lang)}"
    )


def roles_carousel_keyboard(user_id, index):
    builder = InlineKeyboardBuilder()
    total = len(ROLE_CAROUSEL)

    builder.button(text="◀️", callback_data=f"roles:page:{(index - 1) % total}")
    builder.button(text="▶️", callback_data=f"roles:page:{(index + 1) % total}")
    builder.button(text=t(user_id, "btn_back"), callback_data="roles:list")

    builder.adjust(2, 1)
    return builder.as_markup()


def roles_text(user_id):
    return roles_list_text(user_id)


# ---------------------------------------------------------
# ОБРАБОТЧИКИ ГЛАВНОГО МЕНЮ
# ---------------------------------------------------------

@dp.callback_query(lambda c: c.data == "menu:back_main")
async def menu_back_main(callback: CallbackQuery):

    user_id = callback.from_user.id
    get_user(user_id, callback.from_user.full_name)

    await safe_edit_message(
        callback.message,
        t(user_id, "greeting"),
        main_menu_keyboard(user_id),
    )
    await localized_callback_answer(callback, )


@dp.callback_query(lambda c: c.data == "menu:language")
async def menu_language(callback: CallbackQuery):

    user_id = callback.from_user.id
    get_user(user_id, callback.from_user.full_name)

    await safe_edit_message(
        callback.message,
        t(user_id, "lang_choose"),
        language_keyboard(),
    )
    await localized_callback_answer(callback, )


@dp.callback_query(lambda c: c.data.startswith("lang:"))
async def menu_language_set(callback: CallbackQuery):

    code = callback.data.split(":", 1)[1]
    user_id = callback.from_user.id
    profile = get_user(user_id, callback.from_user.full_name)

    if code not in dict(PROFILE_LANGUAGES):
        await localized_callback_answer(callback, "❌", show_alert=True)
        return

    profile["language"] = code
    await save_users()

    # Сразу отвечаем на выбранном языке и мгновенно перерисовываем
    # главное меню в новом языке — без дополнительных нажатий.
    await localized_callback_answer(callback, t(user_id, "lang_saved"))

    await safe_edit_message(
        callback.message,
        t(user_id, "greeting"),
        main_menu_keyboard(user_id),
    )


@dp.callback_query(lambda c: c.data == "menu:profile")
async def menu_profile(callback: CallbackQuery):

    user_id = callback.from_user.id
    get_user(user_id, callback.from_user.full_name)

    await safe_edit_message(
        callback.message,
        profile_text(user_id),
        profile_keyboard(user_id),
        parse_mode="HTML",
    )
    await localized_callback_answer(callback, )


@dp.callback_query(lambda c: c.data == "menu:roles")
async def menu_roles(callback: CallbackQuery):
    user_id = callback.from_user.id
    get_user(user_id, callback.from_user.full_name)

    await safe_edit_message(
        callback.message,
        roles_list_text(user_id),
        roles_list_keyboard(user_id),
        parse_mode="HTML",
    )
    await localized_callback_answer(callback, )


@dp.callback_query(lambda c: c.data == "roles:list")
async def menu_roles_list(callback: CallbackQuery):
    user_id = callback.from_user.id
    get_user(user_id, callback.from_user.full_name)

    await safe_edit_message(
        callback.message,
        roles_list_text(user_id),
        roles_list_keyboard(user_id),
        parse_mode="HTML",
    )
    await localized_callback_answer(callback, )


@dp.callback_query(lambda c: c.data and c.data.startswith("roles:page:"))
async def menu_roles_page(callback: CallbackQuery):
    user_id = callback.from_user.id
    get_user(user_id, callback.from_user.full_name)
    try:
        index = int(callback.data.rsplit(":", 1)[1]) % len(ROLE_CAROUSEL)
    except (ValueError, IndexError):
        index = 0
    await safe_edit_message(
        callback.message,
        role_card_text(user_id, index),
        roles_carousel_keyboard(user_id, index),
        parse_mode="HTML",
    )
    await localized_callback_answer(callback, )




@dp.callback_query(lambda c: c.data == "menu:join_chat")
async def menu_join_chat(callback: CallbackQuery):

    user_id = callback.from_user.id
    get_user(user_id, callback.from_user.full_name)

    found = []

    for chat_id, game in games.items():

        if user_id in game["players"]:

            try:
                chat = await bot.get_chat(chat_id)
                title = chat.title or str(chat_id)
            except Exception:
                title = str(chat_id)

            found.append(title)

    if found:
        text = t(
            user_id,
            "join_found",
            list="\n".join(f"• {title}" for title in found),
        )
    else:
        text = t(user_id, "join_none")

    builder = InlineKeyboardBuilder()

    if BOT_USERNAME:
        builder.button(
            text=t(user_id, "btn_add_to_chat"),
            url=f"https://t.me/{BOT_USERNAME}?startgroup=true",
        )

    builder.button(text=t(user_id, "btn_back"), callback_data="menu:back_main")
    builder.adjust(1)

    await safe_edit_message(callback.message, text, builder.as_markup())
    await localized_callback_answer(callback, )


# ---------------------------------------------------------
# МАГАЗИН
# ---------------------------------------------------------

@dp.callback_query(lambda c: c.data == "menu:shop")
async def menu_shop(callback: CallbackQuery):

    user_id = callback.from_user.id
    get_user(user_id, callback.from_user.full_name)

    await safe_edit_message(
        callback.message,
        shop_text(user_id),
        shop_keyboard(user_id),
    )
    await localized_callback_answer(callback, )


@dp.callback_query(lambda c: c.data.startswith("shop:buy:"))
async def shop_buy(callback: CallbackQuery):

    item_key = callback.data.split(":")[2]
    user_id = callback.from_user.id
    profile = get_user(user_id, callback.from_user.full_name)

    item = SHOP_ITEMS.get(item_key)

    if not item:
        await localized_callback_answer(callback, "❌", show_alert=True)
        return

    if profile[item["currency"]] < item["cost"]:
        key = (
            "not_enough_diamonds"
            if item["currency"] == "diamonds"
            else "not_enough_money"
        )
        await localized_callback_answer(callback, t(user_id, key), show_alert=True)
        return

    await safe_economy.purchase_shop(sys.modules[__name__],user_id,item_key,callback.id)

    await localized_callback_answer(callback, 
        t(user_id, "bought", item=t(user_id, item["name_key"]))
    )

    await safe_edit_message(
        callback.message,
        profile_text(user_id),
        profile_keyboard(user_id),
        parse_mode="HTML",
    )


# ---------------------------------------------------------
# ПОКУПКА АЛМАЗОВ / ДЕНЕГ ЗА РЕАЛЬНЫЕ ДЕНЬГИ (Telegram Payments)
# ---------------------------------------------------------

@dp.callback_query(lambda c: c.data == "menu:buy_diamond")
async def menu_buy_diamond(callback: CallbackQuery):

    user_id = callback.from_user.id
    get_user(user_id, callback.from_user.full_name)

    text = (
        t(user_id, "diamond_menu_title")
        + "\n\n"
        + t(user_id, "diamond_menu_subtitle")
    )

    await safe_edit_message(callback.message, text, diamond_keyboard(user_id))
    await localized_callback_answer(callback, )


@dp.callback_query(lambda c: c.data == "menu:buy_money")
async def menu_buy_money(callback: CallbackQuery):

    user_id = callback.from_user.id
    get_user(user_id, callback.from_user.full_name)

    text = (
        t(user_id, "money_menu_title")
        + "\n\n"
        + t(user_id, "money_menu_subtitle")
    )

    await safe_edit_message(callback.message, text, money_keyboard(user_id))
    await localized_callback_answer(callback, )


async def send_purchase_invoice(callback, kind, amount, price_kzt, title, label):

    user_id = callback.from_user.id

    if not PROVIDER_TOKEN:
        await localized_callback_answer(callback, 
            t(user_id, "payments_not_configured"),
            show_alert=True,
        )
        return

    try:
        await bot.send_invoice(
            chat_id=user_id,
            title=title,
            description=label,
            payload=f"{kind}:{amount}:{user_id}",
            provider_token=PROVIDER_TOKEN,
            currency="KZT",
            prices=[LabeledPrice(label=label, amount=price_kzt * 100)],
        )
        await localized_callback_answer(callback, )
    except Exception:
        await localized_callback_answer(callback, 
            t(user_id, "payments_not_configured"),
            show_alert=True,
        )


@dp.callback_query(lambda c: c.data.startswith("diamond:buy:"))
async def diamond_buy(callback: CallbackQuery):

    amount = int(callback.data.split(":")[2])
    price = dict(DIAMOND_PACKAGES).get(amount)

    if price is None:
        await localized_callback_answer(callback, "❌", show_alert=True)
        return

    await send_purchase_invoice(
        callback, "diamond", amount, price,
        title=f"💎 {amount}",
        label=f"{amount} алмаз / diamonds",
    )


@dp.callback_query(lambda c: c.data.startswith("money:buy:"))
async def money_buy(callback: CallbackQuery):

    amount = int(callback.data.split(":")[2])
    price = dict(MONEY_PACKAGES).get(amount)

    if price is None:
        await localized_callback_answer(callback, "❌", show_alert=True)
        return

    await send_purchase_invoice(
        callback, "money", amount, price,
        title=f"💵 {amount}",
        label=f"{amount} ақша / money",
    )


@dp.pre_checkout_query()
async def pre_checkout_handler(pre_checkout_query: PreCheckoutQuery):
    checked=safe_economy.validate_payment(sys.modules[__name__],pre_checkout_query.invoice_payload,
        pre_checkout_query.from_user.id,pre_checkout_query.currency,pre_checkout_query.total_amount)
    await bot.answer_pre_checkout_query(pre_checkout_query.id,ok=bool(checked),
        error_message=None if checked else "Параметры платежа не совпадают с выбранным пакетом.")


@dp.message(F.successful_payment)
async def successful_payment_handler(message: Message):
    try:
        await safe_economy.credit_payment(sys.modules[__name__],message.from_user.id,message.from_user.full_name,message.successful_payment)
    except ValueError:
        logging.getLogger("mafia.runtime").exception("Payment validation failed: user=%s",message.from_user.id)
        await localized_message_answer(message,"❌ Не удалось подтвердить платёж. Напиши владельцу через /issue.")
        return
    await localized_message_answer(message,profile_text(message.from_user.id),reply_markup=profile_keyboard(message.from_user.id),parse_mode="HTML")


# =========================================================
# TRUE-MAFIA-LIKE GROUP PRESENTATION
# =========================================================

def alive_roster_text(game):
    lang = game_lang(game)
    heading = {"kk": "Тірі ойыншылар:", "ru": "Живые игроки:", "en": "Living players:"}.get(lang, "Living players:")
    lines = [f"<b>{heading}</b>"]
    for i, (pid, player) in enumerate(
        [(pid, p) for pid, p in game["players"].items() if p["alive"]], 1
    ):
        lines.append(f"{i}. {mention(pid, stable_player_label(game, pid))}")
    return "\n".join(lines)


def role_summary_text(game):
    counts = {}
    for p in alive_players(game):
        label = role_name(p["role"], game_lang(game))
        counts[label] = counts.get(label, 0) + 1
    return ", ".join(f"{name} - {count}" for name, count in counts.items())


async def send_alive_roster(chat_id, game, seconds=None):
    text = alive_roster_text(game)
    if seconds is not None:
        lang = game_lang(game)
        label = {"kk": f"Ұйықтауға {seconds} секунд қалды", "ru": f"До окончания ночи {seconds} сек.", "en": f"Night ends in {seconds} sec."}.get(lang)
        if label is None:
            label = await auto_translate(f"Night ends in {seconds} seconds", lang)
        text += f"\n\n<b>{esc(label)}</b>"
    # No auto-translation: the roster contains clickable player names.
    await bot.send_message(chat_id, text, parse_mode="HTML")


async def send_night_banner(chat_id, game):
    lang = game_lang(game)
    caption = {
        "kk": "🌃 <b>Түн болды</b>\nДалаға тек батыл адамдар шығады. Таңертең тірілерді санаймыз...",
        "ru": "🌃 <b>Наступила ночь</b>\nНа улицу выходят самые смелые. Утром пересчитаем живых...",
        "en": "🌃 <b>Night has fallen</b>\nOnly the brave venture out. We will count the survivors in the morning...",
    }.get(lang)
    if caption is None:
        caption = await auto_translate("🌃 Night has fallen. We will count the survivors in the morning...", lang)

    try:
        if NIGHT_GIF_PATH.exists():
            await bot.send_animation(
                chat_id,
                animation=FSInputFile(NIGHT_GIF_PATH),
                caption=caption,
                parse_mode="HTML",
            )
            return
    except Exception as e:
        print(f"NIGHT GIF ERROR: {e}")

    # Fallback: game continues even if the local animation is missing/broken.
    await bot.send_message(chat_id, caption, parse_mode="HTML")


async def send_morning_banner(chat_id, game):
    lang = game_lang(game)
    day = game["day"] + 1
    caption = {
        "kk": f"🌇 <b>{day}-ші күн</b>\nКүн шығып, өткен түнде төгілген қанды қатырады...",
        "ru": f"🌇 <b>День {day}</b>\nВосходит солнце, и город узнаёт итоги прошедшей ночи...",
        "en": f"🌇 <b>Day {day}</b>\nThe sun rises, and the city learns what happened overnight...",
    }.get(lang)
    if caption is None:
        caption = await auto_translate(f"🌇 Day {day}. The sun rises over the city...", lang)

    try:
        if MORNING_GIF_PATH.exists():
            await bot.send_animation(
                chat_id,
                animation=FSInputFile(MORNING_GIF_PATH),
                caption=caption,
                parse_mode="HTML",
            )
            return
    except Exception as e:
        print(f"MORNING GIF ERROR: {e}")

    # Fallback: game continues even if the local animation is missing/broken.
    await bot.send_message(chat_id, caption, parse_mode="HTML")


async def send_night_role_announcements(chat_id, game):
    active_roles = {p["role"] for p in alive_players(game)}
    messages = []
    if ROLE_DETECTIVE in active_roles:
        messages.append("🕵🏻 Детектив бұзақыларды іздеуге кетті...")
    if ROLE_HOBO in active_roles:
        messages.append("🧙🏼‍♂️ Бомж біреудің үйіне бөтелке іздеп кетті...")
    if ROLE_HOOKER in active_roles:
        messages.append("💃 Көңілдес өз таңдауына қонаққа кетті...")
    if ROLE_MANIAC in active_roles:
        messages.append("🔪 Маньяк бұталар арасында жасырынды...")
    if any(is_mafia_role(r) for r in active_roles):
        messages.append("🤵🏼 Мафия түнгі кеңеске жиналып, құрбанын таңдауға кірісті...")
    for text in messages:
        await send_localized_message(chat_id, text)



# Group announcements are composed in the selected group language. Do not
# machine-translate player names or HTML links inside these announcements.
GAME_PHRASES = {
    "kk": {
        "voting": "⚖️ <b>Кінәлілерді тауып, жазалайтын уақыт келді.</b>\nДауыс беру {seconds} секундқа созылады.\n\n📩 Дауыс беру тірі ойыншылардың жеке чатына жіберілді.",
        "night_empty": "✨ Бұл түні ешкім өлген жоқ.",
        "vote_menu": "⚖️ Кімді дарға асқың келеді? Ойыншыны таңда:",
        "night_mafia": "🤵🏼 Мафия құрбанын таңдауға кірісті...",
        "night_detective": "🕵🏻 Комиссар Каттани қылмыскерлерді іздеуге кірісті...",
        "night_hobo": "🧙🏼‍♂️ Бомж біреудің үйіне бөтелке іздеп кетті...",
        "night_hooker": "💃 Көңілдес таңдаған адамына қонаққа кетті...",
        "night_maniac": "🔪 Маньяк бұталардың арасына жасырынды...",
        "night_doctor": "👨🏼‍⚕️ Дәрігер түнгі кезекшілікке шықты...",
        "night_lawyer": "👨🏼‍💼 Адвокат қорғауға адам таңдады...",
        "night_journalist": "📰 Журналист тергеу жүргізуге шықты...",
        "night_bodyguard": "🛡 Оққағар біреуді қорғауға кірісті...",
    },
    "ru": {
        "voting": "⚖️ <b>Пришло время найти и наказать виновных.</b>\nГолосование длится {seconds} секунд.\n\n📩 Голосование отправлено живым игрокам в личные сообщения.",
        "night_empty": "✨ Этой ночью никто не погиб.",
        "vote_menu": "⚖️ Кого ты хочешь линчевать? Выбери игрока:",
        "night_mafia": "🤵🏼 Мафия отправилась выбирать жертву...",
        "night_detective": "🕵🏻 Комиссар Каттани начал расследование...",
        "night_hobo": "🧙🏼‍♂️ Бомж отправился искать бутылку в чужом доме...",
        "night_hooker": "💃 Любовница отправилась в гости к избраннику...",
        "night_maniac": "🔪 Маньяк спрятался среди кустов...",
        "night_doctor": "👨🏼‍⚕️ Доктор вышел на ночное дежурство...",
        "night_lawyer": "👨🏼‍💼 Адвокат выбрал подзащитного...",
        "night_journalist": "📰 Журналист отправился расследовать...",
        "night_bodyguard": "🛡 Телохранитель отправился защищать подопечного...",
    },
    "en": {
        "voting": "⚖️ <b>Time to find and punish the guilty.</b>\nVoting lasts {seconds} seconds.\n\n📩 Voting was sent to living players in private messages.",
        "night_empty": "✨ Nobody died tonight.",
        "vote_menu": "⚖️ Who do you want to lynch? Choose a player:",
        "night_mafia": "🤵🏼 Mafia set out to choose their victim...",
        "night_detective": "🕵🏻 The Commissioner began investigating...",
        "night_hobo": "🧙🏼‍♂️ The Hobo went searching another house...",
        "night_hooker": "💃 The Mistress went to visit someone...",
        "night_maniac": "🔪 The Maniac hid among the bushes...",
        "night_doctor": "👨🏼‍⚕️ The Doctor went on night duty...",
        "night_lawyer": "👨🏼‍💼 The Lawyer chose someone to defend...",
        "night_journalist": "📰 The Journalist went to investigate...",
        "night_bodyguard": "🛡 The Bodyguard went to protect someone...",
    },
}

NIGHT_DM_KK = {
    "mafia": ("🤵🏼 МАФИЯ", "Келесі құрбанды таңда:"),
    "doctor": ("👨🏼‍⚕️ ДӘРІГЕР", "Кімді емдейсің?"),
    "detective": ("🕵🏻 КОМИССАР КАТТАНИ", "Кімді тексересің немесе атасың?"),
    "maniac": ("🔪 МАНЬЯК", "Кімді өлтіресің?"),
    "hooker": ("💃 КӨҢІЛДЕС", "Кімге қонаққа барасың?"),
    "lawyer": ("👨🏼‍💼 АДВОКАТ", "Кімді қорғайсың?"),
    "hobo": ("🧙🏼‍♂️ БОМЖ", "Кімді бақылайсың?"),
    "journalist": ("📰 ЖУРНАЛИСТ", "Салыстыру үшін бірінші ойыншыны таңда:"),
    "bodyguard": ("🛡 ОҚҚАҒАР", "Бүгін түнде кімді өз денеңізбен қорғайсыз?"),
}
NIGHT_DM_EN = {
    "mafia": ("🤵🏼 MAFIA", "Choose the next victim:"),
    "doctor": ("👨🏼‍⚕️ DOCTOR", "Whom will you heal?"),
    "detective": ("🕵🏻 COMMISSIONER", "Whom will you investigate or shoot?"),
    "maniac": ("🔪 MANIAC", "Whom will you kill?"),
    "hooker": ("💃 MISTRESS", "Whom will you visit?"),
    "lawyer": ("👨🏼‍💼 LAWYER", "Whom will you defend?"),
    "hobo": ("🧙🏼‍♂️ HOBO", "Whom will you watch?"),
    "journalist": ("📰 JOURNALIST", "Choose the first player to compare:"),
    "bodyguard": ("🛡 BODYGUARD", "Whom will you protect?"),
}

async def night_dm_prompt(game, action):
    lang = game_lang(game)
    if lang == "kk":
        title, prompt = NIGHT_DM_KK[action]
    elif lang == "en":
        title, prompt = NIGHT_DM_EN[action]
    elif lang == "ru":
        title, prompt = ACTION_PROMPTS[action]
    else:
        title, prompt = NIGHT_DM_EN[action]
        prompt = await auto_translate(prompt, lang)
    return title + "\n\n" + prompt

async def game_phrase(game, key, **params):
    lang = game_lang(game)
    if lang in GAME_PHRASES:
        return GAME_PHRASES[lang][key].format(**params)
    # Translate only a static phrase, never player names or markup.
    source = GAME_PHRASES["en"][key].format(**params)
    translated = await auto_translate(source, lang)
    return translated if "ZX" not in translated else source

async def announce_night_action(chat_id, game, action):
    if game.get("phase") != "night":
        return
    # One public announcement per role/action per night, not per mafia member.
    announced = game.setdefault("night_announced", set())
    if action in announced:
        return
    announced.add(action)
    try:
        await bot.send_message(chat_id, await game_phrase(game, "night_" + action))
    except Exception as exc:
        print(f"[NIGHT ANNOUNCEMENT] {action}: {exc!r}")

async def close_vote_reactions(chat_id, game):
    message_id = game.pop("last_vote_result_id", None)
    game.pop("vote_reactions", None)
    if message_id:
        try:
            await bot.edit_message_reply_markup(chat_id=chat_id, message_id=message_id, reply_markup=None)
        except Exception as exc:
            print(f"[CLOSE REACTIONS] {exc!r}")

async def report_private_night_event(game, chat_id, actor_id, action, targets=(), event_key="choice", mode=None):
    """Admin-only diagnostics must never interrupt a player's game action."""
    try:
        await asyncio.wait_for(
            queue_night_event(game, chat_id, actor_id, action, targets, event_key, mode),
            timeout=3.0,
        )
    except Exception as exc:
        print(f"[ADMIN NIGHT EVENT] chat={chat_id} actor={actor_id}: {type(exc).__name__}: {exc}", flush=True)


# =========================================================
# START REAL GAME
# =========================================================

async def send_death_notice(game, user_id):
    text = {
        "ru": "Тебя убили :(\n\nТы можешь отправить сюда своё предсмертное сообщение",
        "kk": "Сені өлтірді :(\n\nӨлім туралы хабарламаңызды осында жібере аласыз",
        "en": "You were killed :(\n\nYou can send your last words here",
    }.get(game_lang(game), "You were killed :(\n\nYou can send your last words here")
    try:
        await bot.send_message(user_id, text)
    except Exception as exc:
        logging.getLogger("mafia.runtime").warning("Death notice failed: user=%s error=%s", user_id, type(exc).__name__)


async def send_allies(game):
    lang = game_lang(game)
    heading = {"ru": "Запомни своих союзников:", "kk": "Одақтастарыңды есте сақта:",
               "en": "Remember your allies:"}.get(lang, "Remember your allies:")
    for uid, player in game["players"].items():
        role = player.get("role")
        if is_mafia_role(role):
            partners = [(pid, p) for pid, p in game["players"].items()
                        if pid != uid and is_mafia_role(p.get("role"))]
        elif role in (ROLE_DETECTIVE, ROLE_SERGEANT):
            other = ROLE_SERGEANT if role == ROLE_DETECTIVE else ROLE_DETECTIVE
            partners = [(pid, p) for pid, p in game["players"].items() if p.get("role") == other]
        else:
            continue
        if partners:
            text = "<b>" + heading + "</b>\n" + "\n".join(
                f"    {mention(pid, stable_player_label(game, pid))} — {esc(role_name(p['role'], lang))}"
                for pid, p in partners)
            await bot.send_message(uid, text, parse_mode="HTML")


async def start_real_game(chat_id):

    if chat_id not in games:
        return

    game = games[chat_id]
    if game.get("started") or game.get("phase") != "lobby":
        return
    game.setdefault("game_id", os.urandom(16).hex())
    await runtime.checkpoint(chat_id, game)
    if not await owner.rental_active(chat_id):
        await admin_ui.rental_card(sys.modules[__name__], chat_id)
        return
    for uid in list(game["players"]):
        if await owner.is_banned(uid):
            del game["players"][uid]

    ok, missing = await bot_game_admin_check(chat_id)
    if not ok:
        await send_localized_message(chat_id, admin_required_text(missing))
        return

    if len(game["players"]) < MIN_PLAYERS:
        await send_localized_message(
            chat_id,
            "Недостаточно игроков для начала игры....\n\n"
            f"Минимальное количество игроков - {MIN_PLAYERS}"
        )
        return
    if len(game["players"]) > MAX_PLAYERS:
        await send_localized_message(chat_id, f"❌ В одной игре максимум {MAX_PLAYERS} игроков.")
        return

    await cancel_timer(game)
    player_items = list(game["players"].items())

    game["settings"] = copy.deepcopy(get_chat_settings(chat_id))
    cfg = game_cfg(game)
    roles = get_roles(len(player_items), cfg)
    random.shuffle(roles)

    for (player_id, player), role in zip(player_items, roles):
        player["role"] = role
        player["alive"] = True
        player["ability_used"] = False
        player["shield_used"] = False
        player["documents_used"] = False
        player["self_heal_used"] = False
        player["inactive_nights"] = 0
        player["inactive_days"] = 0
        player["inactive_cycles"] = 0
        player["cycle_active"] = False
        player["activity_since_night"] = False
        player["inactive_rounds"] = 0

    async with owner.ECONOMY_LOCK:
        active_role_buyers = set()
        game["start_inventory_spent"] = {}
        for player_id, player in player_items:

            profile = get_user(player_id, player["name"])

            if not cfg.get("buffs", True) or profile.get("active_role", 0) <= 0:
                continue

            if player["role"] == ROLE_TOWNIE:

                others = [
                    (pid, p) for pid, p in player_items
                    if pid != player_id and p["role"] != ROLE_TOWNIE and pid not in active_role_buyers
                ]

                if others:
                    swap_id, swap_player = random.choice(others)
                    player["role"], swap_player["role"] = (
                        swap_player["role"],
                        player["role"],
                    )

            active_role_buyers.add(player_id)
            if player["role"] != ROLE_TOWNIE:
                game["start_inventory_spent"][player_id] = 1

        game["commissioner_was_assigned"] = any(
            p.get("role") == ROLE_DETECTIVE for p in game["players"].values()
        )
        await safe_economy.consume_start(sys.modules[__name__],game)

    game["started"] = True
    game["phase"] = "starting"
    game["day"] = 0
    game["started_at"] = time.time()
    game["round_id"] += 1

    game["night_actions"] = {
        "mafia": {},
        "doctor": {},
        "detective": {},
        "sergeant": {},
        "maniac": {},
        "hooker": {},
        "lawyer": {},
        "journalist": {},
        "hobo": {},
        "bodyguard": {},
    }
    game["detective_modes"] = {}
    game["journalist_first"] = {}
    game["hooked_day"] = set()
    game["pending_kamikaze"] = None
    game["personal_winners"] = set()
    game["execution_candidate"] = None
    game["execution_votes"] = {}

    game["votes"] = {}
    game["night_deaths"] = []
    game["night_death_sources"] = {}
    game["journalist_reports"] = []
    game["lawyer_protect_target"] = None

    # Send a private snapshot ONLY to opted-in allowlisted admins in this game.
    # This does not change the game, and the separate bot need not join the group.
    try:
        chat_info = await bot.get_chat(chat_id)
        group_title = getattr(chat_info, "title", None) or str(chat_id)
        game["admin_group_title"] = group_title
        role_labels = {
            pid: role_name(player.get("role"), game_lang(game))
            for pid, player in game["players"].items()
        }
        await queue_role_snapshots(game, chat_id, group_title, BOT_USERNAME, role_labels)
    except Exception as exc:
        print(f"[ADMIN ROLE BRIDGE] chat={chat_id}: {type(exc).__name__}")

    await cleanup_registration_messages(chat_id, game)
    # One permanent game-start card. No extra "Игра начинается" message and no
    # deletion after 8 seconds. The button opens the bot's private chat.
    start_lang = game_lang(game)
    start_cards = {
        "kk": (
            "<b>Ойын басталды!</b>\n\n"
            "Бірнеше секундта бот жекеңе рөлің мен оның сипаттамасын жібереді.",
            "Рөлімді тексеру",
        ),
        "ru": (
            "<b>Игра началась!</b>\n\n"
            "Через несколько секунд бот пришлёт тебе в личные сообщения роль и её описание.",
            "Проверить роль",
        ),
        "en": (
            "<b>The game has started!</b>\n\n"
            "In a few seconds the bot will send your role and its description privately.",
            "Check my role",
        ),
    }
    start_text, button_text = start_cards.get(start_lang, start_cards["en"])
    if start_lang not in start_cards:
        # Translate static text only, preserving the bold HTML heading.
        try:
            start_text = await auto_translate(start_cards["en"][0], start_lang)
            button_text = await auto_translate(start_cards["en"][1], start_lang)
        except Exception:
            start_text, button_text = start_cards["en"]
    start_builder = InlineKeyboardBuilder()
    if BOT_USERNAME:
        start_builder.button(text=button_text, url=f"https://t.me/{BOT_USERNAME}")
    await bot.send_message(
        chat_id, start_text,
        reply_markup=start_builder.as_markup() if BOT_USERNAME else None,
        parse_mode="HTML",
    )

    async def send_role(item):
        player_id, player = item
        # The game chat language controls ALL game-specific private prompts.
        player_lang = game_lang(game)
        prefix = {"kk": "Сен", "ru": "Ты", "en": "You are"}.get(player_lang, "You are")
        heading = (f"Сіз — {role_name(player['role'], player_lang)}"
                   if player_lang == "kk" and player["role"] == ROLE_BODYGUARD
                   else f"{prefix} - {role_name(player['role'], player_lang)}")
        try:
            await bot.send_message(
                player_id,
                f"<b>{heading}</b>\n\n"
                f"{role_description(player['role'], player_lang)}",
                parse_mode="HTML",
            )
        except Exception as exc:
            print(f"[ROLE DELIVERY] user={player_id}: {type(exc).__name__}")
            return False
        return True
    delivery = await run_limited(list(game["players"].items()), send_role)
    if any(item is not True for item in delivery):
        await runtime.abort(chat_id, "role delivery failed")
        return

    try:
        await send_allies(game)
    except Exception:
        await runtime.abort(chat_id, "allies delivery failed")
        return

    await asyncio.sleep(2)

    game["play_started"] = True
    await runtime.checkpoint(chat_id,game)
    await night_phase(chat_id)


# =========================================================
# INACTIVITY: TWO COMPLETE DAY/NIGHT CYCLES WITHOUT ACTION
# =========================================================

INACTIVE_REMOVAL_THRESHOLD = 2

# Any living player can participate via night action, day vote or discussion.
# This also covers passive roles that have no nightly choice.


def mark_player_active(game, user_id):
    """Any real participation during the cycle prevents inactivity removal."""
    player = game.get("players", {}).get(user_id)
    if player is None or not player.get("alive"):
        return
    player["cycle_active"] = True
    player["activity_since_night"] = True
    player["inactive_rounds"] = 0
    phase = game.get("phase")
    if phase == "night":
        player["inactive_nights"] = 0
    elif phase in ("voting", "discussion", "morning", "execution_confirmation"):
        player["inactive_days"] = 0


def record_night_participation(game):
    actions = game.get("night_actions", {})
    active_ids = {
        actor_id for action in NIGHT_ACTION_ORDER
        for actor_id, target in actions.get(action, {}).items()
        if target is not None
    }
    for pid, player in game["players"].items():
        if not player.get("alive"):
            continue
        if pid in active_ids:
            mark_player_active(game, pid)
            player["inactive_nights"] = 0
        elif pid not in game.get("hooked_day", set()):
            player["inactive_nights"] = player.get("inactive_nights", 0) + 1


def record_day_participation(game):
    """Count inactivity exactly once at the end of each completed day.

    Night action, daytime vote/skip, and group discussion count as activity.
    A Hooker-blocked player is not penalized for being unable to vote.
    """
    if game.get("activity_day_recorded") == game.get("day"):
        return
    game["activity_day_recorded"] = game.get("day")
    for pid, player in game["players"].items():
        if not player.get("alive"):
            continue
        voted = pid in game.get("votes", {})
        if voted:
            player["inactive_days"] = 0
        elif pid not in game.get("hooked_day", set()):
            player["inactive_days"] = player.get("inactive_days", 0) + 1
        if pid in game.get("hooked_day", set()):
            # Being silenced is not voluntary inactivity.
            player["inactive_cycles"] = 0
        elif player.get("cycle_active", False) or voted:
            player["inactive_cycles"] = 0
        else:
            player["inactive_cycles"] = player.get("inactive_cycles", 0) + 1


def record_completed_night(game, blocked_ids):
    """Two nights without choices/votes/messages; forced blocking is exempt."""
    if game.get("activity_night_recorded") == game.get("round_id"):
        return
    game["activity_night_recorded"] = game.get("round_id")
    for uid, player in game["players"].items():
        if not player.get("alive"):
            continue
        if uid in blocked_ids or player.get("activity_since_night", False):
            player["inactive_rounds"] = 0
        else:
            player["inactive_rounds"] = player.get("inactive_rounds", 0) + 1
        player["activity_since_night"] = False


async def eliminate_inactive_players(chat_id, game):
    """Eliminate players after two completed cycles without any action.

    All roles, including passive town roles, may show activity by voting or
    discussing. Night choices also count. Check victory after elimination.
    """
    eliminated = []
    for pid, player in game["players"].items():
        if not player.get("alive"):
            continue
        if player.get("inactive_rounds", 0) >= INACTIVE_REMOVAL_THRESHOLD:
            player["alive"] = False
            player["left"] = True
            eliminated.append((pid, player))
    if not eliminated:
        return False

    lang = game_lang(game)
    templates = {
        "ru": ("Ночью {role} {name} был жестоко убит...",
               "Кто-то из жителей слышал, как {name} кричал перед смертью: "
               "Я больше не буду спать во время игры-и-и-и!"),
        "kk": ("Түнде {role} {name} аяусыз өлтірілген болды...",
               "Тұрғындардың бірі {name} өлер алдында айқайлағанын естіпті: "
               "Енді ойын кезінде ұйықтамаймын-н-н!"),
        "en": ("Today {role} {name} died...",
               "Someone heard {name} cry out before dying: "
               "I will never sleep through the game again!"),
    }
    for pid, player in eliminated:
        name = mention(pid, stable_player_label(game, pid))
        role = esc(role_name(player.get("role"), lang if lang in templates else "en")) if game_cfg(game).get("show_roles", True) else ""
        first, second = templates.get(lang, templates["en"])
        if lang not in templates:
            # Only fixed phrases are translated; names and HTML never are.
            translated = []
            for template in (first, second):
                # Substitute placeholders AFTER translation to protect IDs/HTML.
                masked = template.replace("{role}", "ROLEPLACEHOLDER").replace("{name}", "NAMEPLACEHOLDER")
                result = await auto_translate(masked, lang)
                if not result or "NAMEPLACEHOLDER" not in result:
                    result = masked
                translated.append(result.replace("ROLEPLACEHOLDER", "{role}").replace("NAMEPLACEHOLDER", "{name}"))
            first, second = translated
        for template in (first, second):
            text = template.replace("{role}", role).replace("{name}", name)
            await bot.send_message(chat_id, text, parse_mode="HTML")
        await send_death_notice(game, pid)
        if game_cfg(game).get("mute_dead", True):
            await set_member_muted(chat_id, pid, True)
    await promote_sergeant_if_needed(game)
    await promote_mafia_if_needed(game)
    return True


# =========================================================
# NIGHT ACTION CONFIG
# =========================================================

ROLE_TO_ACTION = {
    ROLE_DON: "mafia",
    ROLE_MAFIA: "mafia",
    ROLE_DOCTOR: "doctor",
    ROLE_DETECTIVE: "detective",
    ROLE_MANIAC: "maniac",
    ROLE_HOOKER: "hooker",
    ROLE_LAWYER: "lawyer",
    ROLE_HOBO: "hobo",
    ROLE_JOURNALIST: "journalist",
    ROLE_BODYGUARD: "bodyguard",
}

NO_SELF_ACTIONS = {
    "mafia", "detective", "maniac", "hooker", "hobo", "journalist", "bodyguard"
}

# All active roles choose simultaneously throughout one shared night.
# Resolution priorities remain unchanged: Hooker blocks, Doctor heals,
# Bodyguard intercepts. Mafia/Don announcement is emitted last.
NIGHT_ACTION_ORDER = [
    "doctor", "hooker", "bodyguard", "detective", "hobo",
    "lawyer", "journalist", "maniac", "mafia",
]

ACTION_PROMPTS = {
    "mafia": ("🤵🏼 МАФИЯ", "Мафия проводит голосование за следующую жертву:"),
    "doctor": ("👨🏼‍⚕️ ДОКТОР", "Кого будем лечить?"),
    "detective": ("🕵🏻 КОМИССАР КАТТАНИ", "Пришло время действовать!\nТы можешь проверить игрока или убить кого-нибудь наугад..."),
    "maniac": ("🔪 МАНЬЯК", "Кого будем убивать?"),
    "hooker": ("💃 ЛЮБОВНИЦА", "С кем будем спать?"),
    "lawyer": ("👨🏼‍💼 АДВОКАТ", "Кого сделать своим подзащитным этой ночью?"),
    "hobo": ("🧙🏼‍♂️ БОМЖ", "За кем ты хочешь наблюдать этой ночью?"),
    "journalist": ("📰 ЖУРНАЛИСТ", "Выбери первого игрока для сравнения:"),
    "bodyguard": ("🛡 ТЕЛОХРАНИТЕЛЬ", "Кого ты защитишь своим телом этой ночью?"),
}

ACTION_CONFIRM_TITLES = {
    "mafia": "🔫 ЦЕЛЬ ВЫБРАНА",
    "doctor": "👨🏼‍⚕️ ЛЕЧЕНИЕ ВЫБРАНО",
    "detective": "🕵🏻 ЦЕЛЬ ВЫБРАНА",
    "maniac": "🔪 ЖЕРТВА ВЫБРАНА",
    "hooker": "💃 ГОСТЬ ВЫБРАН",
    "lawyer": "👨🏼‍💼 ПОДЗАЩИТНЫЙ ВЫБРАН",
    "hobo": "🧙🏼‍♂️ ЦЕЛЬ НАБЛЮДЕНИЯ ВЫБРАНА",
    "journalist": "📰 ПАРА ВЫБРАНА",
    "bodyguard": "🛡 ПОДОПЕЧНЫЙ ВЫБРАН",
}


def expected_actors(game, action):
    if action == "mafia":
        pool = alive_mafia(game)
    else:
        role = {
            "doctor": ROLE_DOCTOR,
            "detective": ROLE_DETECTIVE,
            "maniac": ROLE_MANIAC,
            "hooker": ROLE_HOOKER,
            "lawyer": ROLE_LAWYER,
            "hobo": ROLE_HOBO,
            "journalist": ROLE_JOURNALIST,
            "bodyguard": ROLE_BODYGUARD,
        }.get(action)
        pool = alive_by_role(game, role) if role else []
    return [get_player_id(game, p) for p in pool]


def action_targets(game, action, actor_id):
    alive = alive_players(game)
    actor = game["players"].get(actor_id, {})

    if action == "mafia":
        if game_cfg(game).get("friendly_fire", False):
            return [p for p in alive if get_player_id(game, p) != actor_id]
        return [p for p in alive if not is_mafia_role(p["role"]) and get_player_id(game, p) != actor_id]

    if action == "doctor":
        # Doctor may heal self exactly once per game.
        if actor.get("self_heal_used"):
            return [p for p in alive if get_player_id(game, p) != actor_id]
        return alive

    if action == "lawyer":
        return alive

    return [p for p in alive if get_player_id(game, p) != actor_id]


def night_keyboard(game, targets, action):
    builder = InlineKeyboardBuilder()
    for target in targets:
        target_id = get_player_id(game, target)
        builder.button(
            text=stable_player_label(game, target_id),
            callback_data=f"night:{action}:{target_id}:{game['round_id']}:{game['chat_id']}"
        )
    if game_cfg(game).get("skip_night", False):
        builder.button(
            text=ui_label(game_lang(game), "🚫 Пропустить действие"),
            callback_data=f"night:{action}:0:{game['round_id']}:{game['chat_id']}"
        )
    builder.adjust(1)
    return builder.as_markup()


def detective_mode_keyboard(game):
    builder = InlineKeyboardBuilder()
    builder.button(text="🔎 Проверить роль", callback_data=f"detective_mode:check:{game['round_id']}:{game['chat_id']}")
    builder.button(text="🔫 Выстрелить", callback_data=f"detective_mode:shoot:{game['round_id']}:{game['chat_id']}")
    if game_cfg(game).get("skip_night", False):
        builder.button(text="🚫 Пропустить", callback_data=f"night:detective:0:{game['round_id']}:{game['chat_id']}")
    builder.adjust(1)
    return builder.as_markup()


def night_status(game):
    labels = {
        "mafia": "🤵🏼 Мафия", "doctor": "👨🏼‍⚕️ Доктор", "detective": "🕵🏻 Комиссар",
"maniac": "🔪 Маньяк", "hooker": "💃 Любовница",
        "lawyer": "👨🏼‍💼 Адвокат", "hobo": "🧙🏼‍♂️ Бомж", "journalist": "📰 Журналист", "bodyguard": "🛡 Телохранитель",
    }
    lines = ["🌙 НОЧЬ", ""]
    for action in NIGHT_ACTION_ORDER:
        actors = expected_actors(game, action)
        if not actors:
            continue
        done = sum(1 for pid in actors if pid in game["night_actions"][action])
        lines.append(f"{labels[action]}: {done}/{len(actors)}")
    return "\n".join(lines)


def night_duration(game):
    """One configured duration for the ENTIRE night, shared by every role."""
    return max(1, int(game_cfg(game)["timings"].get("night", NIGHT_TIME)))


async def send_all_night_prompts(chat_id, game, round_id):
    """Open every living active role's choice at the same time.

    Each player keeps their buttons until the single night timer ends.
    Unreachable users do not block the game.
    """
    jobs = [
        (action, actor_id)
        for action in NIGHT_ACTION_ORDER
        for actor_id in expected_actors(game, action)
    ]

    async def send_action(job):
        action, actor_id = job
        if (games.get(chat_id) is not game or game.get("phase") != "night"
                or game.get("round_id") != round_id or game.get("night_closing")):
            return
        title, _ = ACTION_PROMPTS[action]
        try:
            if action == "detective":
                lang = game_lang(game)
                question = {
                    "kk": "🕵🏻 КОМИССАР КАТТАНИ\n\nБүгін түнде не істейсің?",
                    "ru": "🕵🏻 КОМИССАР КАТТАНИ\n\nЧто ты сделаешь этой ночью?",
                    "en": "🕵🏻 COMMISSIONER\n\nWhat will you do tonight?",
                }.get(lang)
                if question is None:
                    question = await auto_translate("What will you do tonight?", lang)
                msg = await bot.send_message(
                    actor_id, question, reply_markup=detective_mode_keyboard(game)
                )
            else:
                targets = action_targets(game, action, actor_id)
                if not targets:
                    game["night_actions"][action][actor_id] = None
                    await bot.send_message(actor_id, f"{title}\n\nНет доступных целей.")
                    return
                msg = await bot.send_message(
                    actor_id, await night_dm_prompt(game, action),
                    reply_markup=night_keyboard(game, targets, action),
                )
            track_phase_prompt(game, msg, "night")
            if (games.get(chat_id) is not game or game.get("phase") != "night"
                    or game.get("round_id") != round_id or game.get("night_closing")):
                complete_phase_prompt(game, msg)
                try:
                    await bot.edit_message_reply_markup(
                        chat_id=actor_id, message_id=msg.message_id, reply_markup=None
                    )
                except Exception:
                    pass
        except Exception as exc:
            print(f"[NIGHT DM] chat={chat_id} actor={actor_id} action={action}: {exc!r}")
            game["night_actions"][action][actor_id] = None
            game["night_delivery_failed"] = True

    await run_limited(jobs, send_action)


async def night_timeout(chat_id, round_id, seconds):
    """The ONLY automatic end of night: the configured global timer."""
    try:
        await asyncio.sleep(seconds)
    except asyncio.CancelledError:
        return
    async with runtime.lock(chat_id):
        game = games.get(chat_id)
        if (not game or game.get("phase") != "night"
                or game.get("round_id") != round_id or game.get("night_closing")):
            return
        game["night_closing"] = True

        # Report missing choices without changing the night resolution rules.
        missed = [
            (action, actor_id)
            for action in NIGHT_ACTION_ORDER
            for actor_id in expected_actors(game, action)
            if actor_id not in game["night_actions"].get(action, {})
        ]
        if missed:
            await run_limited(
                missed,
                lambda item: report_private_night_event(
                    game, chat_id, item[1], item[0], (), "timeout"
                ),
            )

        # The Mafia/Don announcement is deliberately the last night-role notice.
        if game["night_actions"]["mafia"] and any(
            target is not None for target in game["night_actions"]["mafia"].values()
        ):
            await announce_night_action(chat_id, game, "mafia")

        don_ids = [
            pid for pid in expected_actors(game, "mafia")
            if game["players"][pid].get("role") == ROLE_DON
        ]
        if don_ids and all(
            game["night_actions"]["mafia"].get(pid) is None for pid in don_ids
        ):
            lang = game_lang(game)
            text = {
                "kk": "🚫 🤵🏻 Дон бүгінгі шайқасқа қатысқысы келмеді.",
                "ru": "🚫 🤵🏻 Дон не хочет участвовать в наших баталиях.",
                "en": "🚫 🤵🏻 The Don chose not to take part tonight.",
            }.get(lang)
            if text is None:
                text = await auto_translate("The Don chose not to take part tonight.", lang)
            try:
                await bot.send_message(chat_id, text)
            except Exception as exc:
                print(f"[DON INACTIVITY NOTICE] {exc!r}")

        await resolve_night(chat_id)


async def night_phase(chat_id):
    game = games.get(chat_id)
    if game is None or game.get("phase") == "night":
        return
    if not alive_players(game):
        await check_winner(chat_id)
        return
    await cancel_timer(game)
    await close_vote_reactions(chat_id, game)
    await close_phase_prompts(game)
    await clear_expired_hooker_block(chat_id, game)
    game["phase"] = "night"
    for player in game["players"].values():
        if player.get("alive"):
            player["cycle_active"] = False
    game["night_resolution_started"] = False
    game["night_closing"] = False
    game["round_id"] += 1
    round_id = game["round_id"]
    game["night_actions"] = {
        "mafia": {}, "doctor": {}, "detective": {}, "sergeant": {},
        "maniac": {}, "hooker": {}, "lawyer": {}, "hobo": {},
        "journalist": {}, "don_check": {}, "bodyguard": {},
    }
    game["detective_modes"] = {}
    game["journalist_first"] = {}
    game["night_announced"] = set()
    game["mafia_ballot_messages"] = {}

    await runtime.checkpoint(chat_id, game)
    await apply_night_mutes(chat_id, game)
    await send_night_banner(chat_id, game)
    if (games.get(chat_id) is not game or game.get("phase") != "night"
            or game.get("round_id") != round_id):
        return

    # All roles receive choices now, not one after another.
    game["night_delivery_failed"] = False
    await send_all_night_prompts(chat_id, game, round_id)
    if game.get("night_delivery_failed"):
        await runtime.abort(chat_id, "night menu delivery failed")
        return
    if (games.get(chat_id) is not game or game.get("phase") != "night"
            or game.get("round_id") != round_id):
        return

    seconds = night_duration(game)
    await send_alive_roster(chat_id, game, seconds)
    # Do NOT resolve early when everyone has selected. The whole night lasts
    # exactly one configured night interval, not N intervals per role.
    game["night_deadline"] = time.time()+seconds
    start_timer(game, night_timeout(chat_id, round_id, seconds))


@dp.callback_query(lambda c: (c.data and c.data.startswith("detective_mode:")))
async def detective_mode_action(callback: CallbackQuery):
    parts = callback.data.split(":")
    if len(parts) not in (3, 4):
        await localized_callback_answer(callback, "❌ Ошибка.", show_alert=True)
        return
    _, mode, round_text = parts[:3]
    try:
        round_id = int(round_text)
        encoded_chat_id = int(parts[3]) if len(parts) == 4 else None
    except ValueError:
        await localized_callback_answer(callback, "❌ Ошибка.", show_alert=True)
        return
    user_id = callback.from_user.id
    game_chat_id = encoded_chat_id
    game = games.get(encoded_chat_id) if encoded_chat_id is not None else None
    if game is None:
        for cid, current in games.items():
            if user_id in current.get("players", {}):
                game_chat_id, game = cid, current
                break
    if not game or game.get("phase") != "night" or game.get("round_id") != round_id:
        await reject_expired_choice(callback, game)
        return
    if (game.get("night_closing")
            or not prompt_is_current(game, callback.message, "night")):
        await reject_expired_choice(callback, game)
        return
    if time.time() > game.get("night_deadline", float("inf")):
        await reject_expired_choice(callback, game)
        return
    player = game["players"].get(user_id)
    if not player or not player.get("alive") or player.get("role") != ROLE_DETECTIVE:
        await localized_callback_answer(callback, "❌ Действие недоступно.", show_alert=True)
        return
    if mode not in ("check", "shoot"):
        await localized_callback_answer(callback, "❌ Ошибка.", show_alert=True)
        return
    await fast_ack(callback, "Режим выбран")
    game["detective_modes"][user_id] = mode
    await report_private_night_event(game, game_chat_id, user_id, "detective", (), "detective_mode", mode)
    targets = action_targets(game, "detective", user_id)
    prompt = "Кого проверить?" if mode == "check" else "В кого выстрелить?"
    new_question = f"🕵🏻 КОМИССАР КАТТАНИ\n\n{prompt}"
    await safe_edit_message(callback.message, new_question, night_keyboard(game, targets, "detective"))
    update_phase_prompt_text(game, callback.message, new_question)
    await localized_callback_answer(callback, )


@dp.callback_query(lambda c: (c.data and c.data.startswith("night:")))
async def night_action(callback: CallbackQuery):
    parts = callback.data.split(":")
    if len(parts) not in (4, 5):
        await localized_callback_answer(callback, "❌ Некорректное действие.", show_alert=True)
        return
    _, action, target_id_text, round_text = parts[:4]
    try:
        target_id = int(target_id_text)
        round_id = int(round_text)
        encoded_chat_id = int(parts[4]) if len(parts) == 5 else None
    except ValueError:
        await localized_callback_answer(callback, "❌ Ошибка действия.", show_alert=True)
        return

    user_id = callback.from_user.id
    game_chat_id = encoded_chat_id
    game = games.get(encoded_chat_id) if encoded_chat_id is not None else None
    if game is None:
        callback_chat_id = callback.message.chat.id if callback.message else None
        if callback_chat_id in games and user_id in games[callback_chat_id]["players"]:
            game_chat_id, game = callback_chat_id, games[callback_chat_id]
        else:
            for cid, current in games.items():
                if user_id in current["players"]:
                    game_chat_id, game = cid, current
                    break

    if game is None:
        await reject_expired_choice(callback)
        return
    if game["phase"] != "night" or round_id != game["round_id"]:
        await reject_expired_choice(callback, game)
        return

    if not prompt_is_current(game, callback.message, "night"):
        await reject_expired_choice(callback, game)
        return
    if time.time() > game.get("night_deadline", float("inf")):
        await reject_expired_choice(callback, game)
        return
    player = game["players"].get(user_id)
    if not player or not player["alive"]:
        await localized_callback_answer(callback, "💀 Ты мёртв.", show_alert=True)
        return

    if (action not in NIGHT_ACTION_ORDER or game.get("night_closing")):
        await reject_expired_choice(callback, game)
        return
    expected_action = ROLE_TO_ACTION.get(player["role"])
    allowed = expected_action == action
    if player["role"] == ROLE_DON and action == "mafia":
        allowed = True
    if not allowed:
        await localized_callback_answer(callback, "❌ Это действие тебе недоступно.", show_alert=True)
        return

    if target_id == 0:
        if not game_cfg(game).get("skip_night", False):
            await localized_callback_answer(callback, "❌ Пропуск действия отключён.", show_alert=True)
            return
        game["night_actions"][action][user_id] = None
        # Explicitly pressing Skip is participation, not being AFK.
        mark_player_active(game, user_id)
        await report_private_night_event(game, game_chat_id, user_id, action, (), "skip")
        complete_phase_prompt(game, callback.message)
        game.get("journalist_first", {}).pop(user_id, None)
        await safe_edit_message(callback.message, "🚫 Действие пропущено.")
        await localized_callback_answer(callback, "✅ Пропущено.")
        await try_resolve_night(game_chat_id)
        return

    target = game["players"].get(target_id)
    if not target or not target["alive"]:
        await localized_callback_answer(callback, "❌ Игрок уже недоступен.", show_alert=True)
        return
    if action in NO_SELF_ACTIONS and target_id == user_id:
        await localized_callback_answer(callback, "❌ Нельзя выбрать самого себя.", show_alert=True)
        return
    if action == "mafia" and is_mafia_role(target["role"]) and not game_cfg(game).get("friendly_fire", False):
        await localized_callback_answer(callback, "❌ Нельзя выбрать другого мафиози.", show_alert=True)
        return
    if action == "doctor" and target_id == user_id and player.get("self_heal_used"):
        await localized_callback_answer(callback, "❌ Ты уже лечил(а) себя в этой игре.", show_alert=True)
        return
    if action == "detective":
        if user_id not in game.get("detective_modes", {}):
            await localized_callback_answer(callback, "❌ Сначала выбери: проверка или выстрел.", show_alert=True)
            return

    # Journalist must choose two different living players.
    if action == "journalist":
        first = game.setdefault("journalist_first", {}).get(user_id)
        if first is None:
            await fast_ack(callback, "Выбран первый игрок")
            game["journalist_first"][user_id] = target_id
            await report_private_night_event(game, game_chat_id, user_id, action, (target_id,), "journalist_first")
            second_targets = [
                p for p in action_targets(game, "journalist", user_id)
                if get_player_id(game, p) != target_id
            ]
            new_question = f"📰 Первый игрок: {target['name']}\n\nТеперь выбери второго:"
            await safe_edit_message(callback.message, new_question, night_keyboard(game, second_targets, "journalist"))
            update_phase_prompt_text(game, callback.message, new_question)
            await localized_callback_answer(callback, "✅ Первый выбран.")
            return
        if target_id == first:
            await localized_callback_answer(callback, "❌ Нужно выбрать другого игрока.", show_alert=True)
            return
        await fast_ack(callback, "✅ Выбор принят")
        game["night_actions"]["journalist"][user_id] = (first, target_id)
        await report_private_night_event(game, game_chat_id, user_id, action, (first, target_id))
        mark_player_active(game, user_id)
        complete_phase_prompt(game, callback.message)
        runtime.phase_notification(game_chat_id, announce_night_action(game_chat_id, game, "journalist"))
        first_name = get_name(game, first)
        await safe_edit_message(callback.message, f"📰 ПАРА ВЫБРАНА\n\n{first_name} ↔ {target['name']}")
        await localized_callback_answer(callback, "✅ Действие принято.")
        await try_resolve_night(game_chat_id)
        return

    await fast_ack(callback, "✅ Выбор принят")
    if user_id in game["night_actions"][action]:
        await localized_callback_answer(callback, "❌ Действие уже принято.", show_alert=True)
        return
    game["night_actions"][action][user_id] = target_id
    await report_private_night_event(
        game, game_chat_id, user_id, action, (target_id,),
        mode=game.get("detective_modes", {}).get(user_id) if action == "detective" else None,
    )
    mark_player_active(game, user_id)
    complete_phase_prompt(game, callback.message)
    if action != "mafia":
        runtime.phase_notification(game_chat_id, announce_night_action(game_chat_id, game, action))

    if action == "mafia":
        await safe_edit_message(
            callback.message,
            f"<b>Мафия проводит голосование за следующую жертву:</b>\n\n"
            f"Ты выбрал {stable_player_label(game, target_id)}",
            parse_mode="HTML",
        )
        runtime.schedule_mafia(game_chat_id)
    elif action == "bodyguard":
        # Keep selection and confirmation as two distinct Telegram messages.
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        lang = game_lang(game)
        target_name = stable_player_label(game, target_id)
        confirmation = {
            "kk": f"🛡 {target_name} бүгін түнде сіздің қорғауыңызда.",
            "ru": f"🛡 Сегодня ночью ты защищаешь {target_name}.",
            "en": f"🛡 Tonight you are protecting {target_name}.",
        }.get(lang, f"🛡 Tonight you are protecting {target_name}.")
        await bot.send_message(user_id, confirmation)
    else:
        text = f"{ACTION_CONFIRM_TITLES[action]}\n\nИгрок: {stable_player_label(game, target_id)}\n\n⏳ Итог действия придёт после завершения ночи."
        await safe_edit_message(callback.message, text)
    if game_cfg(game).get("action_notifications", True):
        await localized_callback_answer(callback, "✅ Действие принято.")
    else:
        await localized_callback_answer(callback, )
    await try_resolve_night(game_chat_id)


async def try_resolve_night(chat_id):
    """Selections are recorded immediately, but morning waits for night_timeout."""
    return


def _choose_mafia_target(game, na, blocked_ids):
    """Resolve the family's kill vote with the Don's weighted ballot.

    Each ordinary mafioso casts one vote; the Don casts two. If the highest
    weighted totals tie, the Don's chosen target wins ONLY when it is one of
    the tied leaders. Without such a Don vote, a tie means no killing target.
    A blocked player has no vote. The Don does not override a higher total.

    Returns (victim_user_id, executor_user_id), or (None, None).
    """
    votes = {}
    voters_by_target = {}
    don_choice = None
    don_id = None
    mafia_ballots = na.get("mafia", {})

    for mafia in alive_mafia(game):
        mid = get_player_id(game, mafia)
        if mid in blocked_ids:
            continue
        target_id = mafia_ballots.get(mid)
        if target_id is None or target_id == mid:
            continue
        target_player = game["players"].get(target_id)
        if not target_player or not target_player.get("alive"):
            continue
        if is_mafia_role(target_player.get("role")) and not game_cfg(game).get("friendly_fire", False):
            continue

        is_don = mafia.get("role") == ROLE_DON
        votes[target_id] = votes.get(target_id, 0) + (2 if is_don else 1)
        voters_by_target.setdefault(target_id, []).append(mid)
        if is_don:
            don_choice = target_id
            don_id = mid

    if not votes:
        return None, None

    highest = max(votes.values())
    leaders = [target_id for target_id, total in votes.items() if total == highest]
    if len(leaders) == 1:
        target_id = leaders[0]
    elif don_choice in leaders:
        target_id = don_choice
    else:
        # Without the Don's decisive ballot, a split family makes no kill.
        return None, None

    executors = voters_by_target[target_id]
    # The living Don executes the family verdict even when outvoted.
    executor_id = next((pid for pid, p in game["players"].items()
                        if p.get("alive") and p.get("role") == ROLE_DON
                        and pid not in blocked_ids and pid != target_id), None)
    if executor_id is None:
        executor_id = random.choice(executors)
    return target_id, executor_id


def _apparent_team(game, target_id, lawyer_target_id=None):
    if target_id == lawyer_target_id:
        return "town"
    target = game["players"].get(target_id)
    if not target:
        return "unknown"
    return role_team(target.get("role"))


async def resolve_night(chat_id):
    if chat_id not in games:
        return
    game = games[chat_id]
    if game["phase"] != "night" or game.get("night_resolution_started"):
        return
    game["night_resolution_started"] = True
    record_night_participation(game)
    await cancel_timer(game)
    game["phase"] = "resolving"
    await runtime.cancel_phase_notifications(chat_id)
    await close_phase_prompts(game, "night")
    na = game["night_actions"]

    combat_notices=[]
    # One short wallet transaction section keeps previews and consumables consistent
    # when the same person participates in more than one group. No Telegram IO here.
    async with owner.ECONOMY_LOCK:
        valid_hooker_visits = night_rules.effective_hooker_visits(
            game, na, _choose_mafia_target, game_cfg(game), {uid:users.get(uid,{}) for uid in game["players"]})
        blocked_ids = set(valid_hooker_visits.values())

        mafia_target_id, mafia_executor_id = _choose_mafia_target(game, na, blocked_ids)

        # TrueMafia: the Don executes the family verdict. If a surviving Hooker successfully
        # blocks the Don, the mafia killing action is cancelled for the whole family.
        alive_don_id = next((pid for pid, p in game["players"].items() if p.get("alive") and p.get("role") == ROLE_DON), None)
        if alive_don_id in blocked_ids:
            mafia_target_id = None
            mafia_executor_id = None

        doctor_target_id = None
        doctor_id = None
        for did in expected_actors(game, "doctor"):
            if did in blocked_ids:
                continue
            tid = na.get("doctor", {}).get(did)
            if tid:
                doctor_id, doctor_target_id = did, tid
                if tid == did:
                    game["players"][did]["self_heal_used"] = True
                break

        maniac_target_id = None
        maniac_id = None
        for mid in expected_actors(game, "maniac"):
            if mid in blocked_ids:
                continue
            tid = na.get("maniac", {}).get(mid)
            if tid and tid != mid:
                maniac_id, maniac_target_id = mid, tid
                break

        detective_id = None
        detective_target_id = None
        detective_mode = None
        for did in expected_actors(game, "detective"):
            if did in blocked_ids:
                continue
            tid = na.get("detective", {}).get(did)
            if tid and tid != did:
                detective_id = did
                detective_target_id = tid
                detective_mode = game.get("detective_modes", {}).get(did, "check")
                break


        lawyer_id = None
        lawyer_target_id = None
        for lid in expected_actors(game, "lawyer"):
            if lid in blocked_ids:
                continue
            tid = na.get("lawyer", {}).get(lid)
            if tid:
                lawyer_id, lawyer_target_id = lid, tid
                break
        game["lawyer_protect_target"] = lawyer_target_id

        guard_id = None
        guard_target_id = None
        for bid in expected_actors(game, "bodyguard"):
            if bid in blocked_ids:
                continue
            tid = na.get("bodyguard", {}).get(bid)
            if tid and tid != bid:
                guard_id, guard_target_id = bid, tid
                break

        attacks = []
        if mafia_target_id:
            attacks.append(("mafia", mafia_target_id))
        if maniac_target_id:
            attacks.append(("maniac", maniac_target_id))
        if detective_mode == "shoot" and detective_target_id:
            attacks.append(("commissioner", detective_target_id))

        # Build the visit map for Hobo. Mafia has one actual executor; roles are never revealed.
        visits = {}
        def add_visit(actor_id, target_id):
            if actor_id and target_id and actor_id != target_id:
                visits.setdefault(target_id, []).append(actor_id)
        add_visit(mafia_executor_id, mafia_target_id)
        add_visit(doctor_id, doctor_target_id)
        if detective_id and detective_target_id:
            add_visit(detective_id, detective_target_id)
        add_visit(maniac_id, maniac_target_id)
        for hid, tid in valid_hooker_visits.items():
            add_visit(hid, tid)
        add_visit(lawyer_id, lawyer_target_id)
        add_visit(guard_id, guard_target_id)
        for jid in expected_actors(game, "journalist"):
            if jid in blocked_ids:
                continue
            pair = na.get("journalist", {}).get(jid)
            if isinstance(pair, (tuple, list)) and len(pair) == 2:
                add_visit(jid, pair[0]); add_visit(jid, pair[1])

        killed_this_night = []
        death_sources = {}
        attack_counts = {}
        for source, tid in attacks:
            attack_counts[tid] = attack_counts.get(tid, 0) + 1

        guard_protected_targets = set()
        guard_was_alive = bool(guard_id and game["players"].get(guard_id, {}).get("alive"))
        doctor_saved_targets = set()
        kamikaze_revenge = []
        for source, original_target_id in attacks:
            target_id = original_target_id
            if guard_was_alive and guard_target_id == original_target_id:
                # The client's EVERY bullet is intercepted, even simultaneous shots.
                # The Bodyguard sacrifices themselves; ordinary shields/healing do
                # not prevent the explicitly requested sacrifice mechanic.
                guard_protected_targets.add(original_target_id)
                guard = game["players"][guard_id]
                guard["alive"] = False
                if guard not in killed_this_night:
                    killed_this_night.append(guard)
                    death_sources[guard_id] = "bodyguard"
                continue
            target = game["players"].get(target_id)
            if not target or not target.get("alive"):
                if target and target in killed_this_night and target.get("role") == ROLE_KAMIKAZE:
                    shooter = {"mafia": mafia_executor_id, "maniac": maniac_id, "commissioner": detective_id}.get(source)
                    if shooter and shooter != target_id:
                        kamikaze_revenge.append((target_id, shooter))
                continue

            saved = False
            target_profile = get_user(target_id, target["name"])

            # TrueMafia: purchased Protection is consumed by the bullet before the Doctor can matter.
            if (
                game_cfg(game).get("buffs", True)
                and not target.get("shield_used", False)
                and target_profile.get("protection", 0) > 0
            ):
                await safe_economy.adjust_locked(sys.modules[__name__],target_id,protection=-1)
                target["shield_used"] = True
                saved = True
                combat_notices.append((target_id,"🛡 ЗАЩИТА СРАБОТАЛА!\n\nЗащита приняла удар на себя. (Защита: -1)"))

            if not saved and doctor_target_id == target_id:
                saved = True
                doctor_saved_targets.add(target_id)

            # Configurable project approximation, NOT an officially verified TrueMafia
            # survival probability. Defaults to 50%, independently on each attack.
            if not saved and target.get("role") == ROLE_LUCKY:
                chance = max(0.0, min(1.0, float(game_cfg(game).get("lucky_survival_chance", 0.5))))
                if random.random() < chance:
                    saved = True
                    combat_notices.append((target_id,"🤞 Тебе повезло! Ты пережил нападение."))

            if saved:
                continue

            target["alive"] = False
            if target not in killed_this_night:
                killed_this_night.append(target)
            death_sources[target_id] = source
            if target.get("role") == ROLE_KAMIKAZE:
                # A KAMIKAZE shot at night explodes automatically. In particular,
                # a Commissioner shooting Kamikaze dies in the same night.
                shooter = {"mafia": mafia_executor_id, "maniac": maniac_id,
                           "commissioner": detective_id}.get(source)
                if shooter and shooter != target_id:
                    kamikaze_revenge.append((target_id, shooter))

        for kamikaze_id, shooter_id in kamikaze_revenge:
            shooter = game["players"].get(shooter_id)
            if shooter and shooter.get("alive"):
                shooter["alive"] = False
                killed_this_night.append(shooter)
                death_sources[shooter_id] = "kamikaze"

    for recipient,notice in combat_notices:
        try:await send_localized_message(recipient,notice)
        except Exception:logging.getLogger("mafia.runtime").exception("Combat notice failed: user=%s",recipient)
    if mafia_target_id:
        mafia_target_player = game["players"].get(mafia_target_id)
        if mafia_target_player:
            mafia_result_text = (
                "<b>Голосование мафии завершено</b>\n"
                f"Мафия выбрала целью {mafia_target_player['name']}. Итог атаки будет известен утром."
            )
            for mafia_id in expected_actors(game, "mafia"):
                try:
                    await send_localized_message(mafia_id, mafia_result_text, parse_mode="HTML")
                except Exception:
                    pass


    if game_cfg(game).get("action_notifications", True):
        for hid, target_id in valid_hooker_visits.items():
            text = {"ru": '\"Ты со мною забудь обо всём...\", — пела Любовница',
                    "kk": '\"Менімен бәрін ұмыт...\", — деп ән салды Көңілдес',
                    "en": '\"Forget everything with me...\", sang the Lover'}.get(game_lang(game), "The Lover visited you.")
            try:
                await bot.send_message(target_id, text)
            except Exception as exc:
                logging.getLogger("mafia.runtime").warning("Hooker notice failed: user=%s error=%s", target_id, type(exc).__name__)

    # Separate private bubbles for the Doctor's visit vs a successful save.
    # A visit alone must never be described as a successful rescue.
    if game_cfg(game).get("action_notifications", True):
        if doctor_target_id is not None:
            doctor_saved = doctor_target_id in doctor_saved_targets
            doctor_notice = {
                "ru": ("👨🏼‍⚕️ Доктор вылечил тебя" if doctor_saved else "👨🏼‍⚕️ Доктор приходил к тебе в гости"),
                "kk": ("👨🏼‍⚕️ Дәрігер сені емдеп құтқарды" if doctor_saved else "👨🏼‍⚕️ Дәрігер саған қонаққа келді"),
                "en": ("👨🏼‍⚕️ The Doctor saved you" if doctor_saved else "👨🏼‍⚕️ The Doctor visited you"),
            }.get(game_lang(game), "👨🏼‍⚕️ The Doctor saved you" if doctor_saved else "👨🏼‍⚕️ The Doctor visited you")
            try:
                await bot.send_message(doctor_target_id, doctor_notice)
            except Exception as exc:
                print(f"[DOCTOR TARGET NOTICE] user={doctor_target_id}: {type(exc).__name__}")
        for protected_id in guard_protected_targets:
            try:
                guard_notice = {
                    "kk": "🛡 Оққағар сені осы түні оқтан қорғады.",
                    "ru": "🛡 Телохранитель защитил тебя от нападения этой ночью.",
                    "en": "🛡 The Bodyguard protected you from an attack tonight.",
                }.get(game_lang(game), "🛡 The Bodyguard protected you from an attack tonight.")
                await bot.send_message(protected_id, guard_notice)
            except Exception as exc:
                print(f"[BODYGUARD TARGET NOTICE] user={protected_id}: {type(exc).__name__}")

    # Always tell Doctor whether their action was applied, even if nobody attacked.
    for did in expected_actors(game, "doctor"):
        target_id = na.get("doctor", {}).get(did)
        if not target_id:
            continue
        if did in blocked_ids:
            result = "💃 Тебя заблокировали. Лечение не состоялось."
        elif doctor_target_id == target_id:
            helped = target_id in doctor_saved_targets
            attacked = any(tid == target_id for _, tid in attacks)
            outcome = ("На пациента нападали, лечение помогло." if helped else
                       "На пациента нападали, но лечение не понадобилось." if attacked else
                       "На пациента этой ночью не нападали.")
            result = f"👨🏼‍⚕️ Ты вылечил {get_name(game, target_id)}. {outcome}"
        else:
            result = "👨🏼‍⚕️ Лечение не состоялось."
        try:
            await send_localized_message(did, result)
        except Exception:
            pass

    # Commissioner check: exact role, except Lawyer/Documents can mask the target.
    if detective_id and detective_target_id and detective_mode == "check":
        target = game["players"].get(detective_target_id)
        if target:
            target_profile = get_user(detective_target_id, target["name"])
            masked = detective_target_id == lawyer_target_id
            if (
                not masked
                and game_cfg(game).get("buffs", True)
                and not target.get("documents_used", False)
                and await safe_economy.try_consume(sys.modules[__name__],detective_target_id,"documents")
            ):
                target["documents_used"] = True
                if target.get("role") == ROLE_SUICIDE:
                    result = ROLE_NAMES.get(ROLE_MAFIA, "Мафия")
                else:
                    result = ROLE_NAMES.get(ROLE_TOWNIE, "Мирный житель")
                masked = True
            if not masked:
                result = ROLE_NAMES.get(target.get("role"), target.get("role"))
            elif detective_target_id == lawyer_target_id:
                result = ROLE_NAMES.get(ROLE_TOWNIE, "Мирный житель")
            lang = game_lang(game)
            labels = {"ru": ("🕵🏻 РЕЗУЛЬТАТ ПРОВЕРКИ", "Игрок", "Роль"),
                      "kk": ("🕵🏻 ТЕКСЕРУ НӘТИЖЕСІ", "Ойыншы", "Рөл"),
                      "en": ("🕵🏻 CHECK RESULT", "Player", "Role")}.get(lang, ("🕵🏻 CHECK RESULT", "Player", "Role"))
            # The apparent role already reflects Lawyer/Documents masking.
            apparent_role = next((role for role, label in ROLE_NAMES.items() if label == result), target.get("role"))
            check_text = (f"{labels[0]}\n\n{labels[1]}: {mention(detective_target_id, stable_player_label(game, detective_target_id))}"
                          f"\n\n{labels[2]}: {esc(role_name(apparent_role, lang))}")
            try:
                await bot.send_message(detective_id, check_text, parse_mode="HTML")
            except Exception:
                logging.getLogger("mafia.runtime").warning("Commissioner report delivery failed: %s", detective_id)
            if game_cfg(game).get("action_notifications", True):
                try:
                    lang = game_lang(game)
                    visit_text = {
                        "kk": "🕵🏻 Комиссар Каттани сені тексеруге келді...",
                        "ru": "🕵🏻 Комиссар Каттани заглянул к тебе с проверкой...",
                        "en": "🕵🏻 Commissioner Cattani came to check your role...",
                    }.get(lang)
                    if visit_text is None:
                        visit_text = await auto_translate("Commissioner Cattani came to check your role...", lang)
                    await bot.send_message(detective_target_id, visit_text)
                except Exception:
                    pass
            for sergeant in alive_by_role(game, ROLE_SERGEANT):
                sid = get_player_id(game, sergeant)
                if sid in blocked_ids:
                    continue
                try:
                    await bot.send_message(sid, {"ru": "👮🏼‍♂️ ДАННЫЕ ОТ КОМИССАРА КАТТАНИ", "kk": "👮🏼‍♂️ КОМИССАР КАТТАНИДЕН АҚПАРАТ", "en": "👮🏼‍♂️ COMMISSIONER REPORT"}.get(game_lang(game), "👮🏼‍♂️ COMMISSIONER REPORT") + "\n\n" + check_text, parse_mode="HTML")
                except Exception:
                    pass

    # Hobo watches one target and sees visitor names, never their roles.
    for hid in expected_actors(game, "hobo"):
        if hid in blocked_ids:
            continue
        observed_id = na.get("hobo", {}).get(hid)
        if not observed_id:
            continue
        hobo = game["players"].get(hid)
        if not hobo or not hobo.get("alive"):
            continue
        guests = [pid for pid in visits.get(observed_id, []) if pid != hid]
        names = [get_name(game, pid) for pid in dict.fromkeys(guests)]
        text = f"🧙🏼‍♂️ НАБЛЮДЕНИЕ\n\nТы следил(а) за {get_name(game, observed_id)}.\n\n"
        text += ("Гости этой ночью: " + ", ".join(names)) if names else "К нему этой ночью никто не приходил."
        try:
            await send_localized_message(hid, text)
        except Exception:
            pass

    # Inform blocked actors without changing their submitted choices or outcomes.
    for blocked_id in blocked_ids:
        if game["players"].get(blocked_id, {}).get("role") != ROLE_DOCTOR:
            try:
                await send_localized_message(blocked_id, "💃 Тебя заблокировали. Ночное действие не состоялось.")
            except Exception:
                pass
    if game_cfg(game).get("action_notifications", True):
        for action, choices, notice in (
            ("hobo", na.get("hobo", {}), "🧙🏼‍♂️ Бомж наблюдал за твоим домом этой ночью."),
            ("lawyer", {lawyer_id: lawyer_target_id} if lawyer_id else {}, "👨🏼‍💼 Адвокат приходил к тебе этой ночью."),
        ):
            for actor_id, target_id in choices.items():
                if actor_id in blocked_ids or not target_id:
                    continue
                try:
                    await send_localized_message(target_id, notice)
                except Exception:
                    pass

    # Journalist compares two teams. Lawyer/Documents can make a target look peaceful.
    journalist_reports = []
    for jid, pair in na.get("journalist", {}).items():
        journalist = game["players"].get(jid)
        if not journalist or journalist.get("role") != ROLE_JOURNALIST or jid in blocked_ids:
            continue
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            continue
        a, b = pair
        masked_by_docs = set()
        if game_cfg(game).get("buffs", True):
            for tid in (a, b):
                target = game["players"].get(tid)
                if not target or tid == lawyer_target_id:
                    continue
                profile = get_user(tid, target["name"])
                if not target.get("documents_used", False) and await safe_economy.try_consume(sys.modules[__name__],tid,"documents"):
                    target["documents_used"] = True
                    masked_by_docs.add(tid)
        team_a = "town" if a in masked_by_docs else _apparent_team(game, a, lawyer_target_id)
        team_b = "town" if b in masked_by_docs else _apparent_team(game, b, lawyer_target_id)
        same = team_a == team_b and team_a in ("town", "mafia")
        result = "🤝 Они заодно." if same else "⚔️ Они по разные стороны."
        report = f"📰 РЕЗУЛЬТАТ РАССЛЕДОВАНИЯ\n\n{get_name(game, a)} ↔ {get_name(game, b)}\n\n{result}"
        try:
            await send_localized_message(jid, report)
        except Exception:
            pass
        if game_cfg(game).get("action_notifications", True):
            for observed_id in (a, b):
                try:
                    await send_localized_message(
                        observed_id,
                        "🔎 Кто-то сильно заинтересовался твоей ролью..."
                    )
                except Exception:
                    pass
        journalist_reports.append((get_name(game, a), get_name(game, b), same, jid))
    game["journalist_reports"] = journalist_reports

    # Hooker's surviving victim is inactive for the whole following day.
    hooked_day = set()
    for hid, tid in valid_hooker_visits.items():
        hooker = game["players"].get(hid)
        target = game["players"].get(tid)
        if hooker and hooker.get("alive") and target and target.get("alive") and tid != doctor_target_id:
            hooked_day.add(tid)
            if game_cfg(game).get("mute_hooker", True):
                await set_member_muted(chat_id, tid, True)
    game["hooked_day"] = hooked_day

    if game_cfg(game).get("show_targets", False):
        lines=[]
        for action,choices in na.items():
            for actor_id,target in choices.items():
                if actor_id in blocked_ids or not target:
                    continue
                targets = target if isinstance(target,(tuple,list)) else (target,)
                lines.append(f"{mention(actor_id,stable_player_label(game,actor_id))} → " + ", ".join(mention(tid,stable_player_label(game,tid)) for tid in targets if tid in game["players"]))
        if lines:
            await bot.send_message(chat_id,"🎯\n"+"\n".join(lines),parse_mode="HTML")

    game["night_deaths"] = killed_this_night
    game["night_death_sources"] = death_sources
    await report_private_night_event(
        game, chat_id, 0, "night_result",
        tuple(pid for p in killed_this_night if (pid := get_player_id(game, p)) is not None),
        event_key="result",
    )

    for dead in killed_this_night:
        dead_id = get_player_id(game, dead)
        if dead_id:
            await send_death_notice(game, dead_id)
            if dead_id == guard_id and guard_protected_targets:
                # Separate message AFTER the standard death notice.
                client = stable_player_label(game, guard_target_id)
                text = {
                    "kk": f"🛡 Сіз {client} үшін өз денеңізді қалқан еттіңіз. Жұмыс орындалды.",
                    "ru": f"🛡 Ты прикрыл собой {client}. Работа выполнена.",
                    "en": f"🛡 You shielded {client} with your body. Mission complete.",
                }.get(game_lang(game), f"🛡 You shielded {client} with your body. Mission complete.")
                try:
                    await bot.send_message(dead_id, text)
                except Exception as exc:
                    print(f"[BODYGUARD SACRIFICE NOTICE] user={dead_id}: {type(exc).__name__}")
    if game_cfg(game).get("mute_dead", True):
        for dead in killed_this_night:
            dead_id = get_player_id(game, dead)
            if dead_id:
                await set_member_muted(chat_id, dead_id, True)

    await promote_sergeant_if_needed(game)
    await promote_mafia_if_needed(game)
    record_completed_night(game, blocked_ids)
    await eliminate_inactive_players(chat_id, game)
    await asyncio.sleep(2)
    await morning_phase(chat_id)


# =========================================================
# MORNING
# =========================================================

# Do not send death announcements through localize_game_text(): the translator
# must never touch Telegram usernames or HTML mention links.
MORNING_KILLER_ROLES = {
    "mafia": ROLE_DON,           # True Mafia announces the mafia hit as Don
    "commissioner": ROLE_DETECTIVE,
    "maniac": ROLE_MANIAC,
}


async def build_night_death_message(game, player, player_id):
    lang = game_lang(game)
    role = player.get("role", ROLE_TOWNIE)
    # Keep the player's REAL Telegram nickname and clickable Telegram ID.
    player_name = mention(player_id, stable_player_label(game, player_id)) if player_id else f"<b>{esc(player.get('name', 'Игрок'))}</b>"

    if lang == "kk":
        beginning, ending, visitor_phrase = "Түнде", "аяусыз өлтірілген болды...", "Оған {role} кіріп шықты деседі"
    elif lang == "ru":
        beginning, ending, visitor_phrase = "Ночью", "был жестоко убит...", "Говорят, к нему заходил {role}"
    elif lang == "en":
        beginning, ending, visitor_phrase = "During the night", "was brutally killed...", "They say {role} visited the victim"
    else:
        # Translate only static fragments. Never pass player names, links or
        # dynamic roles to a machine translator.
        beginning = await auto_translate("Ночью", lang)
        ending = await auto_translate("был жестоко убит...", lang)
        visitor_phrase = await auto_translate("Говорят, к нему заходил", lang)
        if not beginning or beginning == "Ночью":
            beginning = "During the night"
        if not ending or ending == "был жестоко убит...":
            ending = "was brutally killed..."

    if game_cfg(game).get("show_roles", True):
        if lang == "kk" and role == ROLE_TOWNIE:
            victim_role = "👨🏼 Бейбіт тұрғын"
        else:
            victim_role = role_name(role, lang)
            if lang not in ("ru", "kk", "en"):
                victim_role = await auto_translate(role_name(role, "ru"), lang)
        text = f"{beginning} {esc(victim_role)} {player_name} {ending}"
    else:
        text = f"{beginning} {player_name} {ending}"

    source = game.get("night_death_sources", {}).get(player_id)
    if source == "kamikaze":
        explosion = {
            "kk": "Оған 💣 Камикадзе кіріп шықты деседі",
            "ru": "Говорят, к нему заходил 💣 Камикадзе",
            "en": "💣 Killed by the Kamikaze explosion.",
        }.get(lang, "💣 Killed by the Kamikaze explosion.")
        text += "\n" + explosion
    elif source == "bodyguard":
        text += "\n" + {
            "kk": "🛡 Қорғаған ойыншы үшін өзін құрбан етті.",
            "ru": "🛡 Погиб, закрыв собой подопечного.",
            "en": "🛡 Died shielding their client.",
        }.get(lang, "🛡 Died shielding their client.")
    killer_role = MORNING_KILLER_ROLES.get(source)
    if killer_role:
        if lang == "kk":
            killer_label = {"mafia": "🤵🏻 Дон", "commissioner": "🕵🏻 Комиссар Каттани", "maniac": "🔪 Маньяк"}[source]
            text += "\n" + visitor_phrase.format(role=esc(killer_label))
        else:
            killer_label = role_name(killer_role, lang)
            if lang not in ("ru", "en"):
                killer_label = await auto_translate(role_name(killer_role, "ru"), lang)
            if lang in ("ru", "en"):
                text += "\n" + visitor_phrase.format(role=esc(killer_label))
            else:
                text += f"\n{visitor_phrase} {esc(killer_label)}"
    return text


async def morning_phase(chat_id):
    if chat_id not in games:
        return

    game = games[chat_id]
    game["phase"] = "morning"
    await clear_day_mutes(chat_id, game)

    await send_morning_banner(chat_id, game)
    game["day"] += 1

    deaths = game.get("night_deaths") or []

    if deaths:
        for player in deaths:
            pid = get_player_id(game, player)
            base = await build_night_death_message(game, player, pid)
            # Bypass the general translator: names and HTML links stay intact.
            await bot.send_message(
                chat_id, base, parse_mode="HTML",
                protect_content=game_cfg(game).get("protect_content", False),
            )
    else:
        await bot.send_message(chat_id, await game_phrase(game, "night_empty"))

    reports = game.get("journalist_reports") or []
    if game_cfg(game).get("journalist_article", True):
        for name_a, name_b, same, journalist_id in reports:
            suffix = ""
            journalist = game["players"].get(journalist_id)
            if journalist and not journalist.get("alive"):
                suffix = "\n<i>Материал опубликован посмертно.</i>"
            verdict = "заодно" if same else "по разные стороны"
            await send_localized_message(
                chat_id,
                f"📰 <b>Статья Журналиста:</b> {esc(name_a)} и {esc(name_b)} — {verdict}.{suffix}",
                parse_mode="HTML",
            )

    if await check_winner(chat_id):
        return

    alive_count = len(alive_players(game))
    lang = game_lang(game)
    summary_labels = {
        "kk": ("Олардың кейбіреулері:", "Барлығы: {count} адам.", "Дауыс беру басталады. Уақыт: 60 секунд."),
        "ru": ("Среди них:", "Всего: {count} игроков.", "Начинается голосование. Время: 60 секунд."),
        "en": ("Among them:", "Total: {count} players.", "Voting starts now. Time: 60 seconds."),
    }
    a, b, c = summary_labels.get(lang, summary_labels["en"])
    roster = (alive_roster_text(game) + f"\n\n<b>{a}</b>\n" + role_summary_text(game)
              + f"\n<b>{b.format(count=alive_count)}</b>\n\n{c}")
    await bot.send_message(chat_id, roster, parse_mode="HTML")

    await voting_phase(chat_id)


# =========================================================
# DISCUSSION
# =========================================================

# =========================================================
# VOTING KEYBOARD
# =========================================================

def voting_keyboard(game, voter_id=None):
    builder = InlineKeyboardBuilder()
    for player_id, player in game["players"].items():
        if not player["alive"] or player_id == voter_id:
            continue
        builder.button(
            text=stable_player_label(game, player_id),
            callback_data=f"vote:{player_id}:{game['round_id']}:{game['chat_id']}"
        )
    if game_cfg(game).get("skip_voting", False):
        builder.button(text=ui_label(game_lang(game), "🚫 Пропустить голос"), callback_data=f"vote:0:{game['round_id']}:{game['chat_id']}")
    builder.adjust(1)
    return builder.as_markup()


# =========================================================
# VOTING
# =========================================================

async def voting_phase(chat_id):
    if chat_id not in games:
        return

    game = games[chat_id]
    if game.get("phase") == "voting":
        return
    await cancel_timer(game)
    game["phase"] = "voting"
    game["round_id"] += 1
    current_round = game["round_id"]
    game["votes"] = {}
    game["voting_delivery_failed"] = False
    # One short translation at phase start, never per vote callback.
    game["public_vote_phrase"] = await prepare_public_vote_phrase(game)

    voting_seconds = VOTING_TIME

    game["public_votes_message_id"] = None

    voting_builder = InlineKeyboardBuilder()
    if BOT_USERNAME:
        label = {"kk": "Дауыс беру", "ru": "Голосовать", "en": "Vote"}.get(game_lang(game), "Vote")
        voting_builder.button(text=label, url=f"https://t.me/{BOT_USERNAME}")
    await bot.send_message(
        chat_id, await game_phrase(game, "voting", seconds=voting_seconds),
        parse_mode="HTML", reply_markup=voting_builder.as_markup() if BOT_USERNAME else None,
    )

    async def send_voting_menu(item):
        voter_id, voter = item
        if chat_id not in games or game.get("phase") != "voting" or game.get("round_id") != current_round:
            return
        if not voter.get("alive") or voter_id in game.get("hooked_day", set()):
            return
        try:
            sent_prompt = await bot.send_message(
                voter_id,
                await game_phrase(game, "vote_menu"),
                reply_markup=voting_keyboard(game, voter_id=voter_id),
            )
            track_phase_prompt(game, sent_prompt, "voting")
            if game.get("phase") != "voting" or game.get("round_id") != current_round:
                await close_phase_prompts(game, "voting")
        except Exception as exc:
            game["voting_delivery_failed"] = True
            print(f"[VOTING DELIVERY] user={voter_id}: {type(exc).__name__}")
    delivered = await run_limited(list(game["players"].items()), send_voting_menu)
    if game.get("voting_delivery_failed"):
        await runtime.abort(chat_id, "voting menu delivery failed")
        return
    game["voting_deadline"] = time.time()+voting_seconds
    start_timer(game, voting_timeout(chat_id, current_round))


# This cache contains only the fixed sentence fragment, NEVER player names.
# All 32 supported chat languages share the same voting UI layout and real
# Telegram ID links. For other languages translate only static words once.
PUBLIC_VOTE_PHRASE_CACHE = {
    "ru": "отдал(а) свой голос за",
    "kk": "өз дауысын",
    "en": "voted for",
}

async def prepare_public_vote_phrase(game):
    lang = game_lang(game)
    if lang in PUBLIC_VOTE_PHRASE_CACHE:
        return PUBLIC_VOTE_PHRASE_CACHE[lang]
    phrase = await auto_translate("отдал свой голос за", lang)
    if not phrase or re.search(r"ZX(?:PLAYERNAME|HTML)TOKEN", phrase):
        phrase = "voted for"
    PUBLIC_VOTE_PHRASE_CACHE[lang] = phrase
    return phrase


# =========================================================
# VOTE CALLBACK
# =========================================================

@dp.callback_query(lambda c: (c.data and c.data.startswith("vote:")))
async def vote_player(callback: CallbackQuery):

    parts = callback.data.split(":")

    if len(parts) not in (3, 4):
        await localized_callback_answer(callback, "❌ Ошибка голосования.", show_alert=True)
        return

    try:
        target_id = int(parts[1])
        round_id = int(parts[2])
        encoded_chat_id = int(parts[3]) if len(parts) == 4 else None
    except ValueError:
        await localized_callback_answer(callback, "❌ Ошибка.", show_alert=True)
        return

    user_id = callback.from_user.id

    game_chat_id = encoded_chat_id
    game = games.get(encoded_chat_id) if encoded_chat_id is not None else None
    if game is None:
        callback_chat_id = callback.message.chat.id if callback.message else None
        if callback_chat_id in games and user_id in games[callback_chat_id]["players"]:
            game_chat_id = callback_chat_id
            game = games[callback_chat_id]
        else:
            for chat_id, current_game in games.items():
                if user_id in current_game["players"]:
                    game_chat_id = chat_id
                    game = current_game
                    break

    if game is None:
        await reject_expired_choice(callback)
        return

    if game["phase"] != "voting":
        await reject_expired_choice(callback, game)
        return

    if round_id != game["round_id"]:
        await reject_expired_choice(callback, game)
        return

    if not prompt_is_current(game, callback.message, "voting"):
        await reject_expired_choice(callback, game)
        return
    if time.time() > game.get("voting_deadline", float("inf")):
        await reject_expired_choice(callback, game)
        return
    player = game["players"].get(user_id)
    if player and callback.from_user:
        # Restore the authoritative Telegram name on every vote.
        player["name"] = callback.from_user.full_name
        player["username"] = callback.from_user.username

    if not player or not player["alive"]:
        await localized_callback_answer(callback, "💀 Ты мёртв.", show_alert=True)
        return

    if user_id in game.get("hooked_day", set()):
        await localized_callback_answer(callback, "💃 Ты провёл(а) сутки с Любовницей и сегодня не можешь голосовать.", show_alert=True)
        return

    if user_id in game["votes"]:
        await localized_callback_answer(callback, "❌ Ты уже проголосовал.", show_alert=True)
        return

    if target_id == 0:
        if not game_cfg(game).get("skip_voting", False):
            await localized_callback_answer(callback, "❌ Пропуск голосования отключён.", show_alert=True)
            return
        game["votes"][user_id] = 0
        mark_player_active(game, user_id)
        complete_phase_prompt(game, callback.message)
        await safe_edit_message(callback.message, "🚫 Ты пропустил голос.")
        await localized_callback_answer(callback, "✅ Ты пропустил голос.")
        await try_resolve_voting(game_chat_id)
        return

    target = game["players"].get(target_id)

    if not target or not target["alive"]:
        await localized_callback_answer(callback, "❌ Этот игрок уже недоступен.", show_alert=True)
        return

    if target_id == user_id:
        await localized_callback_answer(callback, "❌ Нельзя голосовать за себя.", show_alert=True)
        return

    await fast_ack(callback, "Голос принят")
    game["votes"][user_id] = target_id
    mark_player_active(game, user_id)
    complete_phase_prompt(game, callback.message)

    await safe_edit_message(
        callback.message,
        f"✅ Голос принят.\n\nТвой выбор: {stable_player_label(game, target_id)}",
    )

    if not game_cfg(game).get("secret_voting", False):
        runtime.schedule_votes(game_chat_id)
    await try_resolve_voting(game_chat_id)


# =========================================================
# VOTING CHECK
# =========================================================

async def try_resolve_voting(chat_id):

    if chat_id not in games:
        return

    game = games[chat_id]

    if game["phase"] != "voting":
        return

    alive_ids = [pid for pid in alive_player_ids(game) if pid not in game.get("hooked_day", set())]

    for player_id in alive_ids:
        if player_id not in game["votes"]:
            return

    await resolve_voting(chat_id)


# =========================================================
# VOTING TIMEOUT
# =========================================================

async def voting_timeout(chat_id, round_id):

    if chat_id not in games:
        return
    game = games[chat_id]

    try:
        await asyncio.sleep(VOTING_TIME)
    except asyncio.CancelledError:
        return

    async with runtime.lock(chat_id):
        if chat_id not in games:
            return

        game = games[chat_id]

        if game["phase"] != "voting":
            return

        if game["round_id"] != round_id:
            return

        alive_ids = [pid for pid in alive_player_ids(game) if pid not in game.get("hooked_day", set())]

        missing = [pid for pid in alive_ids if pid not in game["votes"]]

        if missing:
            lang = game_lang(game)
            heading, footer = {
                "ru": ("⏱️ Время голосования закончилось.", "Их голоса учитываться не будут."),
                "kk": ("⏱️ Дауыс беру уақыты аяқталды.", "Олардың дауыстары есептелмейді."),
                "en": ("⏱️ Voting has ended.", "Their votes will not be counted."),
            }.get(lang, ("⏱️ Voting has ended.", "Their votes will not be counted."))
            label = {"ru": "Не проголосовали", "kk": "Дауыс бермегендер", "en": "Did not vote"}.get(lang, "Did not vote")
            names = "\n".join(f"• {mention(pid, stable_player_label(game, pid))}" for pid in missing)
            await bot.send_message(chat_id, f"{heading}\n\n❌ {label}: {len(missing)}\n{names}\n\n{footer}", parse_mode="HTML")

        await resolve_voting(chat_id)


# =========================================================
# RESOLVE VOTING
# =========================================================

async def resolve_voting(chat_id):
    if chat_id not in games:
        return
    game = games[chat_id]
    if game["phase"] != "voting":
        return

    await runtime.cancel_publication(chat_id,"votes")
    await cancel_timer(game)
    game["phase"] = "resolving_vote"
    record_day_participation(game)
    await close_phase_prompts(game, "voting")
    await runtime.publish_votes(chat_id, final=True)

    eligible = [pid for pid in alive_player_ids(game) if pid not in game.get("hooked_day", set())]
    skip_count = sum(1 for pid in eligible if game["votes"].get(pid) == 0)

    # TrueMafia skip-vote option: when a majority of eligible residents refuse to vote,
    # the daytime execution is cancelled.
    if eligible and skip_count > len(eligible) / 2:
        await send_localized_message(
            chat_id,
            f"🚫 Большинство жителей пропустило голосование ({skip_count}/{len(eligible)}).\n\nНикто не будет казнён."
        )
        await asyncio.sleep(2)
        await night_phase(chat_id)
        return

    vote_counts = {}
    for voter_id, target_id in game["votes"].items():
        if voter_id in eligible and target_id != voter_id and game["players"].get(target_id, {}).get("alive"):
            vote_counts[target_id] = vote_counts.get(target_id, 0) + (2 if game["players"].get(voter_id, {}).get("role") == ROLE_MAYOR else 1)

    if not vote_counts:
        await send_localized_message(chat_id, "🗳️ Никто не получил голосов.\n\nНикто не исключён.")
        await asyncio.sleep(2)
        await night_phase(chat_id)
        return

    max_votes = max(vote_counts.values())
    leaders = [tid for tid, count in vote_counts.items() if count == max_votes]
    if len(leaders) > 1:
        text = "🗳️ РЕЗУЛЬТАТ\n\n⚖️ НИЧЬЯ!\n\n"
        for target_id in leaders:
            text += f"👤 {get_name(game, target_id)} — {vote_counts[target_id]} голосов\n"
        text += "\n❌ Никто не был исключён."
        await send_localized_message(chat_id, text, parse_mode="HTML")
        await asyncio.sleep(3)
        await night_phase(chat_id)
        return

    candidate_id = leaders[0]
    # Screenshot behaviour: a separate, meaningful 👍/👎 confirmation vote.
    seconds = int(game_cfg(game)["timings"].get("confirmation", 10) or 10)
    await start_execution_confirmation(chat_id, candidate_id, seconds)


def vote_reaction_keyboard(game):
    b = InlineKeyboardBuilder()
    votes = game.get("vote_reactions", {"yes": set(), "no": set()})
    b.button(text=f"👍 {len(votes.get('yes', set()))}", callback_data=f"vote_react:yes:{game['chat_id']}")
    b.button(text=f"👎 {len(votes.get('no', set()))}", callback_data=f"vote_react:no:{game['chat_id']}")
    b.adjust(2)
    return b.as_markup()


@dp.callback_query(lambda c: c.data and c.data.startswith("vote_react:"))
async def vote_reaction(callback: CallbackQuery):
    try:
        _, choice, chat_text = callback.data.split(":")
        chat_id = int(chat_text)
        game = games.get(chat_id)
        if (not game or game.get("phase") != "resolving_vote"
                or callback.message.message_id != game.get("last_vote_result_id")):
            await callback.answer("Голосование завершено", show_alert=True)
            return
        uid = callback.from_user.id
        player = game.get("players", {}).get(uid)
        if not player or not player.get("alive") or uid in game.get("hooked_day", set()):
            await callback.answer("Голосовать могут только живые игроки", show_alert=True)
            return
        if choice not in ("yes", "no"):
            await callback.answer("Недоступная реакция", show_alert=True)
            return
        votes = game.setdefault("vote_reactions", {"yes": set(), "no": set()})
        votes["yes"].discard(uid)
        votes["no"].discard(uid)
        votes[choice].add(uid)
        await callback.answer("Реакция учтена")
        await callback.message.edit_reply_markup(reply_markup=vote_reaction_keyboard(game))
    except Exception as exc:
        print(f"[VOTE REACTION] {exc!r}")


def execution_confirmation_keyboard(game, voter_id=None):
    builder = InlineKeyboardBuilder()
    votes = game.get("execution_votes", {})
    yes = sum(1 for choice in votes.values() if choice == "yes")
    no = sum(1 for choice in votes.values() if choice == "no")
    builder.button(text=f"👍 {yes}", callback_data=f"confirm_exec:yes:{game['round_id']}:{game['chat_id']}")
    builder.button(text=f"👎 {no}", callback_data=f"confirm_exec:no:{game['round_id']}:{game['chat_id']}")
    builder.adjust(2)
    return builder.as_markup()


async def start_execution_confirmation(chat_id, candidate_id, seconds):
    if chat_id not in games:
        return
    game = games[chat_id]
    candidate = game["players"].get(candidate_id)
    if not candidate or not candidate.get("alive"):
        await night_phase(chat_id)
        return
    game["phase"] = "execution_confirmation"
    game["execution_candidate"] = candidate_id
    game["execution_votes"] = {}
    game["execution_resolution_started"] = False
    lang = game_lang(game)
    target = mention(candidate_id, stable_player_label(game, candidate_id))
    if lang == "kk":
        question = f"{target} ойыншысын дарға асуға келісесіз бе?"
    elif lang == "ru":
        question = f"Вы точно хотите линчевать {target}?"
    elif lang == "en":
        question = f"Do you really want to execute {target}?"
    else:
        question = f"Do you really want to execute {target}?"
    sent = await bot.send_message(
        chat_id, question, parse_mode="HTML", reply_markup=execution_confirmation_keyboard(game),
    )
    game["execution_message_id"] = sent.message_id
    game["execution_question"] = question
    game["confirmation_deadline"] = time.time()+seconds
    start_timer(game, execution_confirmation_timeout(chat_id, game["round_id"]))


@dp.callback_query(lambda c: (c.data and c.data.startswith("confirm_exec:")))
async def execution_confirmation_vote(callback: CallbackQuery):
    parts = callback.data.split(":")
    if len(parts) != 4:
        await callback.answer("Некорректное голосование", show_alert=True)
        return
    _, choice, round_text, chat_text = parts
    try:
        round_id, chat_id = int(round_text), int(chat_text)
    except ValueError:
        await callback.answer("Некорректное голосование", show_alert=True)
        return
    game = games.get(chat_id)
    if (not game or game.get("phase") != "execution_confirmation"
            or game.get("round_id") != round_id
            or game.get("execution_resolution_started")
            or not callback.message or callback.message.message_id != game.get("execution_message_id")):
        lang = game_lang(game) if game else get_lang(callback.from_user.id)
        await callback.answer({"kk": "⏱ Дауыс беру аяқталды", "ru": "⏱ Голосование завершено", "en": "⏱ Voting is over"}.get(lang, "⏱ Voting closed"))
        return
    if time.time() > game.get("confirmation_deadline",float("inf")):
        await callback.answer("⏱ Голосование завершено",show_alert=True)
        return
    uid = callback.from_user.id
    player = game["players"].get(uid)
    if not player or not player.get("alive") or uid in game.get("hooked_day", set()):
        await callback.answer("Голосуют только живые игроки", show_alert=True)
        return
    if choice not in ("yes", "no"):
        await callback.answer("Недопустимый выбор", show_alert=True)
        return
    # Only one choice per player, can change until the confirmation ends.
    game["execution_votes"][uid] = choice
    mark_player_active(game, uid)
    await callback.answer({"kk": "Дауыс қабылданды", "ru": "Голос учтён", "en": "Vote counted"}.get(game_lang(game), "Vote counted"))
    runtime.schedule_confirmation(chat_id)
    eligible = [pid for pid in alive_player_ids(game) if pid not in game.get("hooked_day", set())]
    if all(pid in game["execution_votes"] for pid in eligible):
        await resolve_execution_confirmation(chat_id)


async def execution_confirmation_timeout(chat_id, round_id):
    if chat_id not in games:
        return
    game = games[chat_id]
    try:
        await asyncio.sleep(int(game_cfg(game)["timings"].get("confirmation", 10) or 10))
    except asyncio.CancelledError:
        return
    async with runtime.lock(chat_id):
        if chat_id not in games:
            return
        game = games[chat_id]
        if game.get("phase") != "execution_confirmation" or game.get("round_id") != round_id:
            return
        await resolve_execution_confirmation(chat_id)


async def resolve_execution_confirmation(chat_id):
    if chat_id not in games:
        return
    game = games[chat_id]
    if game.get("phase") != "execution_confirmation" or game.get("execution_resolution_started"):
        return
    game["execution_resolution_started"] = True
    await runtime.cancel_publication(chat_id,"confirmation")
    await cancel_timer(game)
    mid = game.pop("execution_message_id", None)
    if mid:
        try:
            question = game.get("execution_question", "⚖️")
            closed = {"kk": "⏱ Дауыс беру аяқталды.",
                      "ru": "⏱ Голосование завершено.",
                      "en": "⏱ Voting has ended."}.get(game_lang(game), "⏱ Voting has ended.")
            await bot.edit_message_text(
                f"{question}\n\n{closed}",
                chat_id=chat_id, message_id=mid, parse_mode="HTML", reply_markup=None,
            )
        except Exception:
            try:
                await bot.edit_message_reply_markup(chat_id=chat_id, message_id=mid, reply_markup=None)
            except Exception:
                pass

    candidate_id = game.get("execution_candidate")
    votes = game.get("execution_votes", {})
    yes_votes = sum(1 for choice in votes.values() if choice == "yes")
    no_votes = sum(1 for choice in votes.values() if choice == "no")

    eligible=[uid for uid in alive_player_ids(game) if uid not in game.get("hooked_day",set())]
    percent=max(0,min(100,int(game_cfg(game).get("confirmation_quorum",0))))
    quorum_required=(len(eligible)*percent+99)//100
    quorum_ok=yes_votes+no_votes>=quorum_required
    if yes_votes <= no_votes or not quorum_ok:
        game["phase"] = "resolving_vote"
        game["execution_candidate"] = None
        lang = game_lang(game)
        suffix = {"kk": "❌ Дарға асу тоқтатылды.", "ru": "❌ Казнь отменена.", "en": "❌ Execution cancelled."}.get(lang, "❌ Execution cancelled.")
        if not quorum_ok:
            suffix += "\n" + {"ru":f"Не набран кворум: {yes_votes+no_votes}/{quorum_required}.",
                                 "kk":f"Кворум жиналмады: {yes_votes+no_votes}/{quorum_required}.",
                                 "en":f"Quorum not met: {yes_votes+no_votes}/{quorum_required}."}.get(lang,f"Quorum: {yes_votes+no_votes}/{quorum_required}.")
        await bot.send_message(chat_id, f"⚖️ {yes_votes} 👍 | {no_votes} 👎\n\n{suffix}")
        await asyncio.sleep(2)
        await night_phase(chat_id)
        return

    await execute_day_candidate(chat_id, candidate_id, yes_votes, no_votes)


async def execute_day_candidate(chat_id, eliminated_id, yes_votes, no_votes):
    if chat_id not in games:
        return
    game = games[chat_id]
    eliminated = game["players"].get(eliminated_id)
    if not eliminated or not eliminated.get("alive"):
        await night_phase(chat_id)
        return

    game["phase"] = "resolving_vote"
    game["execution_candidate"] = None
    eliminated["alive"] = False
    if game_cfg(game).get("mute_dead", True):
        await set_member_muted(chat_id, eliminated_id, True)

    lang = game_lang(game)
    voter_name = mention(eliminated_id, stable_player_label(game, eliminated_id))
    if lang == "kk":
        text = (f"<b>Күндізгі дауыс беру нәтижесі:</b>\n"
                f"{yes_votes} 👍 | {no_votes} 👎\n\n{voter_name} дарға асылды.")
    elif lang == "ru":
        text = (f"<b>Результат дневного голосования:</b>\n"
                f"{yes_votes} 👍 | {no_votes} 👎\n\n{voter_name} казнён(а).")
    else:
        text = (f"<b>Day voting results:</b>\n"
                f"{yes_votes} 👍 | {no_votes} 👎\n\n{voter_name} was executed.")
    if lang not in ("kk", "ru", "en"):
        text = await localize_game_text(game, text)
    await bot.send_message(chat_id, text, parse_mode="HTML")
    if game_cfg(game).get("show_roles", True):
        # A separate Telegram bubble, not a continuation of the vote tally.
        await bot.send_message(
            chat_id, f"{voter_name} — {esc(role_name(eliminated['role'], lang))}",
            parse_mode="HTML",
        )
    game["last_vote_result_id"] = None
    game["vote_reactions"] = {"yes": set(), "no": set()}

    # Suicide has a personal win, but TrueMafia continues the match for everyone else.
    # A lynched player may subscribe to the next round, but cannot act anymore.
    try:
        user_lang = get_lang(eliminated_id)
        death_note = {
            "kk": "💀 Сені күндізгі дауыс беруде дарға асты.\nКелесі ойын басталғанда хабарлайын ба?",
            "ru": "💀 Тебя линчевали на дневном собрании.\nОповестить о начале новой игры?",
            "en": "💀 You were executed in the daytime vote.\nNotify you about the next game?",
        }.get(user_lang, "💀 You were executed. Notify you about the next game?")
        b = InlineKeyboardBuilder()
        b.button(text={"kk": "🔔 Хабарлау", "ru": "🔔 Оповестить", "en": "🔔 Notify"}.get(user_lang, "🔔 Notify"), callback_data=f"next_alert:on:{chat_id}")
        b.button(text={"kk": "❌ Болдырмау", "ru": "❌ Отмена", "en": "❌ Cancel"}.get(user_lang, "❌ Cancel"), callback_data=f"next_alert:off:{chat_id}")
        b.adjust(2)
        await bot.send_message(eliminated_id, death_note, reply_markup=b.as_markup())
    except Exception as exc:
        print(f"[LYNCHED DM] user={eliminated_id}: {exc!r}")

    if eliminated["role"] == ROLE_SUICIDE:
        game.setdefault("personal_winners", set()).add(eliminated_id)
        try:
            await send_localized_message(
                eliminated_id,
                "🥀 ТВОЯ ЦЕЛЬ ВЫПОЛНЕНА!\n\nГород казнил тебя днём — ты победил(а). Игра остальных продолжается."
            )
        except Exception:
            pass
        if game_cfg(game).get("show_roles", True):
            await send_localized_message(
                chat_id,
                "🥀 Самоубийца добился своей цели и получает личную победу. Партия продолжается."
            )

    if eliminated["role"] == ROLE_KAMIKAZE:
        await start_kamikaze_choice(chat_id, eliminated_id)
        return

    await promote_sergeant_if_needed(game)
    await promote_mafia_if_needed(game)
    await asyncio.sleep(2)
    if await check_winner(chat_id):
        return
    await night_phase(chat_id)

def kamikaze_keyboard(game, kamikaze_id):
    builder = InlineKeyboardBuilder()
    for pid, player in game["players"].items():
        if player.get("alive") and pid != kamikaze_id:
            builder.button(
                text=stable_player_label(game, pid),
                callback_data=f"kamikaze:{pid}:{game['round_id']}:{game['chat_id']}"
            )
    builder.adjust(1)
    return builder.as_markup()


async def start_kamikaze_choice(chat_id, kamikaze_id):
    if chat_id not in games:
        return
    game = games[chat_id]
    game["phase"] = "kamikaze"
    game["pending_kamikaze"] = kamikaze_id
    candidates = [pid for pid in alive_player_ids(game) if pid != kamikaze_id]
    if not candidates:
        await finish_kamikaze_choice(chat_id, None)
        return
    try:
        sent_prompt = await send_localized_message(
            kamikaze_id,
            "💣 ТЕБЯ ПОВЕСИЛИ\n\nВыбери одного живого игрока, которого заберёшь с собой:",
            reply_markup=kamikaze_keyboard(game, kamikaze_id),
        )
        track_phase_prompt(game, sent_prompt, "kamikaze")
        await send_localized_message(chat_id, "💣 Камикадзе выбирает, кого забрать с собой...")
        start_timer(game, kamikaze_timeout(chat_id, game["round_id"]))
    except Exception:
        await finish_kamikaze_choice(chat_id, None)


@dp.callback_query(lambda c: (c.data and c.data.startswith("kamikaze:")))
async def kamikaze_choice(callback: CallbackQuery):
    parts = callback.data.split(":")
    if len(parts) not in (3, 4):
        await localized_callback_answer(callback, "❌ Ошибка.", show_alert=True)
        return
    try:
        target_id = int(parts[1]); round_id = int(parts[2])
        encoded_chat_id = int(parts[3]) if len(parts) == 4 else None
    except ValueError:
        await localized_callback_answer(callback, "❌ Ошибка.", show_alert=True)
        return
    game_chat_id = encoded_chat_id
    game = games.get(encoded_chat_id) if encoded_chat_id is not None else None
    if game is None:
        for cid, current in games.items():
            if current.get("pending_kamikaze") == callback.from_user.id:
                game_chat_id, game = cid, current
                break
    if not game or game.get("phase") != "kamikaze" or game.get("round_id") != round_id:
        await reject_expired_choice(callback, game)
        return
    if not prompt_is_current(game, callback.message, "kamikaze"):
        await reject_expired_choice(callback, game)
        return
    if callback.from_user.id != game.get("pending_kamikaze"):
        await localized_callback_answer(callback,"❌ Это действие тебе недоступно.",show_alert=True)
        return
    target = game["players"].get(target_id)
    if target_id == callback.from_user.id or not target or not target.get("alive"):
        await localized_callback_answer(callback, "❌ Этот игрок уже недоступен.", show_alert=True)
        return
    await localized_callback_answer(callback, "💣 Выбор принят.")
    complete_phase_prompt(game, callback.message)
    await safe_edit_message(callback.message, f"💣 Ты забираешь с собой: {target['name']}")
    await finish_kamikaze_choice(game_chat_id, target_id)


async def kamikaze_timeout(chat_id, round_id):
    try:
        await asyncio.sleep(15)
    except asyncio.CancelledError:
        return
    async with runtime.lock(chat_id):
        if chat_id not in games:
            return
        game = games[chat_id]
        if game.get("phase") != "kamikaze" or game.get("round_id") != round_id:
            return
        await finish_kamikaze_choice(chat_id, None)


async def finish_kamikaze_choice(chat_id, victim_id):
    if chat_id not in games:
        return
    game = games[chat_id]
    if game.get("phase") != "kamikaze" or game.get("pending_kamikaze") is None:
        return
    game["phase"] = "resolving_kamikaze"
    await cancel_timer(game)
    await close_phase_prompts(game, "kamikaze")
    kamikaze_id = game.get("pending_kamikaze")
    kamikaze = game["players"].get(kamikaze_id) if kamikaze_id else None
    victim = game["players"].get(victim_id) if victim_id else None
    if victim and victim.get("alive"):
        victim["alive"] = False
        if game_cfg(game).get("mute_dead", True):
            await set_member_muted(chat_id, victim_id, True)
        game.setdefault("night_death_sources", {})[victim_id] = "kamikaze"
        await bot.send_message(chat_id, await build_night_death_message(game, victim, victim_id), parse_mode="HTML")
        await send_death_notice(game, victim_id)
    game["pending_kamikaze"] = None
    await promote_sergeant_if_needed(game)
    await promote_mafia_if_needed(game)
    await asyncio.sleep(2)
    if await check_winner(chat_id):
        return
    await night_phase(chat_id)


# =========================================================
# WIN CHECK
# =========================================================

async def check_winner(chat_id):

    if chat_id not in games:
        return False

    game = games[chat_id]

    alive = alive_players(game)

    if not alive:
        # Do not start another night with an empty roster.
        await game_over(
            chat_id,
            "Игра окончена: все игроки выбыли",
            {
                "kk": "Барлық ойыншылар ойыннан шықты. Жеңімпаз жоқ.",
                "ru": "Все игроки выбыли. Победителей нет.",
                "en": "All players were eliminated. No winners.",
            }.get(game_lang(game), "All players were eliminated. No winners."),
            winner_side=None,
        )
        return True

    if len(alive) == 1 and alive[0]["role"] == ROLE_MANIAC:

        await game_over(
            chat_id,
            "🔪 МАНЬЯК ПОБЕДИЛ!",
            "Маньяк остался единственным выжившим.",
            winner_side="maniac"
        )

        return True

    mafia_count = len([p for p in alive if is_mafia_role(p["role"])])

    maniac_alive = any(p["role"] == ROLE_MANIAC for p in alive)

    non_mafia_count = len(alive) - mafia_count

    if mafia_count == 0 and not maniac_alive:

        await game_over(
            chat_id,
            "🟢 МИРНЫЕ ПОБЕДИЛИ!",
            "Вся мафия была уничтожена.",
            winner_side="town"
        )

        return True


    if mafia_count > 0 and mafia_count >= non_mafia_count and not maniac_alive:

        await game_over(
            chat_id,
            "🔴 МАФИЯ ПОБЕДИЛА!",
            "Мафия получила численное преимущество.",
            winner_side="mafia"
        )

        return True

    return False


# =========================================================
# GAME OVER
# =========================================================

def is_winning_role(role, winner_side):

    if winner_side == "town":
        return role not in (ROLE_DON, ROLE_MAFIA, ROLE_LAWYER, ROLE_MANIAC, ROLE_SUICIDE)

    if winner_side == "mafia":
        return is_mafia_team_role(role)

    if winner_side == "maniac":
        return role == ROLE_MANIAC

    if winner_side == "suicide":
        return role == ROLE_SUICIDE

    return False


async def game_over(chat_id, title, description, winner_side=None):

    if chat_id not in games:
        return

    game = games[chat_id]
    await cancel_timer(game)
    await close_vote_reactions(chat_id, game)
    mid = game.pop("execution_message_id", None)
    if mid:
        try:
            await bot.edit_message_reply_markup(chat_id=chat_id, message_id=mid, reply_markup=None)
        except Exception:
            pass
    game["phase"] = "finished"
    await close_phase_prompts(game)

    winners = []
    others = []

    for player_id, player in game["players"].items():
        role = player.get("role")
        if not role:
            continue
        line = (
            f"{mention(player_id, stable_player_label(game, player_id))} - "
            f"{esc(role_name(role, game_lang(game)))}"
        )
        player_won = bool((winner_side and is_winning_role(role, winner_side)) or player_id in game.get("personal_winners", set()))
        if player_won:
            winners.append(line)
        else:
            others.append(line)

        profile = get_user(player_id, player["name"])
        # Rewards are committed atomically below with a game/user receipt.

    lang = game_lang(game)
    headings = {
        "kk": ("Ойын аяқталды!", "Жеңімпаздар:", "Қалған ойыншылар:", "Ойын уақыты:", "мин.", "сек."),
        "ru": ("Игра окончена!", "Победители:", "Остальные участники:", "Игра длилась:", "мин.", "сек."),
        "en": ("Game over!", "Winners:", "Other players:", "Game duration:", "min.", "sec."),
    }
    title_text, winners_heading, others_heading, duration_heading, min_label, sec_label = headings.get(lang, headings["en"])
    side_text = {
        "kk": {"mafia": "Мафия жеңді", "town": "Бейбіт тұрғындар жеңді", "maniac": "Маньяк жеңді", "suicide": "Суицид жеңді"},
        "ru": {"mafia": "Победила мафия", "town": "Победили мирные жители", "maniac": "Победил маньяк", "suicide": "Победил самоубийца"},
        "en": {"mafia": "Mafia won", "town": "Town won", "maniac": "Maniac won", "suicide": "Suicide won"},
    }.get(lang, {"mafia": "Mafia won", "town": "Town won", "maniac": "Maniac won", "suicide": "Suicide won"}).get(winner_side, description)
    text = f"<b>{title_text}</b>\n{side_text}\n\n"
    text += f"<b>{winners_heading}</b>\n" + ("\n".join(winners) if winners else "—")
    text += f"\n\n<b>{others_heading}</b>\n" + ("\n".join(others) if others else "—")
    started_at = game.get("started_at")
    if started_at:
        minutes, seconds = divmod(max(0, int(time.time() - started_at)), 60)
        text += f"\n\n<b>{duration_heading}</b> {minutes} {min_label} {seconds} {sec_label}"

    game.setdefault("game_id",os.urandom(16).hex())
    await runtime.checkpoint(chat_id,game)
    await safe_economy.finish_awards(sys.modules[__name__],chat_id,game,winner_side)
    async def send_private_game_result(item):
        player_id, player = item
        role = player.get("role")
        if not role:
            return
        won = bool((winner_side and is_winning_role(role, winner_side)) or player_id in game.get("personal_winners", set()))
        reward = 50 if won else 10
        lang = get_lang(player_id)
        role_label = role_name(role, lang)
        header = {
            "kk": "🎭 Ойын аяқталды", "ru": "🎭 Игра завершена", "en": "🎭 Game finished",
        }.get(lang, "🎭 Game finished")
        reward_line = {
            "kk": f"{role_label} рөлі үшін 💵 {reward} берілді!",
            "ru": f"За игру в роли {role_label} начислено 💵 {reward}!",
            "en": f"You earned 💵 {reward} playing {role_label}!",
        }.get(lang, f"You earned 💵 {reward}!")
        text = f"{header}\n{reward_line}\n\n{profile_text(player_id)}"
        try:
            await bot.send_message(player_id, text, parse_mode="HTML",
                                   reply_markup=finished_game_keyboard(chat_id, player_id))
        except Exception as exc:
            print(f"[GAME OVER DM] user={player_id}: {exc!r}")
    await run_limited(list(game["players"].items()), send_private_game_result)
    # Never translate nicknames/HTML mentions; other locales retain English
    # fallback until a reviewed translation pack exists.
    await bot.send_message(chat_id, text, parse_mode="HTML")
    await run_limited(list(game["players"]), lambda pid: set_member_muted(chat_id, pid, False))
    if game.get("managed_permissions"):
        raise RuntimeError("Restriction cleanup incomplete")
    del games[chat_id]


# =========================================================
# COMMAND TO SHOW STATUS
# =========================================================

@dp.message(Command("game"))
async def game_alias(message: Message):
    await create_game(message)


@dp.message(Command("stop", "cancel"))
async def stop_game_command(message: Message):
    if message.chat.type not in ["group", "supergroup"]:
        await localized_message_answer(message, "❌ Команда доступна только в группе.")
        return
    game = games.get(message.chat.id)
    if not game:
        await localized_message_answer(message, "❌ Активной игры нет.")
        return
    can_cancel = owner.owner_only_id(message.from_user.id) or message.from_user.id == game["creator_id"]
    if game_cfg(game).get("moderator_features", True):
        can_cancel = can_cancel or await is_group_admin(message.chat.id, message.from_user.id)
    if not can_cancel:
        await localized_message_answer(message, "❌ Остановить игру может создатель или администратор.")
        return
    await localized_message_answer(message, "⏳ Останавливаю игру и снимаю ограничения.")
    await cancel_group_game(message.chat.id)


async def cancel_group_game(chat_id):
    game = games.get(chat_id)
    if not game:
        return
    game["cancelled_by_user"] = True
    game["phase"] = "aborted"
    await runtime.cancel_publication(chat_id, "votes")
    await runtime.cancel_publication(chat_id, "confirmation")
    await cleanup_registration_messages(chat_id, game)
    await runtime.abort(chat_id, "administrator cancellation", game)


async def leave_player_from_game(chat_id, user_id):
    """Remove only this participant. Called from group and private chat alike."""
    game = games.get(chat_id)
    if not game or user_id not in game.get("players", {}):
        return "❌ Ты не участвуешь в текущей игре."
    if game.get("phase") == "aborted":
        return "⚠️ Партия отменена. Восстановление прав ещё выполняется."
    player = game["players"][user_id]

    if not game.get("started"):
        was_creator = user_id == game.get("creator_id")
        del game["players"][user_id]
        if not game["players"]:
            await cancel_timer(game)
            await cleanup_registration_messages(chat_id, game)
            if games.get(chat_id) is game:
                del games[chat_id]
            await bot.send_message(chat_id, "🚪 Все игроки вышли. Регистрация закрыта.")
            return "🚪 Ты вышел из игры. Лобби закрыто."
        if was_creator:
            game["creator_id"] = next(iter(game["players"]))
        await update_registration_lobby(chat_id, game)
        return "🚪 Ты вышел из регистрации. Остальные игроки остались."

    if not player.get("alive"):
        return "💀 Ты уже выбыл из этой игры."

    player["alive"] = False
    player["left"] = True
    game.get("votes", {}).pop(user_id, None)
    game.get("execution_votes", {}).pop(user_id, None)
    for choices in game.get("night_actions", {}).values():
        choices.pop(user_id, None)
    limit = int(game_cfg(game)["timings"].get("leave_limit", 3600) or 0)
    if limit > 0:
        leave_cooldowns[(chat_id, user_id)] = time.time() + limit
    if game_cfg(game).get("mute_dead", False):
        await set_member_muted(chat_id, user_id, True)
    await promote_sergeant_if_needed(game)
    await promote_mafia_if_needed(game)
    lang = game_lang(game)
    name = mention(user_id, stable_player_label(game, user_id))
    role = esc(role_name(player.get("role"), lang))
    leave_messages = {
        "ru": ("{name} не выдержал гнетущей атмосферы этого города и повесился.\n\n"
               "Он был {role}."),
        "kk": ("{name} қаланың ауыр атмосферасына шыдамай, өзіне қол жұмсады.\n\n"
               "Оның рөлі: {role}."),
        "en": ("{name} could not bear the oppressive atmosphere of this city and left the game.\n\n"
               "Their role was {role}."),
    }
    template = leave_messages.get(lang, leave_messages["en"])
    if lang not in leave_messages:
        masked = template.replace("{name}", "NAMEPLACEHOLDER").replace("{role}", "ROLEPLACEHOLDER")
        translated = await auto_translate(masked, lang)
        if translated and "NAMEPLACEHOLDER" in translated and "ROLEPLACEHOLDER" in translated:
            template = translated.replace("NAMEPLACEHOLDER", "{name}").replace("ROLEPLACEHOLDER", "{role}")
    await bot.send_message(chat_id, template.replace("{name}", name).replace("{role}", role), parse_mode="HTML")
    await check_winner(chat_id)
    return "🚪 Ты вышел из текущей игры. Остальные продолжают играть."


@dp.message(Command("leave", "quit", "exit"))
async def leave_current_game_command(message: Message):
    if not message.from_user:
        return
    user_id = message.from_user.id
    if message.chat.type in ("group", "supergroup"):
        response = await leave_player_from_game(message.chat.id, user_id)
        await localized_message_answer(message, response)
        return
    if message.chat.type != "private":
        return
    matches = [cid for cid, game in list(games.items())
               if user_id in game.get("players", {}) and
               (not game.get("started") or game["players"][user_id].get("alive"))]
    if not matches:
        await message.answer("❌ Ты сейчас не участвуешь в активной игре.")
        return
    if len(matches) == 1:
        response = await leave_player_from_game(matches[0], user_id)
        await message.answer(response)
        return
    # More than one game: never guess which one the player wants to leave.
    builder = InlineKeyboardBuilder()
    for cid in matches:
        try:
            chat = await bot.get_chat(cid)
            title = getattr(chat, "title", None) or f"Группа {cid}"
        except Exception:
            title = f"Группа {cid}"
        builder.button(text=str(title)[:45], callback_data=f"leave_select:{cid}")
    builder.adjust(1)
    await message.answer("🚪 Из какой игры ты хочешь выйти?", reply_markup=builder.as_markup())


@dp.callback_query(lambda c: c.data and c.data.startswith("leave_select:"))
async def leave_game_private_choice(callback: CallbackQuery):
    if not callback.from_user or not callback.message or callback.message.chat.type != "private":
        await callback.answer("Недоступно", show_alert=True)
        return
    try:
        chat_id = int(callback.data.split(":", 1)[1])
    except (TypeError, ValueError, IndexError):
        await callback.answer("Неверный выбор", show_alert=True)
        return
    # Recheck membership on click: an old keyboard must not affect another game.
    game = games.get(chat_id)
    player = game.get("players", {}).get(callback.from_user.id) if game else None
    if not player or (game.get("started") and not player.get("alive")):
        await callback.answer("Эта игра уже недоступна", show_alert=True)
        return
    await callback.answer("Выход из игры")
    response = await leave_player_from_game(chat_id, callback.from_user.id)
    await safe_edit_message(callback.message, response)


@dp.message(Command("extend"))
async def extend_registration_command(message: Message):
    """Add 30 seconds to an active lobby; delete command immediately and notice after 10s."""
    if message.chat.type not in ("group", "supergroup"):
        return

    try:
        await message.delete()
    except Exception:
        pass

    chat_id = message.chat.id
    game = games.get(chat_id)
    if not game or game.get("started") or game.get("phase") != "lobby":
        notice = await bot.send_message(chat_id, "❌ Сейчас нет активной регистрации.")
        await asyncio.sleep(10)
        try:
            await notice.delete()
        except Exception:
            pass
        return

    if not (message.from_user.id == game.get("creator_id") or await is_group_admin(chat_id, message.from_user.id)):
        notice = await bot.send_message(chat_id, "❌ Продлить регистрацию может создатель игры или администратор.")
        await asyncio.sleep(10)
        try:
            await notice.delete()
        except Exception:
            pass
        return

    now = time.time()
    current_deadline = game.get("registration_deadline") or now
    game["registration_deadline"] = max(current_deadline, now) + REGISTRATION_EXTEND_SECONDS
    remaining = max(0, int(game["registration_deadline"] - now))

    notice = await send_localized_message(
        chat_id,
        f"+{REGISTRATION_EXTEND_SECONDS} сек. ко времени регистрации\n\n"
        f"До завершения регистрации осталось {format_registration_time(remaining)}"
    )
    game.setdefault("registration_notice_ids", []).append(notice.message_id)
    await update_registration_lobby(chat_id, game, remaining)

    await asyncio.sleep(10)
    try:
        await notice.delete()
    except Exception:
        pass


@dp.message(Command("top"))
async def top_command(message: Message):
    if message.chat.type not in ("group", "supergroup"):
        await localized_message_answer(message, "❌ /top показывает рейтинг конкретной группы.")
        return
    rows = await weekly_top(message.chat.id, 10)
    if not rows:
        await localized_message_answer(message, 
            "🏆Лучшие игроки недели:\n\n"
            "Пока за последние 7 дней в этой группе нет записанных побед."
        )
        return
    lines = ["🏆Лучшие игроки недели:", ""]
    for i, row in enumerate(rows, 1):
        prefix = "" if i <= 3 else f"{i}. "
        lines.append(
            f"{prefix}{mention(int(row['user_id']), row['player_name'])} — "
            f"{int(row['wins'])} побед"
        )
    await send_localized_message(message.chat.id, "\n".join(lines), parse_mode="HTML")


@dp.message(Command("balance"))
async def chat_balance_command(message: Message):
    if message.chat.type not in ("group", "supergroup"):
        await localized_message_answer(message, "❌ Баланс кристаллов привязан к группе.")
        return
    diamonds = await get_chat_diamonds(message.chat.id)
    await bot.send_message(message.chat.id, admin_ui.text(get_chat_settings(message.chat.id)["language"], "balance", balance=diamonds), reply_markup=admin_ui.balance_keyboard(sys.modules[__name__], message.chat.id))


@dp.message(Command("give"))
async def give_chat_diamonds_command(message: Message):
    if message.chat.type not in ("group", "supergroup"):
        await localized_message_answer(message, "❌ /give работает только в группе.")
        return

    parts = (message.text or "").split()
    try:
        if len(parts) != 2:
            raise ValueError("Чтобы перевести камни в адрес чата, напишите /give и кол-во передаваемых камней.")
        amount = owner.positive_number(parts[1])
        uid = message.from_user.id
        get_user(uid, message.from_user.full_name)
        chat_balance = await admin_ui.transfer(sys.modules[__name__], uid, message.chat.id, amount, f"give:{message.chat.id}:{message.message_id}")
        await localized_message_answer(message, f"✅ В чат переведено {amount} 💎. Баланс чата: {chat_balance} 💎.")
    except ValueError as exc:
        await localized_message_answer(message, str(exc))


@dp.message(Command("share"))
async def share_command(message: Message):
    if not BOT_USERNAME:
        return
    url=f"https://t.me/{BOT_USERNAME}"
    game=games.get(message.chat.id)
    if game and game.get("phase")=="lobby":
        url+=f"?start=join_{message.chat.id}"
    await localized_message_answer(message, f"🤵🏻 Приглашение в Мафию:\n{url}", disable_web_page_preview=True)


@dp.message(Command("help"))
async def help_command(message: Message):
    user_id = message.from_user.id
    get_user(user_id, message.from_user.full_name)
    try:
        await bot.send_message(
            user_id,
            t(user_id, "greeting"),
            reply_markup=main_menu_keyboard(user_id),
        )
        if message.chat.type in ("group", "supergroup"):
            await localized_message_answer(message, "📩 Помощь отправлена тебе в личный чат с ботом.")
    except Exception:
        await localized_message_answer(message, 
            "❌ Не могу написать тебе в личку. Сначала открой бота в личных сообщениях и нажми /start."
        )


# Administrators may broadcast a message by starting it with !.
# Telegram's actual member status is authoritative; saved owner_id is not.
async def publish_admin_bang(message):
    """Leave !admin messages intact. No deletion, reposting or prefix stripping."""
    if not message.from_user or not message.text or not message.text.startswith("!"):
        return False
    return await is_group_admin(message.chat.id, message.from_user.id)


# =========================================================
# ABSOLUTE NIGHT SILENCE MIDDLEWARE
# =========================================================

class NightSilenceMiddleware(BaseMiddleware):
    """
    During the night, absolutely every incoming group message from users is
    deleted BEFORE command/media/text handlers can process it.
    The bot's own outgoing messages are not incoming updates, so they remain.
    """

    async def __call__(self, handler, event, data):
        if isinstance(event, Message) and event.chat.type in ("group", "supergroup"):
            game = games.get(event.chat.id)

            # Admin's !message remains in the group EXACTLY as originally sent.
            # Do not run any handler that might delete or modify it.
            if game and game.get("started") and await publish_admin_bang(event):
                return None

            if (game and game.get("started") and game.get("phase") in ("morning", "discussion", "voting", "execution_confirmation")
                    and event.from_user and event.text and not event.text.startswith("/")
                    and game.get("players", {}).get(event.from_user.id, {}).get("alive")
                    and event.from_user.id not in game.get("hooked_day", set())):
                mark_player_active(game, event.from_user.id)

            if game and game.get("started") and game.get("phase") == "night" and event.from_user and should_silence_sender(game, event.from_user.id):
                # Management commands must reach their handlers even at night.
                # This does not permit ordinary messages to bypass night silence.
                command = ((event.text or "").split(maxsplit=1) or [""])[0].split("@", 1)[0].lower()
                if command in ("/leave", "/quit", "/exit", "/cancel", "/stop", "/id", "/next", "/settings"):
                    return await handler(event, data)
                # Delete ANY user message: text, /commands, stickers, GIFs,
                # photos, voice, video, files, polls, etc.
                try:
                    await event.delete()
                except Exception as exc:
                    print(
                        f"[NIGHT SILENCE] Failed to delete message "
                        f"chat={event.chat.id} message={event.message_id}: {exc}"
                    )

                # Restrict ordinary members as an extra layer.
                # Admins cannot always be restricted by another bot, but their
                # messages are still deleted by the block above.
                if event.from_user and not event.from_user.is_bot:
                    try:
                        await set_member_muted(event.chat.id, event.from_user.id, True)
                    except Exception as exc:
                        print(
                            f"[NIGHT SILENCE] Failed to mute user "
                            f"{event.from_user.id}: {exc}"
                        )

                # Critical: do NOT pass the update to /commands or other handlers.
                return None

        return await handler(event, data)


# Outer middleware runs before ALL message handlers, including /commands.
dp.message.outer_middleware(NightSilenceMiddleware())


# =========================================================
# GROUP CONTENT / MUTE ENFORCEMENT
# =========================================================

BAD_WORD_PARTS = {
    "бля", "сука", "хуй", "пизд", "еба", "ёба", "ебл", "нахуй",
    "қотақ", "боқ", "сіг", "сик", "млять",
}


def should_silence_sender(game, user_id):
    cfg = game_cfg(game)
    player = game["players"].get(user_id)
    if not player:
        return cfg.get("mute_nonplayers", True)
    if not player.get("alive") and cfg.get("mute_dead", True):
        return True
    if game.get("phase") == "night" and cfg.get("mute_sleeping", True) and player.get("alive"):
        return True
    if cfg.get("mute_hooker", True) and user_id in game.get("hooked_day", set()) and game.get("phase") in ("morning", "discussion", "voting", "resolving_vote", "execution_confirmation"):
        return True
    return False


async def enforce_group_message(message: Message):
    if message.chat.type not in ("group", "supergroup"):
        return False
    game = games.get(message.chat.id)
    if not game or not game.get("started") or game.get("phase") in ("aborted","finished"):
        return False
    cfg = game_cfg(game)
    if should_silence_sender(game, message.from_user.id):
        try:
            await message.delete()
        except Exception:
            pass
        await set_member_muted(message.chat.id, message.from_user.id, True)
        return True
    if cfg.get("profanity_filter", False) and message.text:
        low = message.text.lower()
        if any(part in low for part in BAD_WORD_PARTS):
            try:
                await message.delete()
            except Exception:
                pass
            return True
    return False


@dp.message(F.photo | F.video | F.audio | F.voice | F.video_note | F.document | F.animation)
async def game_media_guard(message: Message):
    if message.chat.type not in ("group", "supergroup"):
        return
    game = games.get(message.chat.id)
    if not game or not game.get("started") or game.get("phase") in ("aborted","finished"):
        return
    if should_silence_sender(game, message.from_user.id) or game_cfg(game).get("delete_media", False):
        try:
            await message.delete()
        except Exception:
            pass
        if should_silence_sender(game, message.from_user.id):
            await set_member_muted(message.chat.id, message.from_user.id, True)


@dp.message(F.chat.type == "private", F.text)
async def relay_dead_player_message(message: Message):
    """A dead participant can send a last-word message to their game group.

    Only private non-command text from a deceased participant is relayed.
    This never runs for living players, group chat, or after game end.
    """
    if not message.from_user or not message.text or message.text.startswith("/"):
        return
    uid = message.from_user.id
    eligible = [g for g in games.values()
                if g.get("started") and g.get("phase") not in ("lobby", "finished")
                and uid in g.get("players", {})
                and not g["players"][uid].get("alive")
                and not g["players"][uid].get("left", False)]
    if not eligible:
        return
    # One message may be relevant to multiple groups: never guess a destination.
    if len(eligible) > 1:
        await message.answer("💀 Ты участвуешь в нескольких играх. Не могу определить, в какую группу отправить сообщение.")
        return
    game = eligible[0]
    group_id = game["chat_id"]
    # Display the Telegram nickname without machine translating it.
    name = stable_player_label(game, uid)
    content = message.text[:3000]
    lang = game_lang(game)
    prefix = {"kk": "💀 Марқұмнан хабарлама", "ru": "💀 Сообщение погибшего", "en": "💀 Message from a deceased player"}.get(lang, "💀 Message from a deceased player")
    if lang not in ("kk", "ru", "en"):
        prefix = await auto_translate(prefix, lang)
    try:
        await bot.send_message(group_id,
            f"<b>{esc(prefix)}</b>\n{mention(uid, name)}: {esc(content)}",
            parse_mode="HTML")
    except Exception as exc:
        print(f"[DEAD RELAY] {exc!r}")
        await message.answer("❌ Не удалось передать сообщение в группу.")
        return
    confirmation = {"kk": "✅ Хабарлама топқа жіберілді.", "ru": "✅ Сообщение отправлено в группу.", "en": "✅ Message sent to the group."}.get(lang, "✅ Message sent to the group.")
    await message.answer(confirmation)


@dp.message(F.text)
async def game_text_guard(message: Message):
    # During the night absolutely no group text is allowed from silenced players,
    # including slash commands. Delete first, before any other fallback logic.
    if message.chat.type in ("group", "supergroup"):
        game = games.get(message.chat.id)
        if game and game.get("started") and game.get("phase") not in ("aborted","finished") and should_silence_sender(game, message.from_user.id):
            try:
                await message.delete()
            except Exception:
                pass
            await set_member_muted(message.chat.id, message.from_user.id, True)
            return

    # Outside forced silence, command handlers registered above get first chance.
    if message.text and message.text.startswith("/"):
        return

    await enforce_group_message(message)


# =========================================================
# MAIN / LOCAL POLLING + RENDER WEBHOOK
# =========================================================

for _transition_name in (
    "start_real_game", "night_phase", "resolve_night", "morning_phase",
    "voting_phase", "resolve_voting", "start_execution_confirmation", "resolve_execution_confirmation",
    "execute_day_candidate", "finish_kamikaze_choice", "game_over", "leave_player_from_game", "cancel_group_game",
):
    globals()[_transition_name] = runtime.serialized(globals()[_transition_name])


WEB_SERVER_HOST = "0.0.0.0"
WEB_SERVER_PORT = int(os.getenv("PORT", "10000"))
WEBHOOK_PATH = "/telegram-webhook"

# On Render this variable is provided automatically.
# If it is empty, the bot starts locally using long polling.
BASE_WEBHOOK_URL = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET") or os.urandom(24).hex()


async def register_bot_commands():
    private_commands = [
        BotCommand(command="start", description="Запустить бота"),
        BotCommand(command="profile", description="Профиль"),
        BotCommand(command="id", description="Узнать свой Telegram ID"),
        BotCommand(command="shop", description="Магазин"),
        BotCommand(command="leave", description="Выйти из своей игры"),
        BotCommand(command="issue", description="Обращение разработчику"),
    ]
    group_commands = [
        BotCommand(command="game", description="запустить новую игру (регистрация)"),
        BotCommand(command="extend", description="продлить регистрацию"),
        BotCommand(command="start", description="завершить регистрацию и начать игру"),
        BotCommand(command="stop", description="остановить игру"),
        BotCommand(command="next", description="сообщить о следующей игре"),
        BotCommand(command="top", description="рейтинг"),
        BotCommand(command="settings", description="настройки игры", is_ephemeral=True),
        BotCommand(command="balance", description="баланс"),
        BotCommand(command="id", description="мой Telegram ID"),
        BotCommand(command="prolong", description="продлить аренду"),
        BotCommand(command="give", description="добавить кристаллы в чат"),
        BotCommand(command="cancel", description="отменить всю игру"),
        BotCommand(command="leave", description="выйти из своей игры"),
        BotCommand(command="share", description="пригласить друзей"),
        BotCommand(command="help", description="помощь"),
    ]
    await bot.set_my_commands(private_commands, scope=BotCommandScopeDefault())
    await owner.publish_owner_menu(bot, private_commands)
    await bot.set_my_commands(group_commands, scope=BotCommandScopeAllGroupChats())


async def initialize_bot():
    """Initialize PostgreSQL and common bot state."""
    global BOT_USERNAME, BOT_DISPLAY_NAME
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(name)s %(message)s")

    await init_db()
    await create_tables()
    await ensure_extra_tables()
    await owner.ensure_tables()
    await runtime.ensure_tables()
    await safe_economy.ensure_tables()
    runtime.enabled = True
    await ensure_admin_bridge_tables()
    await load_users_from_db()
    await load_group_settings()

    bot_info = await bot.get_me()
    BOT_USERNAME = bot_info.username
    BOT_DISPLAY_NAME = bot_info.first_name or "Mafia"
    await runtime.recover()
    await register_bot_commands()
    runtime.spawn(runtime.maintenance(), label="cleanup maintenance")

    print("================================")
    print("🎭 MAFIA BOT")
    print("================================")
    print("Bot started successfully.")
    print(f"Username: @{BOT_USERNAME}")

    if not PROVIDER_TOKEN:
        print(
            "⚠️  PROVIDER_TOKEN не задан в .env — покупка "
            "алмазов/денег за реальные деньги будет недоступна, "
            "пока вы не подключите платёжного провайдера через @BotFather."
        )

    print(
        f"Night: {NIGHT_TIME}s | "
        f"Separate discussion: disabled | "
        f"Voting: {VOTING_TIME}s"
    )


async def close_resources():
    """Safely close PostgreSQL and Telegram HTTP session."""
    try:
        await runtime.shutdown()
        await save_users()
    finally:
        await close_db()
        await bot.session.close()


async def run_local():
    """Run the bot locally via long polling."""
    try:
        await initialize_bot()

        # A bot cannot use webhook and polling at the same time.
        # Remove the Render webhook before starting locally.
        await bot.delete_webhook(drop_pending_updates=False)

        print("Mode: LOCAL POLLING")
        print("================================")

        await dp.start_polling(bot)
    finally:
        await close_resources()


async def on_startup(app: web.Application):
    """Initialize the bot and register Telegram webhook on Render."""
    await initialize_bot()

    webhook_url = f"{BASE_WEBHOOK_URL}{WEBHOOK_PATH}"

    await bot.set_webhook(
        url=webhook_url,
        secret_token=WEBHOOK_SECRET,
        drop_pending_updates=False,
    )

    print("Mode: RENDER WEBHOOK")
    print(f"Webhook: {webhook_url}")
    print("================================")


async def on_shutdown(app: web.Application):
    """Close resources when the Render web service stops."""
    await close_resources()


async def health(request: web.Request):
    """Simple health endpoint for Render/browser checks."""
    return web.json_response({"status":"draining" if runtime.draining else "ok","bot":BOT_USERNAME,
        "active_games":len(games),"cleanup_pending":sum(g.get("phase")=="aborted" for g in games.values()),
        "telegram":dict(runtime.transport.metrics)})


def create_app() -> web.Application:
    app = web.Application()

    app.router.add_get("/", health)
    app.router.add_get("/health", health)

    webhook_handler = SimpleRequestHandler(
        dispatcher=dp,
        bot=bot,
        secret_token=WEBHOOK_SECRET,
        handle_in_background=True,
    )
    webhook_handler.register(app, path=WEBHOOK_PATH)

    setup_application(app, dp, bot=bot)

    app.on_startup.append(on_startup)
    app.on_shutdown.append(on_shutdown)

    return app


if __name__ == "__main__":
    if BASE_WEBHOOK_URL:
        web.run_app(
            create_app(),
            host=WEB_SERVER_HOST,
            port=WEB_SERVER_PORT,
        )
    else:
        asyncio.run(run_local())
