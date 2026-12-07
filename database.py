import os

import asyncpg
from dotenv import load_dotenv


load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

_pool = None


async def init_db():
    global _pool

    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL не найден")

    # Облачные Postgres (Render, Neon, Railway и т.п.) требуют SSL.
    use_ssl = "require" if ("localhost" not in DATABASE_URL and "127.0.0.1" not in DATABASE_URL) else None

    _pool = await asyncpg.create_pool(
        DATABASE_URL,
        min_size=1,
        max_size=10,
        ssl=use_ssl,
        timeout=15,
        command_timeout=15
    )

    print("✅ PostgreSQL pool создан")


async def close_db():
    global _pool

    if _pool:
        await _pool.close()
        _pool = None

    print("🔴 PostgreSQL pool закрыт")


async def get_pool():
    if _pool is None:
        raise RuntimeError("База данных ещё не инициализирована")

    return _pool


async def create_tables():
    pool = await get_pool()

    async with pool.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                telegram_id BIGINT PRIMARY KEY,

                name TEXT NOT NULL DEFAULT '',

                money INTEGER NOT NULL DEFAULT 0,
                diamonds INTEGER NOT NULL DEFAULT 0,

                protection INTEGER NOT NULL DEFAULT 0,
                documents INTEGER NOT NULL DEFAULT 0,

                active_role TEXT NOT NULL DEFAULT '',
                language TEXT NOT NULL DEFAULT 'ru',

                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );

            CREATE INDEX IF NOT EXISTS idx_users_language
            ON users(language);
        """)

    print("✅ Таблица users создана")


async def test_database():
    await init_db()

    try:
        await create_tables()
        
        pool = await get_pool()

        async with pool.acquire() as conn:
            result = await conn.fetchval(
                "SELECT COUNT(*) FROM users"
            )

        print(f"✅ База работает. Пользователей в БД: {result}")

    finally:
        await close_db()


if __name__ == "__main__":
    import asyncio

    asyncio.run(test_database())
