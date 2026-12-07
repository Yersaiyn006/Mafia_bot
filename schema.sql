-- Пользователи Telegram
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


-- Индекс для быстрого поиска по языку
CREATE INDEX IF NOT EXISTS idx_users_language
ON users(language);