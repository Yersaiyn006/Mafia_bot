"""Owner security and persistent group rental; no game outcome changes."""
import asyncio
import html
import time
from functools import wraps
from aiogram import BaseMiddleware
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, BotCommand, BotCommandScopeChat, PreCheckoutQuery
from database import get_pool

OWNER_ID = 7632721733
RENT_COST = 12
ECONOMY_LOCK = asyncio.Lock()


def owner_only_id(uid):
    return uid == OWNER_ID


def telegram_id(raw):
    if not raw.isascii() or not raw.isdigit() or not 0 < int(raw) <= 9_223_372_036_854_775_807:
        raise ValueError("Некорректный Telegram ID.")
    return int(raw)


def positive_number(raw):
    if not raw.isascii() or not raw.isdigit() or not 0 < int(raw) <= 1_000_000_000:
        raise ValueError('Количество: от 1 до 1 000 000 000.')
    return int(raw)


def serialized(fn):
    @wraps(fn)
    async def wrapped(*args, **kwargs):
        async with ECONOMY_LOCK:
            return await fn(*args, **kwargs)
    return wrapped


async def ensure_tables():
    pool = await get_pool()
    async with pool.acquire() as c:
        await c.execute('''
          CREATE TABLE IF NOT EXISTS mafia_chat_transfers (
            user_id BIGINT NOT NULL, request_key TEXT NOT NULL,
            chat_id BIGINT NOT NULL, amount BIGINT NOT NULL CHECK(amount > 0),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY(user_id, request_key));
          CREATE TABLE IF NOT EXISTS mafia_bans (
            user_id BIGINT PRIMARY KEY, banned_by BIGINT NOT NULL,
            banned_at TIMESTAMPTZ NOT NULL DEFAULT NOW());
          CREATE TABLE IF NOT EXISTS mafia_rentals (
            chat_id BIGINT PRIMARY KEY, expires_at TIMESTAMPTZ NOT NULL);
          CREATE TABLE IF NOT EXISTS mafia_rental_payments (
            chat_id BIGINT NOT NULL, request_id BIGINT NOT NULL,
            paid_by BIGINT NOT NULL, cost INTEGER NOT NULL,
            expires_at TIMESTAMPTZ NOT NULL, PRIMARY KEY(chat_id, request_id));
        ''')


async def is_banned(uid):
    if owner_only_id(uid):
        return False
    pool = await get_pool()
    async with pool.acquire() as c:
        return bool(await c.fetchval('SELECT EXISTS(SELECT 1 FROM mafia_bans WHERE user_id=$1)', uid))


async def set_ban(uid, banned):
    if owner_only_id(uid):
        raise ValueError('Владельца заблокировать нельзя.')
    pool = await get_pool()
    async with pool.acquire() as c:
        if banned:
            await c.execute('INSERT INTO mafia_bans(user_id,banned_by) VALUES($1,$2) ON CONFLICT DO NOTHING', uid, OWNER_ID)
        else:
            await c.execute('DELETE FROM mafia_bans WHERE user_id=$1', uid)


async def rental_active(chat_id):
    pool = await get_pool()
    async with pool.acquire() as c:
        return bool(await c.fetchval('SELECT EXISTS(SELECT 1 FROM mafia_rentals WHERE chat_id=$1 AND expires_at > NOW())', chat_id))


async def purchase_rental(chat_id, uid, request_id):
    """Debit group treasury and extend once per Telegram message, atomically."""
    pool = await get_pool()
    async with pool.acquire() as c:
        async with c.transaction():
            await c.execute('INSERT INTO mafia_chat_economy(chat_id) VALUES($1) ON CONFLICT DO NOTHING', chat_id)
            await c.fetchval('SELECT diamonds FROM mafia_chat_economy WHERE chat_id=$1 FOR UPDATE', chat_id)
            existing = await c.fetchval('SELECT expires_at FROM mafia_rental_payments WHERE chat_id=$1 AND request_id=$2', chat_id, request_id)
            if existing:
                return existing
            balance = await c.fetchval('UPDATE mafia_chat_economy SET diamonds=diamonds-$2, updated_at=NOW() WHERE chat_id=$1 AND diamonds >= $2 RETURNING diamonds', chat_id, RENT_COST)
            if balance is None:
                raise ValueError('Недостаточно кристаллов в чате. Нужно 12. Пополнение: /give количество.')
            expiry = await c.fetchval('''INSERT INTO mafia_rentals(chat_id,expires_at)
              VALUES($1,NOW()+INTERVAL '30 days') ON CONFLICT(chat_id) DO UPDATE
              SET expires_at=GREATEST(mafia_rentals.expires_at,NOW())+INTERVAL '30 days' RETURNING expires_at''', chat_id)
            await c.execute('INSERT INTO mafia_rental_payments VALUES($1,$2,$3,$4,$5)', chat_id, request_id, uid, RENT_COST, expiry)
            return expiry


class AccessMiddleware(BaseMiddleware):
    def __init__(self, app):
        self.app = app
        self.issue_times = {}
        self.user_locks = {}

    async def __call__(self, handler, event, data):
        user = getattr(event, 'from_user', None)
        if user and await is_banned(user.id):
            if isinstance(event, CallbackQuery):
                await event.answer('🚫 Доступ к боту заблокирован.', show_alert=True)
            elif isinstance(event, PreCheckoutQuery):
                await event.answer(ok=False, error_message='Доступ к боту заблокирован.')
            elif isinstance(event, Message) and event.chat.type == 'private':
                await event.answer('🚫 Доступ к боту заблокирован.')
            return
        if user:
            lock = self.user_locks.setdefault(user.id, asyncio.Lock())
            async with lock:
                return await handler(event, data)
        return await handler(event, data)


def install(app):
    # Registered before ordinary handlers and night-silence middleware.
    middleware = AccessMiddleware(app)
    for observer in (app.dp.message, app.dp.callback_query, app.dp.pre_checkout_query):
        observer.outer_middleware(middleware)

    async def reply(message, text):
        lang = app.get_lang(message.from_user.id) if message.chat.type == 'private' else app.get_chat_settings(message.chat.id)['language']
        await message.answer(await app.auto_translate(text, lang))

    def owner_handler(fn):
        @wraps(fn)
        async def guard(message):
            if not message.from_user or not owner_only_id(message.from_user.id):
                await reply(message, '❌ Команда доступна только владельцу бота.')
                return
            try:
                await fn(message)
            except ValueError as exc:
                await reply(message, str(exc))
        return guard

    @app.dp.message(Command('givepf', 'giveme'))
    @owner_handler
    async def grant(message):
        parts = message.text.split()
        command = parts[0].split('@')[0]
        if len(parts) != (2 if command == '/giveme' else 3):
            raise ValueError('Формат: /givepf количество ID или /giveme количество')
        amount = positive_number(parts[1])
        uid = OWNER_ID if command == '/giveme' else telegram_id(parts[2])
        async with ECONOMY_LOCK:
            profile = app.get_user(uid)
            previous = profile['diamonds']
            if previous + amount > 2_147_483_647:
                raise ValueError('Превышен предел баланса пользователя.')
            profile['diamonds'] += amount
            try:
                await app.save_user.__wrapped__(uid)
            except Exception:
                profile['diamonds'] = previous
                raise
        await reply(message, f'✅ Начислено {amount} 💎 пользователю {uid}. Баланс: {profile["diamonds"]}.')

    @app.dp.message(Command('ban', 'rban'))
    @owner_handler
    async def ban(message):
        parts = message.text.split()
        if len(parts) != 2:
            raise ValueError('Формат: /ban ID или /rban ID')
        uid = telegram_id(parts[1])
        banned = parts[0].split('@')[0] == '/ban'
        await set_ban(uid, banned)
        await reply(message, f'✅ {uid}: ' + ('заблокирован.' if banned else 'разблокирован.'))

    @app.dp.message(Command('issue'))
    async def issue(message):
        parts = message.text.split(maxsplit=1)
        if len(parts) != 2 or not parts[1].strip():
            await reply(message, 'Формат: /issue текст обращения')
            return
        uid = message.from_user.id
        if time.monotonic() - middleware.issue_times.get(uid, -60) < 60:
            await reply(message, 'Подожди минуту перед следующим обращением.')
            return
        middleware.issue_times[uid] = time.monotonic()
        user = message.from_user
        text = f'📩 Обращение от <a href="tg://user?id={uid}">{html.escape(user.full_name)}</a> (ID {uid})\n\n{html.escape(parts[1][:2500])}'
        try:
            await app.bot.send_message(OWNER_ID, text, parse_mode='HTML')
        except Exception:
            middleware.issue_times.pop(uid, None)
            await reply(message, '❌ Обращение не отправлено. Повтори позже.')
            return
        await reply(message, '✅ Обращение отправлено владельцу.')

    @app.dp.message(Command('prolong'))
    async def prolong(message):
        if message.chat.type not in ('group', 'supergroup'):
            await reply(message, 'Используй /prolong в группе: 30 дней за 12 💎 из баланса чата.')
            return
        if not owner_only_id(message.from_user.id) and not await app.is_group_admin(message.chat.id, message.from_user.id):
            await reply(message, '❌ Продлить аренду может администратор группы.')
            return
        await app.admin_ui.rental_card(app, message.chat.id)



async def publish_owner_menu(bot, commands):
    private = list(commands) + [BotCommand(command=k, description=v) for k,v in (
        ('givepf','Выдать кристаллы: количество ID'), ('giveme','Выдать кристаллы себе'),
        ('ban','Заблокировать ID'), ('rban','Разблокировать ID'))]
    await bot.set_my_commands(private, scope=BotCommandScopeChat(chat_id=OWNER_ID))
