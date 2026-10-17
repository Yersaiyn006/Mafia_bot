"""Private owner-only role snapshot bridge for VIP Mafia.

This module is intentionally passive: it never modifies game logic.
It queues reports for armed and authorized users who participate in the game
or created the game, and writes non-secret bridge health diagnostics.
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


def report_candidates(game):
    """Authorized players and the game creator may watch their own game.

    Permission is checked separately in PostgreSQL. This function does not
    grant access merely because someone created a game.
    """
    ids = set()
    for uid in game.get("players", {}):
        try:
            ids.add(int(uid))
        except (TypeError, ValueError):
            continue
    creator = game.get("creator_id")
    try:
        if creator is not None:
            ids.add(int(creator))
    except (TypeError, ValueError):
        pass
    return ids


async def update_bridge_health(conn, event, chat_id, recipients):
    await conn.execute("""
        INSERT INTO mafia_admin_bridge_health
            (id, updated_at, last_event, last_chat_id, last_recipients)
        VALUES (1, NOW(), $1, $2, $3)
        ON CONFLICT (id) DO UPDATE SET
            updated_at=NOW(), last_event=EXCLUDED.last_event,
            last_chat_id=EXCLUDED.last_chat_id,
            last_recipients=EXCLUDED.last_recipients
    """, event, int(chat_id), int(recipients))


async def ensure_admin_bridge_tables():
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS mafia_admin_bridge_health (
                id SMALLINT PRIMARY KEY,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                last_event TEXT NOT NULL,
                last_chat_id BIGINT NOT NULL DEFAULT 0,
                last_recipients INTEGER NOT NULL DEFAULT 0
            )
        """)
        await update_bridge_health(conn, "startup", 0, 0)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS mafia_admin_access (
                user_id BIGINT PRIMARY KEY,
                approved_by BIGINT NOT NULL,
                approved_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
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
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS mafia_admin_night_events (
                id BIGSERIAL PRIMARY KEY,
                admin_id BIGINT NOT NULL,
                chat_id BIGINT NOT NULL,
                game_started_at BIGINT NOT NULL,
                round_id BIGINT NOT NULL,
                actor_id BIGINT NOT NULL,
                event_key TEXT NOT NULL,
                payload JSONB NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                attempts INT NOT NULL DEFAULT 0,
                UNIQUE (admin_id, chat_id, game_started_at, round_id, actor_id, event_key)
            )
        """)
        await conn.execute("""
            CREATE INDEX IF NOT EXISTS mafia_admin_night_events_pending
            ON mafia_admin_night_events (next_attempt_at, id)
        """)
        await conn.execute("""
            ALTER TABLE mafia_admin_night_events
            ADD COLUMN IF NOT EXISTS delivered_at TIMESTAMPTZ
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
    """Queue for authorized armed participants and game creator."""
    participants = report_candidates(game)
    if not participants:
        return 0
    payload = make_snapshot(game, chat_id, group_title, vip_bot_username, role_labels)
    started_at = int(game["started_at"] * 1000)
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT w.admin_id FROM mafia_admin_watchers w
            WHERE w.armed = TRUE AND w.admin_id = ANY($1::BIGINT[])
              AND (w.admin_id = ANY($2::BIGINT[])
                   OR EXISTS (SELECT 1 FROM mafia_admin_access a WHERE a.user_id=w.admin_id))
        """, list(participants), list(configured_admin_ids()))
        for row in rows:
            await conn.execute("""
                INSERT INTO mafia_admin_snapshots
                (admin_id, chat_id, game_started_at, payload)
                VALUES ($1, $2, $3, $4::JSONB)
                ON CONFLICT (admin_id, chat_id, game_started_at) DO NOTHING
            """, int(row["admin_id"]), int(chat_id), started_at, json.dumps(payload, ensure_ascii=False))
        await update_bridge_health(conn, "role_snapshot", chat_id, len(rows))
    print(f"[ADMIN BRIDGE] role_snapshot chat={chat_id} eligible={len(participants)} recipients={len(rows)}", flush=True)
    return len(rows)


def _event_player(game, player_id):
    if player_id is None:
        return None
    player = game.get("players", {}).get(player_id)
    if not player:
        return None
    return {
        "id": int(player_id),
        "name": str(player.get("name") or "Игрок"),
        "username": str(player.get("username") or "").lstrip("@"),
        "role": str(player.get("role") or "unknown"),
    }


async def queue_night_event(game, chat_id, actor_id, action, targets=(), event_key="choice", mode=None):
    """Private event for authorized armed participants or game creator.

    This reports submitted choices, not necessarily effective actions.
    """
    participants = report_candidates(game)
    if not participants or not game.get("started_at"):
        return 0
    actor = _event_player(game, actor_id)
    if actor_id and not actor:
        return 0
    payload = {
        "group": str(game.get("admin_group_title") or chat_id),
        "round_id": int(game.get("round_id", 0)),
        "actor": actor,
        "action": str(action),
        "mode": mode,
        "event_key": str(event_key),
        "targets": [p for tid in targets if (p := _event_player(game, tid)) is not None],
    }
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT w.admin_id FROM mafia_admin_watchers w
            WHERE w.armed = TRUE AND w.admin_id = ANY($1::BIGINT[])
              AND (w.admin_id = ANY($2::BIGINT[])
                   OR EXISTS (SELECT 1 FROM mafia_admin_access a WHERE a.user_id=w.admin_id))
        """, list(participants), list(configured_admin_ids()))
        for row in rows:
            await conn.execute("""
                INSERT INTO mafia_admin_night_events
                    (admin_id, chat_id, game_started_at, round_id, actor_id, event_key, payload)
                VALUES ($1, $2, $3, $4, $5, $6, $7::JSONB)
                ON CONFLICT (admin_id, chat_id, game_started_at, round_id, actor_id, event_key)
                DO NOTHING
            """, int(row["admin_id"]), int(chat_id), int(game["started_at"] * 1000),
                 int(game.get("round_id", 0)), int(actor_id or 0), str(event_key),
                 json.dumps(payload, ensure_ascii=False))
        await update_bridge_health(conn, "night_event", chat_id, len(rows))
    print(f"[ADMIN BRIDGE] night_event chat={chat_id} eligible={len(participants)} recipients={len(rows)}", flush=True)
    if rows:
        print(f"[ADMIN NIGHT QUEUED] chat={chat_id} round={game.get('round_id')} "
              f"actor={actor_id} action={action} admins={len(rows)}", flush=True)
    return len(rows)
