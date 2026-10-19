"""Validated, idempotent wallet operations. All SQL is parameterized."""
import copy
import asyncio
from database import get_pool
import owner_features as owner

async def ensure_tables():
    pool=await get_pool()
    async with pool.acquire() as c:
        await c.execute('''CREATE TABLE IF NOT EXISTS mafia_shop_purchases(
          user_id BIGINT NOT NULL,request_key TEXT NOT NULL,item TEXT NOT NULL,
          PRIMARY KEY(user_id,request_key));
          CREATE TABLE IF NOT EXISTS mafia_start_spends(
          game_id TEXT NOT NULL,user_id BIGINT NOT NULL,refunded BOOLEAN NOT NULL DEFAULT FALSE,
          PRIMARY KEY(game_id,user_id));
          CREATE TABLE IF NOT EXISTS mafia_admin_grants(
          request_key TEXT PRIMARY KEY,user_id BIGINT NOT NULL,amount BIGINT NOT NULL,
          created_at TIMESTAMPTZ NOT NULL DEFAULT NOW());
          CREATE TABLE IF NOT EXISTS mafia_game_awards(
          game_id TEXT NOT NULL,user_id BIGINT NOT NULL,reward INTEGER NOT NULL,
          PRIMARY KEY(game_id,user_id));''')


def validate_payment(app,payload,uid,currency,total):
    try:
        kind,raw_amount,raw_uid=payload.split(':')
        amount=int(raw_amount);target=int(raw_uid)
        packages=dict(app.DIAMOND_PACKAGES if kind=='diamond' else app.MONEY_PACKAGES if kind=='money' else [])
        return (kind,amount) if target==uid and amount in packages and currency=='KZT' and total==packages[amount]*100 else None
    except (ValueError,TypeError,AttributeError):return None

async def adjust_locked(app,uid,**changes):
    p=app.get_user(uid);before=copy.deepcopy(p)
    try:
        for field,delta in changes.items():
            value=int(p.get(field,0))+delta
            if value<0 or value>2147483647:raise ValueError('Недостаточный баланс или превышен предел.')
            p[field]=value
        await app.save_user.__wrapped__(uid)
    except BaseException:
        p.clear();p.update(before);raise

async def adjust(app,uid,**changes):
    async with owner.ECONOMY_LOCK:await adjust_locked(app,uid,**changes)

async def try_consume(app,uid,field):
    async with owner.ECONOMY_LOCK:
        profile=app.get_user(uid)
        if profile.get(field,0)<=0:return False
        await adjust_locked(app,uid,**{field:-1})
        return True

async def grant(app,uid,amount,key):
    async with owner.ECONOMY_LOCK:
        profile=app.get_user(uid)
        await app.save_user.__wrapped__(uid)
        pool=await get_pool()
        async with pool.acquire() as c:
            async with c.transaction():
                await c.fetchval('SELECT diamonds FROM users WHERE telegram_id=$1 FOR UPDATE',uid)
                previous=await c.fetchrow('SELECT user_id,amount FROM mafia_admin_grants WHERE request_key=$1',key)
                if previous:
                    if previous['user_id']!=uid or previous['amount']!=amount:raise ValueError('Несовпадение повторной команды.')
                    return profile['diamonds']
                balance=await c.fetchval('UPDATE users SET diamonds=diamonds+$2,updated_at=NOW() WHERE telegram_id=$1 AND diamonds <= 2147483647-$2 RETURNING diamonds',uid,amount)
                if balance is None:raise ValueError('Превышен предел баланса пользователя.')
                await c.execute('INSERT INTO mafia_admin_grants(request_key,user_id,amount) VALUES($1,$2,$3)',key,uid,amount)
        profile['diamonds']=balance
        app._saved_users[uid]=copy.deepcopy(profile)
        return balance

async def credit_payment(app,uid,name,payment):
    checked=validate_payment(app,payment.invoice_payload,uid,payment.currency,payment.total_amount)
    if not checked:raise ValueError('Некорректные параметры платежа.')
    kind,amount=checked
    charge=payment.telegram_payment_charge_id
    if not charge:raise ValueError('Отсутствует идентификатор платежа.')
    async with owner.ECONOMY_LOCK:
        profile=app.get_user(uid,name)
        await app.save_user.__wrapped__(uid)
        pool=await get_pool()
        async with pool.acquire() as c:
            async with c.transaction():
                receipt=await c.fetchrow('''INSERT INTO mafia_payment_receipts(charge_id,user_id,kind,amount)
                  VALUES($1,$2,$3,$4) ON CONFLICT DO NOTHING RETURNING charge_id''',charge,uid,kind,amount)
                if not receipt:
                    old=await c.fetchrow('SELECT user_id,kind,amount FROM mafia_payment_receipts WHERE charge_id=$1',charge)
                    if old['user_id']!=uid or old['kind']!=kind or old['amount']!=amount:raise ValueError('Несовпадение чека.')
                    return False
                field='diamonds' if kind=='diamond' else 'money'
                balance=await c.fetchval(f'UPDATE users SET {field}={field}+$2,updated_at=NOW() WHERE telegram_id=$1 AND {field} <= 2147483647-$2 RETURNING {field}',uid,amount)
                if balance is None:raise ValueError('Превышен предел баланса.')
        profile[field]=balance;app._saved_users[uid]=copy.deepcopy(profile)
        return True

async def finish_awards(app,chat_id,game,winner_side):
    async with owner.ECONOMY_LOCK:
        # Persist other changed fields first; rewards themselves use a unique receipt.
        await app.save_users.__wrapped__()
        updates={};pool=await get_pool()
        async with pool.acquire() as c:
            async with c.transaction():
                for uid,p in game['players'].items():
                    role=p.get('role')
                    if not role:continue
                    won=bool((winner_side and app.is_winning_role(role,winner_side)) or uid in game.get('personal_winners',set()))
                    reward=50 if won else 10
                    row=await c.fetchrow('''INSERT INTO mafia_game_awards(game_id,user_id,reward) VALUES($1,$2,$3)
                      ON CONFLICT DO NOTHING RETURNING reward''',game['game_id'],uid,reward)
                    if not row:continue
                    balance=await c.fetchval('UPDATE users SET money=money+$2,updated_at=NOW() WHERE telegram_id=$1 AND money <= 2147483647-$2 RETURNING money',uid,reward)
                    if balance is None:raise ValueError('Не удалось начислить награду.')
                    updates[uid]=balance
                    await c.execute('INSERT INTO mafia_game_results(chat_id,user_id,player_name,won) VALUES($1,$2,$3,$4)',chat_id,uid,p.get('name') or str(uid),won)
                if app.runtime.enabled:
                    import json
                    payload=app.reliable_runtime.clean_payload(game)
                    payload['result_committed']=True
                    payload['winner_side']=winner_side
                    await c.execute("UPDATE mafia_runtime_games SET payload=$2::JSONB,updated_at=NOW() WHERE chat_id=$1",chat_id,json.dumps(payload,ensure_ascii=False))
        game['result_committed']=True;game['winner_side']=winner_side
        for uid,balance in updates.items():
            app.users[uid]['money']=balance;app._saved_users[uid]=copy.deepcopy(app.users[uid])

async def consume_start(app,game):
    """Caller holds ECONOMY_LOCK; spend receipts make start refunds crash-safe."""
    await app.save_users.__wrapped__()
    spent=game.get('start_inventory_spent',{})
    if not spent:return
    pool=await get_pool();updates={}
    async with pool.acquire() as c:
        async with c.transaction():
            for uid in spent:
                row=await c.fetchrow('''INSERT INTO mafia_start_spends(game_id,user_id) VALUES($1,$2)
                    ON CONFLICT DO NOTHING RETURNING user_id''',game['game_id'],uid)
                if not row:continue
                value=await c.fetchval("UPDATE users SET active_role=((active_role::BIGINT)-1)::TEXT,updated_at=NOW() WHERE telegram_id=$1 AND active_role::BIGINT>0 RETURNING active_role",uid)
                if value is None:raise ValueError('Активная роль уже израсходована.')
                updates[uid]=int(value)
            if app.runtime.enabled:
                import json
                await c.execute('''UPDATE mafia_runtime_games SET payload=$2::JSONB,updated_at=NOW() WHERE chat_id=$1''',game['chat_id'],json.dumps(app.reliable_runtime.clean_payload(game),ensure_ascii=False))
    for uid,value in updates.items():
        app.users[uid]['active_role']=value;app._saved_users[uid]=copy.deepcopy(app.users[uid])

async def refund_start(app,game):
    if game.get('play_started') or not game.get('game_id'):return
    async with owner.ECONOMY_LOCK:
        pool=await get_pool();updates={}
        async with pool.acquire() as c:
            async with c.transaction():
                rows=await c.fetch('''UPDATE mafia_start_spends SET refunded=TRUE WHERE game_id=$1 AND refunded=FALSE RETURNING user_id''',game['game_id'])
                for row in rows:
                    uid=row['user_id']
                    value=await c.fetchval("UPDATE users SET active_role=((active_role::BIGINT)+1)::TEXT,updated_at=NOW() WHERE telegram_id=$1 RETURNING active_role",uid)
                    updates[uid]=int(value)
        for uid,value in updates.items():
            if uid in app.users:
                app.users[uid]['active_role']=value;app._saved_users[uid]=copy.deepcopy(app.users[uid])


async def purchase_shop(app,uid,item_key,key):
    item=app.SHOP_ITEMS[item_key];currency=item['currency'];stat=item['stat'];cost=item['cost']
    if currency not in ('money','diamonds') or stat not in ('protection','documents','active_role'):raise ValueError('Invalid item')
    async with owner.ECONOMY_LOCK:
        profile=app.get_user(uid)
        await app.save_user.__wrapped__(uid)
        pool=await get_pool()
        async with pool.acquire() as c:
            async with c.transaction():
                await c.fetchval('SELECT diamonds FROM users WHERE telegram_id=$1 FOR UPDATE',uid)
                old=await c.fetchval('SELECT item FROM mafia_shop_purchases WHERE user_id=$1 AND request_key=$2',uid,key)
                if old:
                    if old!=item_key:raise ValueError('Purchase mismatch')
                    return False
                stat_expr=f"((COALESCE(NULLIF(active_role,''),'0')::BIGINT)+1)::TEXT" if stat=='active_role' else f'{stat}+1'
                stat_check="COALESCE(NULLIF(active_role,''),'0')::BIGINT" if stat=='active_role' else stat
                row=await c.fetchrow(f"UPDATE users SET {currency}={currency}-$2,{stat}={stat_expr},updated_at=NOW() WHERE telegram_id=$1 AND {currency}>=$2 AND {stat_check}<2147483647 RETURNING {currency},{stat}",uid,cost)
                if not row:raise ValueError('Недостаточно средств или превышен предел инвентаря.')
                await c.execute('INSERT INTO mafia_shop_purchases(user_id,request_key,item) VALUES($1,$2,$3)',uid,key,item_key)
        profile[currency]=int(row[currency]);profile[stat]=int(row[stat]);app._saved_users[uid]=copy.deepcopy(profile)
        return True
