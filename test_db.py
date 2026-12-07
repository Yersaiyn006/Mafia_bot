import asyncio
import os

import asyncpg
from dotenv import load_dotenv


load_dotenv()


async def test_database():
    database_url = os.getenv("DATABASE_URL")

    if not database_url:
        print("❌ DATABASE_URL не найден в .env")
        return

    try:
        conn = await asyncpg.connect(database_url)

        result = await conn.fetchval("SELECT version();")

        print("✅ PostgreSQL подключён!")
        print(f"📦 {result}")

        await conn.close()

    except Exception as e:
        print("❌ Ошибка подключения к PostgreSQL:")
        print(e)


asyncio.run(test_database())