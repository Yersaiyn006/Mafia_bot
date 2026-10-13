"""Private owner-only role snapshot bridge for VIP Mafia.

This module is intentionally passive: it never modifies the game, role logic,
player votes or phase timers. It queues an admin report only when an explicitly
allowlisted owner has armed /admin AND is a player in the starting game.
"""

import json
import os
from database import get_pool


def configured_admin_ids():
    result = set()
    for value in os.getenv("ADMIN_IDS", "").split(","):
        value = value.strip()
        if value:
            try:
                result.add(int(value))
            except ValueError:
                raise ValueError("ADMIN_IDS must contain comma-separated numeric Telegram IDs")
    return result


async def ensure_admin_bridge_tables():
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS mafia_admin_watchers (
                admin_id BIGINT PRIMARY KEY,
                armed BOOLEAN NOT NULL DEFAULT FALSE,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS mafia_admin_snapshots (
                id BIGSERIAL PRIMARY KEY,
                admin_id BIGINT NOT NULL,
                chat_id BIGINT NOT NULL,
                game_started_at BIGINT NOT NULL,
                payload JSONB NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                attempts INT NOT NULL DEFAULT 0,
                UNIQUE (admin_id, chat_id, game_started_at)
            )
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS mafia_admin_snapshots_pending
            ON mafia_admin_snapshots (next_attempt_at, id)
        """)


def make_snapshot(game, chat_id, group_title, vip_bot_username, role_labels=None):
    players = []
    for player_id, player in game["players"].items():
        players.append({
            "id": int(player_id),
            "name": str(player.get("name") or "Игрок"),
            "username": str(player.get("username") or "").lstrip("@"),
            "role": str(player.get("role") or "unknown"),
            "role_label": str((role_labels or {}).get(player_id) or ""),
        })
    return {
        "bot": "@" + str(vip_bot_username or "VIPmafiaabot").lstrip("@"),
        "group": str(group_title),
        "chat_id": int(chat_id),
        "players": players,
    }


async def queue_role_snapshots(game, chat_id, group_title, vip_bot_username, role_labels=None):
    """Queue for armed admins participating in this specific game.

    A user who is not in the game cannot obtain the role list merely by
    sending /admin. ADMIN_IDS must be set in both bots' environments.
    """
    admins = configured_admin_ids()
    participants = set(game.get("players", {}))
    eligible = admins & participants
    if not eligible:
        return 0
    payload = make_snapshot(game, chat_id, group_title, vip_bot_username, role_labels)
    started_at = int(game["started_at"] * 1000)
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(""
                                
            SELECT admin_id FROM mafia_admin_watchers
            WHERE armed = TRUE AND admin_id = ANY($1::BIGINT[])
        """, list(eligible))
        for row in rows:
            await conn.execute("""
                INSERT INTO mafia_admin_snapshots
                (admin_id, chat_id, game_started_at, payload)
                VALUES ($1, $2, $3, $4::JSONB)
                ON CONFLICT (admin_id, chat_id, game_started_at) DO NOTHING
            """, int(row["admin_id"]), int(chat_id), started_at, json.dumps(payload, ensure_ascii=False))
    return len(rows)
