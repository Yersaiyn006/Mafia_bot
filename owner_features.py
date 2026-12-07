"""Persistent group rental and per-user request serialization."""
import asyncio
from functools import wraps
from aiogram import BaseMiddleware
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, PreCheckoutQuery
from database import get_pool

RENT_COST = 12
ECONOMY_LOCK = asyncio.Lock()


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
          CREATE TABLE IF NOT EXISTS mafia_rentals (
            chat_id BIGINT PRIMARY KEY, expires_at TIMESTAMPTZ NOT NULL);
          CREATE TABLE IF NOT EXISTS mafia_rental_payments (
            chat_id BIGINT NOT NULL, request_id BIGINT NOT NULL,
            paid_by BIGINT NOT NULL, cost INTEGER NOT NULL,
            expires_at TIMESTAMPTZ NOT NULL, PRIMARY KEY(chat_id, request_id));
        ''')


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
        self.user_locks = {}

    async def __call__(self, handler, event, data):
        user = getattr(event, 'from_user', None)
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

    @app.dp.message(Command('prolong'))
    async def prolong(message):
        if message.chat.type not in ('group', 'supergroup'):
            await reply(message, 'Используй /prolong в группе: 30 дней за 12 💎 из баланса чата.')
            return
        if not await app.is_group_admin(message.chat.id, message.from_user.id):
            await reply(message, '❌ Продлить аренду может администратор группы.')
            return
        await app.admin_ui.rental_card(app, message.chat.id)
