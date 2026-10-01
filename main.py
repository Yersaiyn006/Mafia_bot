import asyncio
import html as html_utils
import json
import os
import random
from pathlib import Path


from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import (
    Message,
    CallbackQuery,
    LabeledPrice,
    PreCheckoutQuery,
    BotCommand,
    BotCommandScopeDefault,
    BotCommandScopeAllGroupChats,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder
from dotenv import load_dotenv
from aiohttp import web
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
from database import init_db, close_db, get_pool, create_tables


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

BOT_USERNAME = None

games = {}

NIGHT_TIME = 30
DISCUSSION_TIME = 30
VOTING_TIME = 30

MIN_PLAYERS = 4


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

ROLE_NAMES = {
    ROLE_TOWNIE: "👱 Мирный житель",
    ROLE_DON: "🤵 Дон",
    ROLE_MAFIA: "👱 Мафия",
    ROLE_DETECTIVE: "🕵️ Детектив",
    ROLE_SERGEANT: "👮 Сержант",
    ROLE_DOCTOR: "👨‍⚕️ Доктор",
    ROLE_MANIAC: "🔪 Маньяк",
    ROLE_HOOKER: "💃 Любовница",
    ROLE_LAWYER: "👨‍⚖️ Адвокат",
    ROLE_SUICIDE: "🤦 Самоубийца",
    ROLE_HOBO: "🧟 Бомж",
    ROLE_LUCKY: "🤞 Счастливчик",
    ROLE_KAMIKAZE: "💣 Камикадзе",
    ROLE_JOURNALIST: "📰 Журналист",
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
    return role in (ROLE_DON, ROLE_MAFIA)


# =========================================================
# GAME STATE
# =========================================================

def create_game_state(creator_id):

    return {
        "creator_id": creator_id,
        "players": {},
        "started": False,
        "phase": "lobby",
        "day": 0,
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
        },
        "votes": {},
        "night_deaths": [],
        "journalist_reports": [],
        "lawyer_protect_target": None,
        "timer_task": None,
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

    return f'<a href="tg://user?id={user_id}">{esc(short_name(name))}</a>'


async def safe_edit_message(message, text=None, reply_markup=None, parse_mode=None):
    try:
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


# =========================================================
# TIMER
# =========================================================

async def cancel_timer(game):
    task = game.get("timer_task")
    if task:
        if not task.done():
            task.cancel()
        game["timer_task"] = None


def start_timer(game, coroutine):
    task = asyncio.create_task(coroutine)
    game["timer_task"] = task


# =========================================================
# LOBBY KEYBOARD
# =========================================================

def lobby_keyboard():

    builder = InlineKeyboardBuilder()
    builder.button(text="➕ Войти", callback_data="join_game")
    builder.button(text="🚪 Выйти", callback_data="leave_game")
    builder.button(text="🔄 Обновить", callback_data="refresh_lobby")
    builder.button(text="▶️ Начать", callback_data="start_game")
    builder.button(text="❌ Отменить игру", callback_data="cancel_game")
    builder.adjust(2, 2, 1)
    return builder.as_markup()


def lobby_text(game):

    players = game["players"]

    text = (
        "🎭 МАФИЯ\n\n"
        f"👥 Игроков: {len(players)}\n\n"
    )

    if players:
        for index, (player_id, player) in enumerate(players.items(), 1):
            creator_mark = " 👑" if player_id == game["creator_id"] else ""
            text += f"{index}. {mention(player_id, player['name'])}{creator_mark}\n"
    else:
        text += "Пока никто не присоединился.\n"

    text += (
        f"\nМинимум: {MIN_PLAYERS} игрока\n"
        "Максимума нет — можно играть любым составом от "
        f"{MIN_PLAYERS} человек.\n\n"
        "👑 Создатель может начать игру."
    )

    return text


# =========================================================
# START
# =========================================================

@dp.message(Command("start"))
async def start(message: Message):

    user_id = message.from_user.id
    get_user(user_id, message.from_user.full_name)

    if message.chat.type in ["group", "supergroup"]:
        await message.answer(
            "🎭 МАФИЯ\n\n"
            "Привет!\n\n"
            "Используй /mafia, чтобы создать игру в этой группе.\n\n"
            "После начала игры все личные действия "
            "будут приходить в личные сообщения."
        )
        return

    await message.answer(
        t(user_id, "greeting"),
        reply_markup=main_menu_keyboard(user_id),
    )


@dp.message(Command("profile"))
async def profile_command(message: Message):

    user_id = message.from_user.id
    get_user(user_id, message.from_user.full_name)

    await message.answer(
        profile_text(user_id),
        reply_markup=profile_keyboard(user_id),
        parse_mode="HTML",
    )


@dp.message(Command("shop"))
async def shop_command(message: Message):

    user_id = message.from_user.id
    get_user(user_id, message.from_user.full_name)

    await message.answer(
        shop_text(user_id),
        reply_markup=shop_keyboard(user_id),
    )


# =========================================================
# CREATE GAME
# =========================================================

@dp.message(Command("mafia"))
async def create_game(message: Message):

    if message.chat.type not in ["group", "supergroup"]:
        await message.answer("❌ Создать игру можно только в группе.")
        return

    chat_id = message.chat.id

    if chat_id in games:
        await message.answer("❌ В этой группе уже есть активная игра.")
        return

    get_user(message.from_user.id, message.from_user.full_name)

    games[chat_id] = create_game_state(message.from_user.id)

    await message.answer(
        lobby_text(games[chat_id]),
        reply_markup=lobby_keyboard(),
        parse_mode="HTML"
    )


# =========================================================
# JOIN
# =========================================================

@dp.callback_query(lambda c: c.data == "join_game")
async def join_game(callback: CallbackQuery):

    chat_id = callback.message.chat.id

    if chat_id not in games:
        await callback.answer("❌ Игра больше не существует.", show_alert=True)
        return

    game = games[chat_id]

    if game["started"]:
        await callback.answer("❌ Игра уже началась.", show_alert=True)
        return

    user_id = callback.from_user.id
    get_user(user_id, callback.from_user.full_name)

    if user_id in game["players"]:
        await callback.answer("Ты уже участвуешь.", show_alert=True)
        return

    game["players"][user_id] = {
        "name": callback.from_user.full_name,
        "alive": True,
        "role": None,
        "ability_used": False,
        "shield_used": False,
    }

    await safe_edit_message(
        callback.message,
        lobby_text(game),
        lobby_keyboard(),
        parse_mode="HTML"
    )
    await callback.answer("✅ Ты присоединился!")


# =========================================================
# LEAVE
# =========================================================

@dp.callback_query(lambda c: c.data == "leave_game")
async def leave_game(callback: CallbackQuery):

    chat_id = callback.message.chat.id

    if chat_id not in games:
        await callback.answer("❌ Игра не существует.", show_alert=True)
        return

    game = games[chat_id]

    if game["started"]:
        await callback.answer("❌ Игра уже началась.", show_alert=True)
        return

    user_id = callback.from_user.id

    if user_id not in game["players"]:
        await callback.answer("Ты не участвуешь.", show_alert=True)
        return

    was_creator = (user_id == game["creator_id"])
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
            await callback.answer("🚪 Игра закрыта.")
            return

    await safe_edit_message(
        callback.message,
        lobby_text(game),
        lobby_keyboard(),
        parse_mode="HTML"
    )
    await callback.answer("🚪 Ты вышел из игры.")


# =========================================================
# REFRESH LOBBY
# =========================================================

@dp.callback_query(lambda c: c.data == "refresh_lobby")
async def refresh_lobby(callback: CallbackQuery):

    chat_id = callback.message.chat.id

    if chat_id not in games:
        await callback.answer("❌ Игра не существует.", show_alert=True)
        return

    game = games[chat_id]

    if game["started"]:
        await callback.answer("Игра уже началась.")
        return

    await safe_edit_message(
        callback.message,
        lobby_text(game),
        lobby_keyboard(),
        parse_mode="HTML"
    )
    await callback.answer("🔄 Обновлено.")


# =========================================================
# CANCEL GAME
# =========================================================

@dp.callback_query(lambda c: c.data == "cancel_game")
async def cancel_game(callback: CallbackQuery):

    chat_id = callback.message.chat.id

    if chat_id not in games:
        await callback.answer("❌ Игра не существует.", show_alert=True)
        return

    game = games[chat_id]

    if callback.from_user.id != game["creator_id"]:
        await callback.answer("❌ Только создатель может отменить игру.", show_alert=True)
        return

    await cancel_timer(game)
    del games[chat_id]

    await safe_edit_message(
        callback.message,
        "❌ ИГРА ОТМЕНЕНА\n\nСоздатель отменил лобби."
    )
    await callback.answer("Игра отменена.")


# =========================================================
# START GAME
# =========================================================

@dp.callback_query(lambda c: c.data == "start_game")
async def start_game(callback: CallbackQuery):

    chat_id = callback.message.chat.id

    if chat_id not in games:
        await callback.answer("❌ Игра не найдена.", show_alert=True)
        return

    game = games[chat_id]

    if callback.from_user.id != game["creator_id"]:
        await callback.answer("❌ Только создатель может начать игру.", show_alert=True)
        return

    if len(game["players"]) < MIN_PLAYERS:
        await callback.answer(f"❌ Нужно минимум {MIN_PLAYERS} игрока.", show_alert=True)
        return

    if game["started"]:
        await callback.answer("❌ Игра уже началась.", show_alert=True)
        return

    await callback.answer("🎭 Игра начинается...")
    await start_real_game(chat_id)


# =========================================================
# ROLES DISTRIBUTION
# =========================================================

def get_roles(count):

    mafia_count = max(1, count // 4)
    mafia_count = min(mafia_count, max(1, (count - 1) // 2))

    non_mafia_count = count - mafia_count

    roles = [ROLE_DON] + [ROLE_MAFIA] * (mafia_count - 1)

    take = min(len(SPECIAL_ROLE_ORDER), non_mafia_count)
    roles += SPECIAL_ROLE_ORDER[:take]

    roles += [ROLE_TOWNIE] * (non_mafia_count - take)

    return roles


ROLE_DESCRIPTIONS_RU = {
    ROLE_DON: (
        "Ты — Дон мафии.\n\n"
        "Каждую ночь вместе с остальной мафией выбирай жертву.\n\n"
        "Особенность: при проверке Детективом ты выглядишь как мирный житель."
    ),
    ROLE_MAFIA: (
        "Ты в команде мафии.\n\n"
        "Каждую ночь выбирай игрока для убийства вместе с другими мафиози.\n\n"
        "Цель: уничтожить мирных."
    ),
    ROLE_DETECTIVE: (
        "Каждую ночь проверяй одного игрока.\n\n"
        "После ночи ты узнаешь, мафия он или нет (Дон умеет обманывать проверку)."
    ),
    ROLE_SERGEANT: (
        "Каждую ночь можешь выстрелить в подозреваемого.\n\n"
        "Если это мафия — он погибнет. Если ошибёшься — выстрел никому не навредит."
    ),
    ROLE_DOCTOR: (
        "Каждую ночь выбирай игрока для лечения.\n\n"
        "Если этого игрока попытаются убить — он выживет."
    ),
    ROLE_MANIAC: (
        "Ты — маньяк-одиночка.\n\n"
        "Каждую ночь независимо от мафии выбирай жертву.\n\n"
        "Цель: остаться единственным выжившим в игре."
    ),
    ROLE_HOOKER: (
        "Каждую ночь выбирай игрока, чтобы отвлечь его.\n\n"
        "Выбранный игрок не сможет использовать своё ночное действие."
    ),
    ROLE_LAWYER: (
        "Один раз за всю игру ночью выбери игрока, которого хочешь защитить.\n\n"
        "Если этого игрока в ближайший день исключат голосованием — он останется в игре."
    ),
    ROLE_SUICIDE: (
        "У тебя нет ночных действий.\n\n"
        "Твоя цель — быть исключённым голосованием днём. Если это произойдёт — ты побеждаешь."
    ),
    ROLE_HOBO: (
        "У тебя нет постоянного дома, поэтому мафия не может найти тебя ночью — "
        "их убийство на тебя не подействует.\n\n"
        "От маньяка и голосования это не спасает."
    ),
    ROLE_LUCKY: (
        "Тебе повезло: первая попытка убить тебя (мафией или маньяком) провалится.\n\n"
        "Дальше действуй осторожно — второй раз удача не повторится."
    ),
    ROLE_KAMIKAZE: (
        "Если тебя убьют ночью или исключат голосованием — "
        "ты взрываешься и забираешь с собой случайного игрока."
    ),
    ROLE_JOURNALIST: (
        "Каждую ночь расследуй одного игрока.\n\n"
        "Утром в общий чат анонимно придёт информация о его роли."
    ),
}

ROLE_DESCRIPTIONS_EN = {
    ROLE_DON: (
        "You are the Don of the mafia.\n\n"
        "Each night choose a victim together with the rest of the mafia.\n\n"
        "Special: when checked by the Detective, you appear as an innocent townsfolk."
    ),
    ROLE_MAFIA: (
        "You are part of the mafia team.\n\n"
        "Each night choose a player to eliminate together with the other mafia members.\n\n"
        "Goal: wipe out the townsfolk."
    ),
    ROLE_DETECTIVE: (
        "Each night investigate one player.\n\n"
        "After the night you'll learn whether they are mafia or not "
        "(the Don can fool this check)."
    ),
    ROLE_SERGEANT: (
        "Each night you may shoot a suspect.\n\n"
        "If it's a mafia member, they die. If you're wrong, the shot harms no one."
    ),
    ROLE_DOCTOR: (
        "Each night choose a player to heal.\n\n"
        "If that player is attacked, they will survive."
    ),
    ROLE_MANIAC: (
        "You are a lone maniac.\n\n"
        "Each night, independently of the mafia, choose a victim.\n\n"
        "Goal: be the last one left alive."
    ),
    ROLE_HOOKER: (
        "Each night choose a player to distract.\n\n"
        "The chosen player won't be able to use their night action."
    ),
    ROLE_LAWYER: (
        "Once per game, at night, choose a player you want to protect.\n\n"
        "If that player is voted out the next day, they will stay in the game instead."
    ),
    ROLE_SUICIDE: (
        "You have no night actions.\n\n"
        "Your goal is to get voted out during the day. If that happens, you win."
    ),
    ROLE_HOBO: (
        "You have no fixed home, so the mafia can't find you at night — "
        "their kill has no effect on you.\n\n"
        "This does not protect you from the maniac or from voting."
    ),
    ROLE_LUCKY: (
        "You got lucky: the first attempt to kill you (by mafia or maniac) will fail.\n\n"
        "Be careful afterwards — luck won't save you twice."
    ),
    ROLE_KAMIKAZE: (
        "If you're killed at night or voted out during the day — "
        "you explode and take a random player down with you."
    ),
    ROLE_JOURNALIST: (
        "Each night investigate one player.\n\n"
        "In the morning, their role will be revealed anonymously to the group chat."
    ),
}

ROLE_DESCRIPTIONS_KK = {
    ROLE_DON: (
        "Сен — мафияның Донысың.\n\n"
        "Әр түні қалған мафиямен бірге құрбан таңда.\n\n"
        "Ерекшелігі: Детектив тексергенде сен бейбіт тұрғын болып көрінесің."
    ),
    ROLE_MAFIA: (
        "Сен мафия командасындасың.\n\n"
        "Әр түні басқа мафиозилермен бірге өлтіретін ойыншыны таңда.\n\n"
        "Мақсат: бейбіт тұрғындарды құрту."
    ),
    ROLE_DETECTIVE: (
        "Әр түні бір ойыншыны тексер.\n\n"
        "Түннен кейін ол мафия ма, жоқ па білесің "
        "(Дон тексеруді алдай алады)."
    ),
    ROLE_SERGEANT: (
        "Әр түні күдіктіге ата аласың.\n\n"
        "Егер ол мафия болса — қаза табады. Қателессең — атыс ешкімге зиян тигізбейді."
    ),
    ROLE_DOCTOR: (
        "Әр түні емдеу үшін ойыншыны таңда.\n\n"
        "Егер осы ойыншыны өлтіруге тырысса — ол аман қалады."
    ),
    ROLE_MANIAC: (
        "Сен — жалғыз маньякпын.\n\n"
        "Әр түні мафияға тәуелсіз құрбан таңда.\n\n"
        "Мақсат: ойында жалғыз тірі қалу."
    ),
    ROLE_HOOKER: (
        "Әр түні ойыншыны алаңдату үшін таңда.\n\n"
        "Таңдалған ойыншы өзінің түнгі әрекетін қолдана алмайды."
    ),
    ROLE_LAWYER: (
        "Ойын барысында бір рет түнде қорғағың келетін ойыншыны таңда.\n\n"
        "Егер осы ойыншы келесі күні дауыс беру арқылы шығарылса — "
        "ол ойында қалады."
    ),
    ROLE_SUICIDE: (
        "Сенде түнгі әрекеттер жоқ.\n\n"
        "Мақсатың — күндіз дауыс беру арқылы шығарылу. Егер бұл болса — жеңесің."
    ),
    ROLE_HOBO: (
        "Сенде тұрақты үй жоқ, сондықтан мафия сені түнде таба алмайды — "
        "олардың өлтіруі саған әсер етпейді.\n\n"
        "Бұл маньяктан және дауыс беруден құтқармайды."
    ),
    ROLE_LUCKY: (
        "Саған сәт түсті: сені өлтірудің бірінші әрекеті (мафия немесе маньяк) "
        "сәтсіз болады.\n\n"
        "Одан кейін абай бол — сәт екінші рет қайталанбайды."
    ),
    ROLE_KAMIKAZE: (
        "Егер сені түнде өлтірсе немесе дауыс беру арқылы шығарса — "
        "жарылып, өзіңмен бірге кездейсоқ ойыншыны ала кетесің."
    ),
    ROLE_JOURNALIST: (
        "Әр түні бір ойыншыны тергей аласың.\n\n"
        "Таңертең оның рөлі туралы ақпарат жалпы чатқа анонимді түрде келеді."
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
    ROLE_DETECTIVE: "🕵️ Detective",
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
}

ROLE_NAMES_KK = {
    ROLE_TOWNIE: "👨🏼 Тату тұрғын",
    ROLE_DON: "🤵🏻 Дон",
    ROLE_MAFIA: "🤵🏼 Мафия",
    ROLE_DETECTIVE: "🕵️ Детектив",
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

    print(f"✅ Загружено пользователей из PostgreSQL: {len(users)}")


async def save_user(user_id):
    user = users.get(user_id)
    if not user:
        return

    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO users (
                telegram_id, name, money, diamonds, protection,
                documents, active_role, language
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            ON CONFLICT (telegram_id) DO UPDATE SET
                name = EXCLUDED.name,
                money = EXCLUDED.money,
                diamonds = EXCLUDED.diamonds,
                protection = EXCLUDED.protection,
                documents = EXCLUDED.documents,
                active_role = EXCLUDED.active_role,
                language = EXCLUDED.language,
                updated_at = NOW()
            """,
            user_id,
            user.get("name", ""),
            int(user.get("money", 0)),
            int(user.get("diamonds", 0)),
            int(user.get("protection", 0)),
            int(user.get("documents", 0)),
            str(user.get("active_role", 0)),
            user.get("language", "kk"),
        )


async def save_users():
    """Сохраняет текущее состояние всех пользователей в PostgreSQL."""
    if not users:
        return

    pool = await get_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            for user_id, user in users.items():
                await conn.execute(
                    """
                    INSERT INTO users (
                        telegram_id, name, money, diamonds, protection,
                        documents, active_role, language
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                    ON CONFLICT (telegram_id) DO UPDATE SET
                        name = EXCLUDED.name,
                        money = EXCLUDED.money,
                        diamonds = EXCLUDED.diamonds,
                        protection = EXCLUDED.protection,
                        documents = EXCLUDED.documents,
                        active_role = EXCLUDED.active_role,
                        language = EXCLUDED.language,
                        updated_at = NOW()
                    """,
                    user_id,
                    user.get("name", ""),
                    int(user.get("money", 0)),
                    int(user.get("diamonds", 0)),
                    int(user.get("protection", 0)),
                    int(user.get("documents", 0)),
                    str(user.get("active_role", 0)),
                    user.get("language", "kk"),
                )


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
            asyncio.get_running_loop().create_task(save_user(user_id))
        except RuntimeError:
            pass

    return users[user_id]


# ---------------------------------------------------------
# ЛОКАЛИЗАЦИЯ
# ---------------------------------------------------------
# Поддерживаются только три языка: русский, английский и казахский.
# Все три полностью переведены (см. LOCALES ниже) и переключаются
# мгновенно — интерфейс сразу обновляется на выбранный язык.

LANGUAGES = [
    ("ru", "🇷🇺 Русский"),
    ("en", "🇺🇸 English"),
    ("kk", "🇰🇿 Қазақша"),
]

LOCALES = {
    "ru": {
        "greeting": "Привет!\nЯ 🕵️ бот-ведущий игры Мафия.",
        "btn_add_to_chat": "🕵️ Добавить игру в свой чат",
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
        "shop_active_role_desc": "Даёт 99% шанс получить активную роль",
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
        "greeting": "Сәлем!\nМен 🕵️ Мафия ойынының жүргізуші-ботымын.",
        "btn_add_to_chat": "🕵️ Ойынды өз чатыңа қосу",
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
        "shop_active_role_desc": "99% белсенді рөл түсуіне мүмкіндік береді",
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
        "greeting": "Hi!\nI'm the 🕵️ Mafia game host bot.",
        "btn_add_to_chat": "🕵️ Add the game to your chat",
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
        "shop_active_role_desc": "Gives a 99% chance to get an active role",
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
    (1, 147),
    (5, 671),
    (10, 1222),
    (15, 1651),
    (30, 2934),
    (50, 4276),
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

    for code, label in LANGUAGES:
        builder.button(text=label, callback_data=f"lang:{code}")

    builder.button(text="◀️ Back / Назад / Артқа", callback_data="menu:back_main")

    # Три языка в один ряд, кнопка "назад" отдельным рядом снизу.
    builder.adjust(len(LANGUAGES), 1)

    return builder.as_markup()


def profile_text(user_id):

    profile = get_user(user_id)

    return (
        t(user_id, "profile_title", name=mention(user_id, profile["name"])) + "\n\n"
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
            text=f"💎 {amount} ≈ {price} KZT",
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
    ROLE_KAMIKAZE, ROLE_JOURNALIST,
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
    await callback.answer()


@dp.callback_query(lambda c: c.data == "menu:language")
async def menu_language(callback: CallbackQuery):

    user_id = callback.from_user.id
    get_user(user_id, callback.from_user.full_name)

    await safe_edit_message(
        callback.message,
        t(user_id, "lang_choose"),
        language_keyboard(),
    )
    await callback.answer()


@dp.callback_query(lambda c: c.data.startswith("lang:"))
async def menu_language_set(callback: CallbackQuery):

    code = callback.data.split(":", 1)[1]
    user_id = callback.from_user.id
    profile = get_user(user_id, callback.from_user.full_name)

    if code not in dict(LANGUAGES):
        await callback.answer("❌", show_alert=True)
        return

    profile["language"] = code
    await save_users()

    # Сразу отвечаем на выбранном языке и мгновенно перерисовываем
    # главное меню в новом языке — без дополнительных нажатий.
    await callback.answer(t(user_id, "lang_saved"))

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
    await callback.answer()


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
    await callback.answer()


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
    await callback.answer()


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
    await callback.answer()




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
    await callback.answer()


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
    await callback.answer()


@dp.callback_query(lambda c: c.data.startswith("shop:buy:"))
async def shop_buy(callback: CallbackQuery):

    item_key = callback.data.split(":")[2]
    user_id = callback.from_user.id
    profile = get_user(user_id, callback.from_user.full_name)

    item = SHOP_ITEMS.get(item_key)

    if not item:
        await callback.answer("❌", show_alert=True)
        return

    if profile[item["currency"]] < item["cost"]:
        key = (
            "not_enough_diamonds"
            if item["currency"] == "diamonds"
            else "not_enough_money"
        )
        await callback.answer(t(user_id, key), show_alert=True)
        return

    profile[item["currency"]] -= item["cost"]
    profile[item["stat"]] += 1

    await save_users()

    await callback.answer(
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
    await callback.answer()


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
    await callback.answer()


async def send_purchase_invoice(callback, kind, amount, price_kzt, title, label):

    user_id = callback.from_user.id

    if not PROVIDER_TOKEN:
        await callback.answer(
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
        await callback.answer()
    except Exception:
        await callback.answer(
            t(user_id, "payments_not_configured"),
            show_alert=True,
        )


@dp.callback_query(lambda c: c.data.startswith("diamond:buy:"))
async def diamond_buy(callback: CallbackQuery):

    amount = int(callback.data.split(":")[2])
    price = dict(DIAMOND_PACKAGES).get(amount)

    if price is None:
        await callback.answer("❌", show_alert=True)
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
        await callback.answer("❌", show_alert=True)
        return

    await send_purchase_invoice(
        callback, "money", amount, price,
        title=f"💵 {amount}",
        label=f"{amount} ақша / money",
    )


@dp.pre_checkout_query()
async def pre_checkout_handler(pre_checkout_query: PreCheckoutQuery):
    await bot.answer_pre_checkout_query(pre_checkout_query.id, ok=True)


@dp.message(F.successful_payment)
async def successful_payment_handler(message: Message):

    payload = message.successful_payment.invoice_payload
    parts = payload.split(":")

    if len(parts) != 3:
        return

    kind, amount_text, user_id_text = parts

    try:
        amount = int(amount_text)
        user_id = int(user_id_text)
    except ValueError:
        return

    profile = get_user(user_id, message.from_user.full_name)

    if kind == "diamond":
        profile["diamonds"] += amount
    elif kind == "money":
        profile["money"] += amount

    await save_users()

    await message.answer(
        profile_text(user_id),
        reply_markup=profile_keyboard(user_id),
        parse_mode="HTML",
    )


# =========================================================
# TRUE-MAFIA-LIKE GROUP PRESENTATION
# =========================================================

def alive_roster_text(game):
    lines = ["<b>Тірі ойыншылар:</b>"]
    for i, (pid, player) in enumerate(
        [(pid, p) for pid, p in game["players"].items() if p["alive"]], 1
    ):
        lines.append(f"{i}. {mention(pid, player['name'])}")
    return "\n".join(lines)


def role_summary_text(game):
    counts = {}
    for p in alive_players(game):
        label = ROLE_NAMES_KK.get(p["role"], ROLE_NAMES.get(p["role"], p["role"]))
        counts[label] = counts.get(label, 0) + 1
    return ", ".join(f"{name} - {count}" for name, count in counts.items())


async def send_alive_roster(chat_id, game, seconds=None):
    text = alive_roster_text(game)
    if seconds is not None:
        text += f"\n\n<b>Ұйықтауға {seconds} секунд қалды</b>"
    await bot.send_message(chat_id, text, parse_mode="HTML")


async def send_night_banner(chat_id, game):
    await bot.send_message(
        chat_id,
        "🌃 <b>Түн болды</b>\n"
        "Далаға тек ең батыл және қорықпайтын адамдар шығады. "
        "Күндіз олардың тірісін санаймыз...",
        parse_mode="HTML",
    )


async def send_morning_banner(chat_id, game):
    await bot.send_message(
        chat_id,
        f"🌇 <b>{game['day'] + 1}-ші күн</b>\n"
        "Күн шығып, өткен түнде төгілген қанды қатырады...",
        parse_mode="HTML",
    )


# =========================================================
# START REAL GAME
# =========================================================

async def start_real_game(chat_id):

    if chat_id not in games:
        return

    game = games[chat_id]
    player_items = list(game["players"].items())

    roles = get_roles(len(player_items))
    random.shuffle(roles)

    for (player_id, player), role in zip(player_items, roles):
        player["role"] = role
        player["alive"] = True
        player["ability_used"] = False
        player["shield_used"] = False

    for player_id, player in player_items:

        profile = get_user(player_id, player["name"])

        if profile.get("active_role", 0) <= 0:
            continue

        if player["role"] == ROLE_TOWNIE and random.random() < 0.99:

            others = [
                (pid, p) for pid, p in player_items
                if pid != player_id and p["role"] != ROLE_TOWNIE
            ]

            if others:
                swap_id, swap_player = random.choice(others)
                player["role"], swap_player["role"] = (
                    swap_player["role"],
                    player["role"],
                )

        profile["active_role"] -= 1

    await save_users()

    game["started"] = True
    game["phase"] = "starting"
    game["day"] = 0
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
    }

    game["votes"] = {}
    game["night_deaths"] = []
    game["journalist_reports"] = []
    game["lawyer_protect_target"] = None

    await bot.send_message(
        chat_id,
        "🎭 ИГРА НАЧИНАЕТСЯ!\n\n"
        f"👥 Игроков: {len(player_items)}\n"
        "📩 Проверяйте личные сообщения бота."
    )

    for player_id, player in game["players"].items():

        player_lang = get_lang(player_id)

        try:
            await bot.send_message(
                player_id,
                f"{t(player_id, 'your_role_title')}\n\n"
                f"{role_name(player['role'], player_lang)}\n\n"
                f"{role_description(player['role'], player_lang)}"
            )
        except Exception:
            pass

    await asyncio.sleep(2)

    await night_phase(chat_id)


# =========================================================
# NIGHT ACTION CONFIG
# =========================================================

ROLE_TO_ACTION = {
    ROLE_DON: "mafia",
    ROLE_MAFIA: "mafia",
    ROLE_DOCTOR: "doctor",
    ROLE_DETECTIVE: "detective",
    ROLE_SERGEANT: "sergeant",
    ROLE_MANIAC: "maniac",
    ROLE_HOOKER: "hooker",
    ROLE_LAWYER: "lawyer",
    ROLE_JOURNALIST: "journalist",
}

NO_SELF_ACTIONS = {
    "detective", "sergeant", "maniac", "hooker", "journalist"
}

NIGHT_ACTION_ORDER = [
    "mafia", "doctor", "detective", "sergeant",
    "maniac", "hooker", "lawyer", "journalist",
]

ACTION_PROMPTS = {
    "mafia": ("🔫 МАФИЯ", "Выберите цель для устранения:"),
    "doctor": ("👨‍⚕️ ДОКТОР", "Кого ты хочешь спасти?"),
    "detective": ("🕵️ ДЕТЕКТИВ", "Кого ты хочешь проверить?"),
    "sergeant": ("👮 СЕРЖАНТ", "В кого ты стреляешь?"),
    "maniac": ("🔪 МАНЬЯК", "Выбери свою жертву:"),
    "hooker": ("💃 ПУТАНА", "Кого ты хочешь отвлечь этой ночью?"),
    "lawyer": (
        "👨‍⚖️ АДВОКАТ",
        "Кого ты хочешь защитить от завтрашнего голосования?\n(способность одноразовая)"
    ),
    "journalist": ("📰 ЖУРНАЛИСТ", "Кого ты хочешь расследовать?"),
}

ACTION_CONFIRM_TITLES = {
    "mafia": "🔫 ЦЕЛЬ ВЫБРАНА",
    "doctor": "👨‍⚕️ ЛЕЧЕНИЕ ВЫБРАНО",
    "detective": "🕵️ ПРОВЕРКА ЗАПЛАНИРОВАНА",
    "sergeant": "👮 ВЫСТРЕЛ ЗАПЛАНИРОВАН",
    "maniac": "🔪 ЖЕРТВА ВЫБРАНА",
    "hooker": "💃 ЦЕЛЬ ВЫБРАНА",
    "lawyer": "👨‍⚖️ ПОДЗАЩИТНЫЙ ВЫБРАН",
    "journalist": "📰 ОБЪЕКТ РАССЛЕДОВАНИЯ ВЫБРАН",
}


def expected_actors(game, action):

    if action == "mafia":
        pool = alive_mafia(game)
    elif action == "lawyer":
        pool = [
            p for p in alive_by_role(game, ROLE_LAWYER)
            if not p.get("ability_used")
        ]
    else:
        role = {
            "doctor": ROLE_DOCTOR,
            "detective": ROLE_DETECTIVE,
            "sergeant": ROLE_SERGEANT,
            "maniac": ROLE_MANIAC,
            "hooker": ROLE_HOOKER,
            "journalist": ROLE_JOURNALIST,
        }.get(action)

        pool = alive_by_role(game, role) if role else []

    return [get_player_id(game, p) for p in pool]


def action_targets(game, action, actor_id):

    alive = alive_players(game)

    if action == "mafia":
        return [p for p in alive if not is_mafia_role(p["role"])]

    if action in ("doctor", "lawyer"):
        return alive

    return [p for p in alive if get_player_id(game, p) != actor_id]


# =========================================================
# NIGHT KEYBOARD
# =========================================================

def night_keyboard(game, targets, action):

    builder = InlineKeyboardBuilder()

    for target in targets:

        target_id = get_player_id(game, target)

        builder.button(
            text=f"👤 {short_name(target['name'])}",
            callback_data=f"night:{action}:{target_id}:{game['round_id']}"
        )

    builder.adjust(1)

    return builder.as_markup()


# =========================================================
# NIGHT STATUS
# =========================================================

def night_status(game):

    labels = {
        "mafia": "🔫 Мафия",
        "doctor": "👨‍⚕️ Доктор",
        "detective": "🕵️ Детектив",
        "sergeant": "👮 Сержант",
        "maniac": "🔪 Маньяк",
        "hooker": "💃 Путана",
        "lawyer": "👨‍⚖️ Адвокат",
        "journalist": "📰 Журналист",
    }

    lines = ["🌙 НОЧЬ", ""]

    for action in NIGHT_ACTION_ORDER:

        actors = expected_actors(game, action)

        if not actors:
            continue

        done = sum(1 for pid in actors if pid in game["night_actions"][action])

        lines.append(f"{labels[action]}: {done}/{len(actors)}")

    return "\n".join(lines)


# =========================================================
# NIGHT
# =========================================================

async def night_phase(chat_id):

    if chat_id not in games:
        return

    game = games[chat_id]

    await cancel_timer(game)

    game["phase"] = "night"
    game["round_id"] += 1

    current_round = game["round_id"]

    game["night_actions"] = {
        "mafia": {},
        "doctor": {},
        "detective": {},
        "sergeant": {},
        "maniac": {},
        "hooker": {},
        "lawyer": {},
        "journalist": {},
    }

    await send_night_banner(chat_id, game)
    await send_alive_roster(chat_id, game, NIGHT_TIME)

    for action in NIGHT_ACTION_ORDER:

        actor_ids = expected_actors(game, action)

        if not actor_ids:
            continue

        title, prompt = ACTION_PROMPTS[action]

        for actor_id in actor_ids:

            targets = action_targets(game, action, actor_id)

            if not targets:
                continue

            try:
                await bot.send_message(
                    actor_id,
                    f"{title}\n\n{prompt}",
                    reply_markup=night_keyboard(game, targets, action)
                )
            except Exception:
                pass

    await try_resolve_night(chat_id)

    if chat_id not in games:
        return

    if games[chat_id]["phase"] != "night":
        return

    start_timer(games[chat_id], night_timeout(chat_id, current_round))


# =========================================================
# NIGHT CALLBACK
# =========================================================

@dp.callback_query(lambda c: (c.data and c.data.startswith("night:")))
async def night_action(callback: CallbackQuery):

    parts = callback.data.split(":")

    if len(parts) != 4:
        await callback.answer("❌ Некорректное действие.", show_alert=True)
        return

    _, action, target_id_text, round_text = parts

    try:
        target_id = int(target_id_text)
        round_id = int(round_text)
    except ValueError:
        await callback.answer("❌ Ошибка действия.", show_alert=True)
        return

    user_id = callback.from_user.id

    game_chat_id = None
    game = None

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
        await callback.answer("❌ Игра не найдена.", show_alert=True)
        return

    if game["phase"] != "night":
        await callback.answer("❌ Ночь уже закончилась.", show_alert=True)
        return

    if round_id != game["round_id"]:
        await callback.answer("❌ Это действие уже устарело.", show_alert=True)
        return

    player = game["players"].get(user_id)

    if not player or not player["alive"]:
        await callback.answer("💀 Ты мёртв.", show_alert=True)
        return

    expected_action = ROLE_TO_ACTION.get(player["role"])

    if expected_action != action:
        await callback.answer("❌ Это действие тебе недоступно.", show_alert=True)
        return

    if action == "lawyer" and player.get("ability_used"):
        await callback.answer("❌ Способность уже использована.", show_alert=True)
        return

    target = game["players"].get(target_id)

    if not target or not target["alive"]:
        await callback.answer("❌ Игрок уже недоступен.", show_alert=True)
        return

    if action in NO_SELF_ACTIONS and target_id == user_id:
        await callback.answer("❌ Нельзя выбрать самого себя.", show_alert=True)
        return

    if action == "mafia" and is_mafia_role(target["role"]):
        await callback.answer("❌ Нельзя выбрать другого мафиози.", show_alert=True)
        return

    game["night_actions"][action][user_id] = target_id

    text = f"{ACTION_CONFIRM_TITLES[action]}\n\nИгрок: {target['name']}"

    await safe_edit_message(callback.message, text)
    await callback.answer("✅ Действие принято.")

    await try_resolve_night(game_chat_id)


# =========================================================
# NIGHT RESOLUTION CHECK
# =========================================================

async def try_resolve_night(chat_id):

    if chat_id not in games:
        return

    game = games[chat_id]

    if game["phase"] != "night":
        return

    for action in NIGHT_ACTION_ORDER:
        for player_id in expected_actors(game, action):
            if player_id not in game["night_actions"][action]:
                return

    await resolve_night(chat_id)


# =========================================================
# NIGHT TIMEOUT
# =========================================================

async def night_timeout(chat_id, round_id):

    try:
        await asyncio.sleep(NIGHT_TIME)
    except asyncio.CancelledError:
        return

    if chat_id not in games:
        return

    game = games[chat_id]

    if game["phase"] != "night":
        return

    if game["round_id"] != round_id:
        return

    mafia_target_ids = [
        player_id
        for player_id, player in game["players"].items()
        if (player["alive"] and not is_mafia_role(player["role"]))
    ]

    for mafia_id in expected_actors(game, "mafia"):
        if mafia_id not in game["night_actions"]["mafia"] and mafia_target_ids:
            game["night_actions"]["mafia"][mafia_id] = random.choice(mafia_target_ids)

    for action in [
        "doctor", "detective", "sergeant",
        "maniac", "hooker", "lawyer", "journalist",
    ]:
        for player_id in expected_actors(game, action):
            if player_id not in game["night_actions"][action]:
                try:
                    await bot.send_message(
                        player_id,
                        "⏱️ Время вышло.\n\nТы не успел(а) сделать выбор этой ночью."
                    )
                except Exception:
                    pass

    await bot.send_message(
        chat_id,
        "⏱️ Время ночи закончилось.\n\nБот автоматически обработал пропущенные действия."
    )

    await resolve_night(chat_id)


# =========================================================
# RESOLVE NIGHT
# =========================================================

async def resolve_night(chat_id):

    if chat_id not in games:
        return

    game = games[chat_id]

    if game["phase"] != "night":
        return

    await cancel_timer(game)

    game["phase"] = "resolving"

    na = game["night_actions"]

    blocked_ids = set(na["hooker"].values())

    mafia_votes = {}

    for mafia in alive_mafia(game):

        mafia_id = get_player_id(game, mafia)

        if mafia_id in blocked_ids:
            continue

        target_id = na["mafia"].get(mafia_id)

        if target_id:
            mafia_votes[target_id] = mafia_votes.get(target_id, 0) + 1

    mafia_target_id = None

    if mafia_votes:
        max_votes = max(mafia_votes.values())
        leaders = [tid for tid, v in mafia_votes.items() if v == max_votes]
        mafia_target_id = random.choice(leaders)

    doctor_target_id = None

    for doctor in alive_by_role(game, ROLE_DOCTOR):
        doctor_id = get_player_id(game, doctor)
        if doctor_id in blocked_ids:
            continue
        doctor_target_id = na["doctor"].get(doctor_id)
        if doctor_target_id:
            break

    maniac_target_id = None

    for maniac in alive_by_role(game, ROLE_MANIAC):
        maniac_id = get_player_id(game, maniac)
        if maniac_id in blocked_ids:
            continue
        maniac_target_id = na["maniac"].get(maniac_id)
        if maniac_target_id:
            break

    sergeant_messages = {}
    attacks = []

    if mafia_target_id:
        attacks.append(("mafia", mafia_target_id))

    if maniac_target_id:
        attacks.append(("maniac", maniac_target_id))

    for sergeant in alive_by_role(game, ROLE_SERGEANT):

        sergeant_id = get_player_id(game, sergeant)

        if sergeant_id in blocked_ids:
            continue

        target_id = na["sergeant"].get(sergeant_id)

        if not target_id:
            continue

        target = game["players"].get(target_id)

        if target and is_mafia_role(target["role"]):
            attacks.append(("sergeant", target_id))
            sergeant_messages[sergeant_id] = ("hit", target_id)
        else:
            sergeant_messages[sergeant_id] = ("miss", target_id)

    killed_this_night = []
    processed_targets = set()

    for source, target_id in attacks:

        if target_id in processed_targets:
            continue

        target = game["players"].get(target_id)

        if not target or not target["alive"]:
            continue

        processed_targets.add(target_id)

        saved = False

        if doctor_target_id == target_id:
            saved = True

        if source == "mafia" and target["role"] == ROLE_HOBO:
            saved = True

        target_profile = get_user(target_id, target["name"])

        if not saved and target_profile.get("protection", 0) > 0:

            target_profile["protection"] -= 1
            await save_users()
            saved = True

            try:
                await bot.send_message(
                    target_id,
                    "🛡 ҚОРҒАНЫС ІСКЕ ҚОСЫЛДЫ!\n\n"
                    "Сатып алған қорғанысың сені өлімнен сақтап қалды. (Қорғаныс саны: -1)"
                )
            except Exception:
                pass

        if (
            not saved
            and target["role"] == ROLE_LUCKY
            and not target.get("shield_used")
        ):

            target["shield_used"] = True
            saved = True

            try:
                await bot.send_message(
                    target_id,
                    "🍀 ТЕБЕ ПОВЕЗЛО!\n\nЭтой ночью на тебя напали, но ты чудом выжил(а)."
                )
            except Exception:
                pass

        if saved:
            continue

        target["alive"] = False
        killed_this_night.append(target)

        if target["role"] == ROLE_KAMIKAZE:

            candidates = [pid for pid in alive_player_ids(game) if pid != target_id]

            if candidates:
                victim_id = random.choice(candidates)
                victim = game["players"][victim_id]
                victim["alive"] = False
                killed_this_night.append(victim)

    game["night_deaths"] = killed_this_night

    for detective in alive_by_role(game, ROLE_DETECTIVE):

        detective_id = get_player_id(game, detective)

        if detective_id in blocked_ids:
            continue

        target_id = na["detective"].get(detective_id)

        if not target_id:
            continue

        target = game["players"].get(target_id)

        if not target:
            continue

        target_profile = get_user(target_id, target["name"])

        if target["role"] == ROLE_DON:
            result = "🟢 НЕ МАФИЯ"
        elif (
            is_mafia_role(target["role"])
            and target_profile.get("documents", 0) > 0
        ):
            target_profile["documents"] -= 1
            await save_users()
            result = "🟢 НЕ МАФИЯ"

            try:
                await bot.send_message(
                    target_id,
                    "📁 ЖАЛҒАН ҚҰЖАТ ІСКЕ ҚОСЫЛДЫ!\n\n"
                    "Детективтің тексеруінен сәтті жасырындың. (Құжат саны: -1)"
                )
            except Exception:
                pass
        elif is_mafia_role(target["role"]):
            result = "🔴 МАФИЯ"
        else:
            result = "🟢 НЕ МАФИЯ"

        try:
            await bot.send_message(
                detective_id,
                "🕵️ РЕЗУЛЬТАТ ПРОВЕРКИ\n\n"
                f"Игрок: {target['name']}\n\n"
                f"Результат: {result}"
            )
        except Exception:
            pass

    for sergeant_id, (outcome, target_id) in sergeant_messages.items():

        target = game["players"].get(target_id)
        name = target["name"] if target else "?"

        if outcome == "hit":
            text = f"👮 ВЫСТРЕЛ ТОЧНЫЙ\n\nТы обезвредил(а) мафиози: {name}"
        else:
            text = (
                f"👮 ПРОМАХ\n\n{name} оказался(ась) не мафией. Никто не пострадал."
            )

        try:
            await bot.send_message(sergeant_id, text)
        except Exception:
            pass

    journalist_reports = []

    for journalist in alive_by_role(game, ROLE_JOURNALIST):

        journalist_id = get_player_id(game, journalist)

        if journalist_id in blocked_ids:
            continue

        target_id = na["journalist"].get(journalist_id)

        if not target_id:
            continue

        target = game["players"].get(target_id)

        if target:
            journalist_reports.append((target["name"], target["role"]))

    game["journalist_reports"] = journalist_reports

    lawyer_protect_target = None

    for lawyer in alive_by_role(game, ROLE_LAWYER):

        lawyer_id = get_player_id(game, lawyer)

        if lawyer_id in blocked_ids:
            continue

        if lawyer.get("ability_used"):
            continue

        target_id = na["lawyer"].get(lawyer_id)

        if target_id:
            lawyer_protect_target = target_id
            lawyer["ability_used"] = True
            break

    game["lawyer_protect_target"] = lawyer_protect_target

    await asyncio.sleep(2)

    await morning_phase(chat_id)


# =========================================================
# MORNING
# =========================================================

async def morning_phase(chat_id):
    if chat_id not in games:
        return

    game = games[chat_id]
    game["phase"] = "morning"

    await send_morning_banner(chat_id, game)
    game["day"] += 1

    deaths = game.get("night_deaths") or []

    if deaths:
        for player in deaths:
            role = player["role"]
            role_label = ROLE_NAMES_KK.get(role, ROLE_NAMES.get(role, role))
            await bot.send_message(
                chat_id,
                f"Түнде {role_label} <b>{esc(player['name'])}</b> "
                "аяусыз өлтірілген болды...",
                parse_mode="HTML",
            )
    else:
        await bot.send_message(chat_id, "✨ Бұл түні ешкім өлген жоқ.")

    reports = game.get("journalist_reports") or []
    for name, role in reports:
        await bot.send_message(
            chat_id,
            f"📰 Журналистің тергеуі: <b>{esc(name)}</b> — "
            f"{ROLE_NAMES_KK.get(role, ROLE_NAMES.get(role, role))}",
            parse_mode="HTML",
        )

    if await check_winner(chat_id):
        return

    alive_count = len(alive_players(game))
    await bot.send_message(
        chat_id,
        alive_roster_text(game)
        + "\n\n<b>Олардың кейбіреулері:</b>\n"
        + role_summary_text(game)
        + f"\n<b>Барлығы: {alive_count} адам.</b>\n\n"
        "Түн нәтижесін талқылау, тергеу жұмыстарын жүргізу уақыты келді...",
        parse_mode="HTML",
    )

    await discussion_phase(chat_id)


# =========================================================
# DISCUSSION
# =========================================================

async def discussion_phase(chat_id):

    if chat_id not in games:
        return

    game = games[chat_id]

    await cancel_timer(game)

    game["phase"] = "discussion"

    await bot.send_message(
        chat_id,
        "🗣️ ОБСУЖДЕНИЕ\n\n"
        "Обсуждайте, кто может быть мафией.\n\n"
        f"⏱️ Время: {DISCUSSION_TIME} секунд."
    )

    current_round = game["round_id"]

    start_timer(game, discussion_timer(chat_id, current_round))


async def discussion_timer(chat_id, round_id):

    try:
        await asyncio.sleep(DISCUSSION_TIME)
    except asyncio.CancelledError:
        return

    if chat_id not in games:
        return

    game = games[chat_id]

    if game["phase"] != "discussion":
        return

    if game["round_id"] != round_id:
        return

    await voting_phase(chat_id)


# =========================================================
# VOTING KEYBOARD
# =========================================================

def voting_keyboard(game, voter_id=None):
    builder = InlineKeyboardBuilder()
    for player_id, player in game["players"].items():
        if not player["alive"]:
            continue
        builder.button(
            text=f"👤 {short_name(player['name'])}",
            callback_data=f"vote:{player_id}:{game['round_id']}"
        )
    builder.adjust(2)
    return builder.as_markup()


# =========================================================
# VOTING
# =========================================================

async def voting_phase(chat_id):
    if chat_id not in games:
        return

    game = games[chat_id]
    await cancel_timer(game)
    game["phase"] = "voting"
    game["round_id"] += 1
    current_round = game["round_id"]
    game["votes"] = {}

    await bot.send_message(
        chat_id,
        "⚖️ <b>Айыптыларды табу және жазалау уақыты келді.</b>\n"
        f"Дауыс беру {VOTING_TIME} секундқа созылады",
        reply_markup=voting_keyboard(game),
        parse_mode="HTML",
    )

    start_timer(game, voting_timeout(chat_id, current_round))


# =========================================================
# VOTE CALLBACK
# =========================================================

@dp.callback_query(lambda c: (c.data and c.data.startswith("vote:")))
async def vote_player(callback: CallbackQuery):

    parts = callback.data.split(":")

    if len(parts) != 3:
        await callback.answer("❌ Ошибка голосования.", show_alert=True)
        return

    try:
        target_id = int(parts[1])
        round_id = int(parts[2])
    except ValueError:
        await callback.answer("❌ Ошибка.", show_alert=True)
        return

    user_id = callback.from_user.id

    game_chat_id = None
    game = None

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
        await callback.answer("❌ Игра не найдена.", show_alert=True)
        return

    if game["phase"] != "voting":
        await callback.answer("❌ Голосование уже закончилось.", show_alert=True)
        return

    if round_id != game["round_id"]:
        await callback.answer("❌ Это старое голосование.", show_alert=True)
        return

    player = game["players"].get(user_id)

    if not player or not player["alive"]:
        await callback.answer("💀 Ты мёртв.", show_alert=True)
        return

    if user_id in game["votes"]:
        await callback.answer("❌ Ты уже проголосовал.", show_alert=True)
        return

    target = game["players"].get(target_id)

    if not target or not target["alive"]:
        await callback.answer("❌ Этот игрок уже недоступен.", show_alert=True)
        return

    if target_id == user_id:
        await callback.answer("❌ Нельзя голосовать за себя.", show_alert=True)
        return

    game["votes"][user_id] = target_id

    await callback.answer("✅ Голос принят.")

    voter_name = game["players"][user_id]["name"]
    await bot.send_message(
        game_chat_id,
        f"{mention(user_id, voter_name)} өз дауысын "
        f"{mention(target_id, target['name'])} үшін берді",
        parse_mode="HTML",
    )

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

    alive_ids = alive_player_ids(game)

    for player_id in alive_ids:
        if player_id not in game["votes"]:
            return

    await resolve_voting(chat_id)


# =========================================================
# VOTING TIMEOUT
# =========================================================

async def voting_timeout(chat_id, round_id):

    try:
        await asyncio.sleep(VOTING_TIME)
    except asyncio.CancelledError:
        return

    if chat_id not in games:
        return

    game = games[chat_id]

    if game["phase"] != "voting":
        return

    if game["round_id"] != round_id:
        return

    alive_ids = alive_player_ids(game)

    missing = [pid for pid in alive_ids if pid not in game["votes"]]

    if missing:
        await bot.send_message(
            chat_id,
            "⏱️ Время голосования закончилось.\n\n"
            f"❌ Не проголосовали: {len(missing)}\n"
            "Их голоса учитываться не будут."
        )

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

    await cancel_timer(game)

    game["phase"] = "resolving_vote"

    vote_counts = {}

    for target_id in game["votes"].values():
        vote_counts[target_id] = vote_counts.get(target_id, 0) + 1

    if not vote_counts:

        await bot.send_message(
            chat_id,
            "🗳️ Никто не получил голосов.\n\nНикто не исключён."
        )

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

        await bot.send_message(chat_id, text, parse_mode="HTML")

        await asyncio.sleep(3)

        await night_phase(chat_id)

        return

    eliminated_id = leaders[0]

    sorted_votes = sorted(vote_counts.items(), key=lambda x: x[1], reverse=True)

    votes_text = ""

    for target_id, count in sorted_votes:
        votes_text += f"👤 {get_name(game, target_id)} — {count} голосов\n"

    if eliminated_id == game.get("lawyer_protect_target"):

        text = (
            "🗳️ РЕЗУЛЬТАТ ГОЛОСОВАНИЯ\n\n"
            f"{votes_text}\n"
            f"⚖️ {get_name(game, eliminated_id)} должен(на) был(а) быть исключён(а),\n"
            "но Адвокат успел(а) его(её) защитить! Игрок остаётся в игре."
        )

        await bot.send_message(chat_id, text)

        game["lawyer_protect_target"] = None

        await asyncio.sleep(3)

        await night_phase(chat_id)

        return

    eliminated = game["players"][eliminated_id]
    eliminated["alive"] = False

    exploded_victim = None

    if eliminated["role"] == ROLE_KAMIKAZE:

        candidates = [pid for pid in alive_player_ids(game) if pid != eliminated_id]

        if candidates:
            victim_id = random.choice(candidates)
            exploded_victim = game["players"][victim_id]
            exploded_victim["alive"] = False

    text = (
        "🗳️ <b>Дауыс беру нәтижесі:</b>\n"
        f"{votes_text}\n"
        f"<b>{esc(eliminated['name'])}</b> дегенді асамыз! :)\n"
        f"{esc(eliminated['name'])} "
        f"{ROLE_NAMES_KK.get(eliminated['role'], ROLE_NAMES[eliminated['role']])} болды"
    )

    if exploded_victim:
        text += (
            f"\n\n💣 {eliminated['name']} был(а) Камикадзе "
            f"и подорвал(а) с собой {exploded_victim['name']}!\n"
            f"🎭 РОЛЬ: {ROLE_NAMES[exploded_victim['role']]}"
        )

    await bot.send_message(chat_id, text)

    if eliminated["role"] == ROLE_SUICIDE:

        await asyncio.sleep(1)

        await game_over(
            chat_id,
            "🥀 САМОУБИЙЦА ПОБЕДИЛ!",
            f"{eliminated['name']} добился(ась) своей цели — "
            "быть исключённым(ой) голосованием.",
            winner_side="suicide"
        )

        return

    await asyncio.sleep(3)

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
        return False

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

    if mafia_count > 0 and mafia_count >= non_mafia_count:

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
        return role not in (ROLE_DON, ROLE_MAFIA, ROLE_MANIAC, ROLE_SUICIDE)

    if winner_side == "mafia":
        return is_mafia_role(role)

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

    game["phase"] = "finished"

    text = f"{title}\n\n{description}\n\n🎭 ФИНАЛЬНЫЕ РОЛИ:\n\n"

    for player_id, player in game["players"].items():

        status = "❤️ Жив" if player["alive"] else "💀 Мёртв"

        text += f"{status} — {player['name']}\n   {ROLE_NAMES[player['role']]}\n\n"

        profile = get_user(player_id, player["name"])

        if winner_side and is_winning_role(player["role"], winner_side):
            profile["money"] += 50
        else:
            profile["money"] += 10

    await save_users()

    await bot.send_message(chat_id, text)

    del games[chat_id]


# =========================================================
# COMMAND TO SHOW STATUS
# =========================================================

@dp.message(Command("status"))
async def status_command(message: Message):

    chat_id = message.chat.id

    if chat_id not in games:
        await message.answer("❌ Сейчас нет активной игры.")
        return

    game = games[chat_id]

    if not game["started"]:
        await message.answer(lobby_text(game), parse_mode="HTML")
        return

    text = (
        "🎭 СТАТУС ИГРЫ\n\n"
        f"📍 Фаза: {game['phase']}\n"
        f"🌙 День: {game['day']}\n\n"
        "👥 Живые игроки:\n"
    )

    for player in alive_players(game):
        text += f"• {player['name']}\n"

    await message.answer(text)



@dp.message(Command("game"))
async def game_alias(message: Message):
    await create_game(message)


@dp.message(Command("stop", "cancel"))
async def cancel_alias(message: Message):
    if message.chat.type not in ["group", "supergroup"]:
        await message.answer("❌ Команда доступна только в группе.")
        return
    game = games.get(message.chat.id)
    if not game:
        await message.answer("❌ Активной игры нет.")
        return
    if message.from_user.id != game["creator_id"]:
        await message.answer("❌ Только создатель игры может её отменить.")
        return
    await cancel_timer(game)
    del games[message.chat.id]
    await message.answer("❌ Игра отменена.")


@dp.message(Command("help"))
async def help_group(message: Message):
    await message.answer(
        "🎭 Команды игры доступны через кнопку «/» Telegram.\n"
        "Основные: /game — создать игру, /start — начать, "
        "/status — статус, /stop — отменить."
    )


# =========================================================
# MAIN / LOCAL POLLING + RENDER WEBHOOK
# =========================================================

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
        BotCommand(command="shop", description="Магазин"),
        BotCommand(command="status", description="Статус игры"),
        BotCommand(command="issue", description="Обращение разработчику"),
    ]
    group_commands = [
        BotCommand(command="game", description="запустить новую игру (регистрация)"),
        BotCommand(command="extend", description="продлить регистрацию"),
        BotCommand(command="start", description="завершить регистрацию и начать игру"),
        BotCommand(command="stop", description="отменить регистрацию"),
        BotCommand(command="next", description="сообщить о следующей игре"),
        BotCommand(command="top", description="рейтинг"),
        BotCommand(command="settings", description="настройки игры"),
        BotCommand(command="balance", description="баланс"),
        BotCommand(command="prolong", description="продлить аренду"),
        BotCommand(command="give", description="передать алмазы в чат"),
        BotCommand(command="cancel", description="отменить игру"),
        BotCommand(command="share", description="пригласить друзей"),
        BotCommand(command="help", description="помощь"),
        BotCommand(command="mafia", description="создать игру"),
        BotCommand(command="status", description="статус игры"),
    ]
    await bot.set_my_commands(private_commands, scope=BotCommandScopeDefault())
    await bot.set_my_commands(group_commands, scope=BotCommandScopeAllGroupChats())


async def initialize_bot():
    """Initialize PostgreSQL and common bot state."""
    global BOT_USERNAME

    await init_db()
    await create_tables()
    await load_users_from_db()

    bot_info = await bot.get_me()
    BOT_USERNAME = bot_info.username
    await register_bot_commands()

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
        f"Discussion: {DISCUSSION_TIME}s | "
        f"Voting: {VOTING_TIME}s"
    )


async def close_resources():
    """Safely close PostgreSQL and Telegram HTTP session."""
    try:
        await close_db()
    finally:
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
    return web.json_response({"status": "ok", "bot": BOT_USERNAME})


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
