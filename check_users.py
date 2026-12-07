import asyncio

from database import init_db, close_db, get_pool


async def check_users():
    await init_db()

    try:
        pool = await get_pool()

        async with pool.acquire() as conn:
            users = await conn.fetch("""
                SELECT
                    telegram_id,
                    name,
                    money,
                    diamonds,
                    protection,
                    documents,
                    active_role,
                    language,
                    created_at,
                    updated_at
                FROM users
                ORDER BY telegram_id
            """)

            print(f"\n👥 Пользователей в PostgreSQL: {len(users)}\n")

            for user in users:
                print("━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
                print(f"Telegram ID : {user['telegram_id']}")
                print(f"Имя         : {user['name']}")
                print(f"Деньги      : {user['money']}")
                print(f"Алмазы      : {user['diamonds']}")
                print(f"Защита      : {user['protection']}")
                print(f"Документы   : {user['documents']}")
                print(f"Роль        : {user['active_role']}")
                print(f"Язык        : {user['language']}")
                print(f"Создан      : {user['created_at']}")
                print(f"Обновлён    : {user['updated_at']}")
                print("━━━━━━━━━━━━━━━━━━━━━━━━━━━━")

    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(check_users())