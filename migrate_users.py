import asyncio
import json

from database import init_db, close_db, get_pool


JSON_FILE = "users_data.json"


async def migrate_users():
    # Проверяем JSON
    try:
        with open(JSON_FILE, "r", encoding="utf-8") as f:
            users = json.load(f)
    except FileNotFoundError:
        print(f"❌ Файл {JSON_FILE} не найден")
        return
    except json.JSONDecodeError as e:
        print(f"❌ Ошибка JSON: {e}")
        return

    if not isinstance(users, dict):
        print("❌ Ожидался JSON-объект с пользователями")
        return

    await init_db()

    try:
        pool = await get_pool()

        async with pool.acquire() as conn:
            migrated = 0

            for telegram_id, data in users.items():
                try:
                    telegram_id = int(telegram_id)

                    if not isinstance(data, dict):
                        print(f"⚠️ Пропуск {telegram_id}: данные не являются объектом")
                        continue

                    await conn.execute(
                        """
                        INSERT INTO users (
                            telegram_id,
                            name,
                            money,
                            diamonds,
                            protection,
                            documents,
                            active_role,
                            language
                        )
                        VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                        ON CONFLICT (telegram_id)
                        DO UPDATE SET
                            name = EXCLUDED.name,
                            money = EXCLUDED.money,
                            diamonds = EXCLUDED.diamonds,
                            protection = EXCLUDED.protection,
                            documents = EXCLUDED.documents,
                            active_role = EXCLUDED.active_role,
                            language = EXCLUDED.language,
                            updated_at = NOW()
                        """,
                        telegram_id,
                        str(data.get("name", "")),
                        int(data.get("money", 0)),
                        int(data.get("diamonds", 0)),
                        int(data.get("protection", 0)),
                        int(data.get("documents", 0)),
                        str(data.get("active_role", "")),
                        str(data.get("language", "ru"))
                    )

                    migrated += 1

                except Exception as e:
                    print(f"❌ Ошибка пользователя {telegram_id}: {e}")

        print(f"✅ Миграция завершена. Перенесено пользователей: {migrated}")

    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(migrate_users())