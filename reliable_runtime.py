"""Bounded Telegram delivery, per-game isolation and crash-safe cleanup journal."""
import asyncio
import copy
import functools
import json
import logging
import time
import uuid
import contextvars
from contextlib import asynccontextmanager
from aiogram import BaseMiddleware
from aiogram.exceptions import TelegramRetryAfter, TelegramNetworkError, TelegramServerError, TelegramForbiddenError, TelegramBadRequest
from database import get_pool

log = logging.getLogger('mafia.runtime')
DELIVERY_GUARD=contextvars.ContextVar('mafia_delivery_guard',default=None)

class StaleNotification(Exception):
    pass

class DeliveryUncertain(RuntimeError):
    """A non-idempotent request may have reached Telegram; do not duplicate it."""

class ReliableRequests:
    def __init__(self, global_interval=.045, group_interval=3.1, private_interval=1.05,
                 edit_interval=1.05, retries=4, clock=time.monotonic, sleep=asyncio.sleep):
        self.global_interval=global_interval; self.group_interval=group_interval
        self.private_interval=private_interval; self.edit_interval=edit_interval
        self.retries=retries; self.clock=clock; self.sleep=sleep
        self.global_lock=asyncio.Lock();self.chat_locks={};self.next_global=0.;self.next_chat={};self.next_send={};self.pause_until=0.
        self.slots=asyncio.Semaphore(256)
        self.metrics={'requests':0,'retry_after':0,'network_failures':0,'permanent_failures':0}
    async def reserve(self,method):
        name=method.__api_method__
        if name in ('answerCallbackQuery','answerPreCheckoutQuery'):
            return # Callback acknowledgements never queue behind broadcasts.
        cid=getattr(method,'chat_id',None)
        sending=name.startswith(('send','copy','forward'))
        editing=name.startswith('editMessage')
        key=cid if (sending or editing) else None
        interval=(self.group_interval if isinstance(cid,int) and cid<0 else self.private_interval) if sending else self.edit_interval
        lock=self.chat_locks.setdefault(key,asyncio.Lock()) if key is not None else asyncio.Lock()
        async with lock:
            if key is not None:
                await self.sleep(max(0,self.next_chat.get(key,0)-self.clock(),(self.next_send.get(key,0)-self.clock()) if sending else 0))
            async with self.global_lock:
                await self.sleep(max(0,self.next_global-self.clock(),self.pause_until-self.clock()))
                now=self.clock();self.next_global=now+self.global_interval
                if key is not None:
                    self.next_chat[key]=now+(self.group_interval if isinstance(cid,int) and cid<0 else self.edit_interval)
                    if sending:self.next_send[key]=now+interval
    async def __call__(self,make_request,bot,method):
        if method.__api_method__ in ('answerCallbackQuery','answerPreCheckoutQuery'):
            return await self.deliver(make_request,bot,method)
        async with self.slots:
            return await self.deliver(make_request,bot,method)
    async def deliver(self,make_request,bot,method):
        name=method.__api_method__
        for attempt in range(self.retries+1):
            await self.reserve(method)
            guard=DELIVERY_GUARD.get()
            if guard is not None and not guard():raise StaleNotification()
            try:
                self.metrics['requests']+=1
                return await make_request(bot,method)
            except TelegramRetryAfter as exc:
                self.metrics['retry_after']+=1
                self.pause_until=max(self.pause_until,self.clock()+float(exc.retry_after)+.1)
                if attempt==self.retries:raise
                log.warning('Telegram 429: method=%s wait=%s attempt=%s',name,exc.retry_after,attempt+1)
            except (TelegramNetworkError,TelegramServerError) as exc:
                self.metrics['network_failures']+=1
                if name.startswith(('send','copy','forward')):
                    raise DeliveryUncertain(f'Unconfirmed Telegram delivery: {name}') from exc
                if attempt==self.retries:raise
                await self.sleep(min(2**attempt,8))
            except TelegramBadRequest as exc:
                if name=='answerCallbackQuery' and any(part in str(exc).lower() for part in ('query is too old','query id is invalid','response timeout expired')):
                    return True
                self.metrics['permanent_failures']+=1
                raise
            except TelegramForbiddenError:
                self.metrics['permanent_failures']+=1
                raise

class ReentrantLock:
    def __init__(self):self.lock=asyncio.Lock();self.task=None;self.depth=0
    async def __aenter__(self):
        current=asyncio.current_task()
        if self.task is current:self.depth+=1;return self
        await self.lock.acquire();self.task=current;self.depth=1;return self
    async def __aexit__(self,*args):
        self.depth-=1
        if not self.depth:self.task=None;self.lock.release()


def clean_payload(value):
    if isinstance(value,dict):return {str(k):clean_payload(v) for k,v in value.items() if not isinstance(v,asyncio.Task)}
    if isinstance(value,(set,tuple,list)):return [clean_payload(v) for v in value]
    if value is None or isinstance(value,(str,int,float,bool)):return value
    return None

class Runtime:
    def __init__(self,app):
        self.app=app;self.enabled=False;self.locks={};self.tasks=set();self.transport=ReliableRequests()
        self.instance=uuid.uuid4().hex;self.vote_tasks={};self.admin_cache={};self.last_checkpoint={};self.phase_notifications={};self.confirmation_tasks={};self.mafia_tasks={};self.updates=set();self.draining=False
    def lock(self,cid):return self.locks.setdefault(cid,ReentrantLock())
    async def ensure_tables(self):
        pool=await get_pool()
        async with pool.acquire() as c:
            await c.execute('''CREATE TABLE IF NOT EXISTS mafia_runtime_games(
              chat_id BIGINT PRIMARY KEY, payload JSONB NOT NULL,
              status TEXT NOT NULL DEFAULT 'active', updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW());
              CREATE TABLE IF NOT EXISTS mafia_payment_receipts(
              charge_id TEXT PRIMARY KEY,user_id BIGINT NOT NULL,kind TEXT NOT NULL,
              amount BIGINT NOT NULL,created_at TIMESTAMPTZ NOT NULL DEFAULT NOW());''')
    async def checkpoint(self,cid,game=None,status='active'):
        if not self.enabled:return
        game=game or self.app.games.get(cid)
        if game is None:return
        if status=="active" and game.get("phase")=="aborted":status="aborting"
        payload=json.dumps(clean_payload(game),ensure_ascii=False)
        if self.last_checkpoint.get(cid)==(payload,status):return
        pool=await get_pool()
        async with pool.acquire() as c:
            await c.execute('''INSERT INTO mafia_runtime_games(chat_id,payload,status) VALUES($1,$2::jsonb,$3)
               ON CONFLICT(chat_id) DO UPDATE SET payload=EXCLUDED.payload,status=EXCLUDED.status,updated_at=NOW()''',cid,payload,status)
        self.last_checkpoint[cid]=(payload,status)
    async def abort(self,cid,reason='technical interruption',game=None):
        async with self.lock(cid):
            game=game or self.app.games.get(cid)
            if not game:return
            game['phase']='aborted'
            durable=True
            try:await self.checkpoint(cid,game,'aborting')
            except Exception:
                durable=False;log.exception('Journal temporarily unavailable: chat=%s',cid)
            await self.app.cancel_timer(game)
            await self.cancel_phase_notifications(cid)
            if self.enabled:
                try:await self.app.safe_economy.refund_start(self.app,game)
                except Exception:
                    durable=False;log.exception('Refund deferred: chat=%s',cid)
            try:await self.app.close_phase_prompts(game)
            except Exception:log.exception('Prompt cleanup failed: chat=%s',cid)
            failed=[]
            # Restore ONLY restrictions this bot recorded, not arbitrary moderator restrictions.
            ids=game.get('managed_permissions',{})
            for raw_uid,previous in list(ids.items()):
                uid=int(raw_uid)
                try:
                    from aiogram.types import ChatPermissions
                    await self.restore_permissions(cid,uid,previous)
                except (TelegramForbiddenError,TelegramBadRequest):
                    # A removed user cannot remain muted by this bot in this group.
                    try:
                        member=await self.app.bot.get_chat_member(cid,uid)
                        if getattr(member.status,'value',member.status) not in ('left','kicked','administrator','creator'):failed.append(uid)
                    except Exception:failed.append(uid)
                except Exception:failed.append(uid)
            if not game.get('abort_notice_sent'):
                notice={
                 'ru':'⚠️ Партия отменена из-за технического сбоя или перезапуска. Победители не назначены. Можно открыть новую регистрацию через /game.',
                 'kk':'⚠️ Техникалық ақау не қайта іске қосылу салдарынан ойын тоқтатылды. Жеңімпаз анықталмады. Жаңа тіркелу: /game.',
                 'en':'⚠️ The game was cancelled after an interruption. No winners were assigned. Start a new registration with /game.'}
                if game.get('cancelled_by_user'):
                    notice={'ru':'❌ Игра остановлена.', 'kk':'❌ Ойын тоқтатылды.', 'en':'❌ Game cancelled.'}
                if failed:
                    notice={k:v+' '+{'ru':'Восстановление прав ещё выполняется.', 'kk':'Құқықтарды қалпына келтіру жалғасуда.', 'en':'Permission restoration is still pending.'}[k] for k,v in notice.items()}
                if game.get('result_committed'):
                    notice={'ru':'⚠️ После завершения партии произошёл технический сбой. Результат и награды сохранены; ограничения снимаются.',
                            'kk':'⚠️ Ойыннан кейін техникалық ақау болды. Нәтиже мен марапаттар сақталды; шектеулер алынады.',
                            'en':'⚠️ An interruption occurred after the game. Results and rewards are saved; restrictions are being restored.'}
                try:
                    await self.app.bot.send_message(cid,notice.get(self.app.game_lang(game),notice['en']))
                    game['abort_notice_sent']=True
                except Exception:log.exception('Abort notification failed: chat=%s',cid)
            if failed or not durable:
                game['managed_permissions']={str(uid):ids.get(uid,ids.get(str(uid),{})) for uid in failed}
                try:await self.checkpoint(cid,game,'aborting')
                except Exception:log.exception('Cleanup journal deferred: chat=%s',cid)
                # Keep a visible blocked state; do not let a new game hide unfinished cleanup.
                self.app.games[cid]=game
                log.error('Restriction cleanup pending: chat=%s users=%s',cid,failed)
            else:
                try:
                    await self.checkpoint(cid,game,'aborted')
                except Exception:
                    self.app.games[cid]=game
                    log.exception('Cleanup completion deferred: chat=%s',cid)
                else:
                    if self.app.games.get(cid) is game:self.app.games.pop(cid,None)
            log.error('Game safely cancelled: chat=%s reason=%s',cid,reason)
    async def restore_permissions(self,cid,uid,record):
        from aiogram.types import ChatPermissions
        permissions=record.get('permissions',record)
        until=record.get('until_date',0)
        if until and until < time.time()+30:
            chat=await self.app.bot.get_chat(cid)
            if not chat.permissions:raise RuntimeError('Group permissions unavailable')
            permissions=chat.permissions.model_dump(exclude_none=True);until=0
        await self.app.bot.restrict_chat_member(cid,uid,permissions=ChatPermissions(**permissions),until_date=until,use_independent_chat_permissions=True)

    async def recover(self):
        pool=await get_pool()
        async with pool.acquire() as c:
            rows=await c.fetch("SELECT chat_id,payload,status FROM mafia_runtime_games WHERE status IN ('active','aborting')")
        for row in rows:
            payload=row['payload'];g=json.loads(payload) if isinstance(payload,str) else payload
            g['players']={int(k):v for k,v in g.get('players',{}).items()}
            self.app.games[row['chat_id']]=g
            await self.abort(row['chat_id'],'process restart',g)
    def spawn(self,coroutine,cid=None,label='background'):
        async def guarded():
            try:return await coroutine
            except asyncio.CancelledError:raise
            except StaleNotification:return
            except Exception:
                log.exception('Background task failed: %s chat=%s',label,cid)
                if cid is not None:
                    try:await self.abort(cid,label)
                    except Exception:log.exception('Durable cleanup unavailable: chat=%s',cid)
        task=asyncio.create_task(guarded());self.tasks.add(task);task.add_done_callback(self.tasks.discard);return task
    async def maintenance(self):
        while True:
            await asyncio.sleep(10)
            for cid,g in list(self.app.games.items()):
                if g.get('phase')=='aborted':
                    try:await self.abort(cid,'retry pending cleanup',g)
                    except Exception:log.exception('Cleanup retry failed: chat=%s',cid)

    async def shutdown(self):
        self.draining=True
        for task in list(self.tasks):
            if task is not asyncio.current_task():task.cancel()
        active=[task for task in self.updates if task is not asyncio.current_task()]
        if active:
            _,pending=await asyncio.wait(active,timeout=15)
            for task in pending:task.cancel()
            if pending:await asyncio.gather(*pending,return_exceptions=True)
        for cid,g in list(self.app.games.items()):await self.checkpoint(cid,g)
        tasks=[task for task in self.tasks if task is not asyncio.current_task()]
        for task in tasks:task.cancel()
        if tasks:await asyncio.gather(*tasks,return_exceptions=True)

    def serialized(self,fn):
        @functools.wraps(fn)
        async def wrapped(cid,*args,**kw):
            async with self.lock(cid):
                try:
                    before=self.app.games.get(cid)
                    result=await fn(cid,*args,**kw)
                    if cid in self.app.games:await self.checkpoint(cid)
                    elif before:await self.checkpoint(cid,before,"aborted" if before.get("phase")=="aborted" else "finished")
                    return result
                except asyncio.CancelledError:raise
                except Exception:
                    log.exception('Game transition failed: %s chat=%s',fn.__name__,cid)
                    await self.abort(cid,fn.__name__)
                    raise
        return wrapped
    def phase_notification(self,cid,coroutine):
        g=self.app.games.get(cid)
        if not self.enabled:
            coroutine.close()
            return None
        epoch=g.get('round_id') if g else None
        def current():return self.app.games.get(cid) is g and g.get('phase')=='night' and g.get('round_id')==epoch
        async def run():
            token=DELIVERY_GUARD.set(current)
            try:
                if current():return await coroutine
                coroutine.close()
            finally:DELIVERY_GUARD.reset(token)
        task=self.spawn(run(),label='night notification')
        self.phase_notifications.setdefault(cid,set()).add(task)
        task.add_done_callback(self.phase_notifications[cid].discard)
        task.add_done_callback(lambda done:coroutine.close() if done.cancelled() else None)
        return task
    async def cancel_phase_notifications(self,cid):
        tasks=[task for task in self.phase_notifications.get(cid,set()) if task is not asyncio.current_task()]
        for task in tasks:
            if task is not asyncio.current_task():task.cancel()
        if tasks:await asyncio.gather(*tasks,return_exceptions=True)
    async def cancel_publication(self,cid,kind):
        tasks=self.confirmation_tasks if kind=='confirmation' else self.vote_tasks
        task=tasks.get(cid)
        if task and task is not asyncio.current_task() and not task.done():
            task.cancel();await asyncio.gather(task,return_exceptions=True)
    def schedule_confirmation(self,cid):
        if not self.enabled:return
        old=self.confirmation_tasks.get(cid)
        if old and not old.done():return
        async def update():
            await asyncio.sleep(1.2)
            g=self.app.games.get(cid)
            if not g or g.get('phase')!='execution_confirmation' or not g.get('execution_message_id'):return
            mid=g['execution_message_id'];epoch=g.get('round_id')
            guard=DELIVERY_GUARD.set(lambda:self.app.games.get(cid) is g and g.get('phase')=='execution_confirmation' and g.get('round_id')==epoch and g.get('execution_message_id')==mid)
            try:
                await self.app.bot.edit_message_reply_markup(chat_id=cid,message_id=mid,reply_markup=self.app.execution_confirmation_keyboard(g))
            except TelegramBadRequest as exc:
                if 'message is not modified' not in str(exc).lower():raise
            finally:DELIVERY_GUARD.reset(guard)
        self.confirmation_tasks[cid]=self.spawn(update(),cid,'confirmation counts')
    def schedule_mafia(self,cid):
        if not self.enabled:return
        old=self.mafia_tasks.get(cid)
        if old and not old.done():return
        async def update():
            await asyncio.sleep(.3)
            g=self.app.games.get(cid)
            if not g or g.get('phase')!='night':return
            lines=[]
            for uid,target in list(g.get('night_actions',{}).get('mafia',{}).items()):
                if target in g['players']:
                    lines.append(f"{self.app.mention(uid,self.app.short_name(self.app.stable_player_label(g,uid)))} → {self.app.mention(target,self.app.short_name(self.app.stable_player_label(g,target)))}")
            if not lines:return
            body='🤵🏻\n'+'\n'.join(lines)
            messages=g.setdefault('mafia_ballot_messages',{})
            for uid in self.app.expected_actors(g,'mafia'):
                mid=messages.get(uid)
                if mid:
                    try:await self.app.bot.edit_message_text(body,chat_id=uid,message_id=mid,parse_mode='HTML')
                    except TelegramBadRequest as exc:
                        if 'message is not modified' not in str(exc).lower():raise
                else:
                    msg=await self.app.bot.send_message(uid,body,parse_mode='HTML');messages[uid]=msg.message_id
        self.mafia_tasks[cid]=self.phase_notification(cid,update())

    async def publish_votes(self,cid,final=False):
        if not self.enabled:return
        g=self.app.games.get(cid)
        if not g or self.app.game_cfg(g).get('secret_voting'):return
        lines=[]
        for uid,target in g.get('votes',{}).items():
            if not target:continue
            lines.append(f"{self.app.mention(uid,self.app.short_name(self.app.stable_player_label(g,uid)))} → {self.app.mention(target,self.app.short_name(self.app.stable_player_label(g,target)))}")
        if not lines:return
        heading={'ru':'🗳 Голоса жителей','kk':'🗳 Тұрғындардың дауыстары','en':'🗳 Residents’ votes'}.get(self.app.game_lang(g),'🗳 Votes')
        body=f'<b>{heading}</b>\n'+'\n'.join(lines)
        mid=g.get('public_votes_message_id')
        if mid:
            try:await self.app.bot.edit_message_text(body,chat_id=cid,message_id=mid,parse_mode='HTML')
            except TelegramBadRequest as exc:
                if 'message is not modified' not in str(exc).lower():raise
        else:
            msg=await self.app.bot.send_message(cid,body,parse_mode='HTML');g['public_votes_message_id']=msg.message_id
    def schedule_votes(self,cid):
        if not self.enabled:return
        task=self.vote_tasks.get(cid)
        if task and not task.done():return
        async def update():
            await asyncio.sleep(1.2)
            g=self.app.games.get(cid)
            if not g or g.get('phase')!='voting':return
            epoch=g.get('round_id')
            guard=DELIVERY_GUARD.set(lambda:self.app.games.get(cid) is g and g.get('phase')=='voting' and g.get('round_id')==epoch)
            try:await self.publish_votes(cid)
            finally:DELIVERY_GUARD.reset(guard)
        self.vote_tasks[cid]=self.spawn(update(),cid,'public votes')

class GameIsolation(BaseMiddleware):
    def __init__(self,runtime):self.runtime=runtime
    def chat_id(self,event):
        message=getattr(event,'message',None) or event
        chat=getattr(message,'chat',None)
        if chat and getattr(chat,'type',None) in ('group','supergroup'):return chat.id
        data=getattr(event,'data','') or ''
        parts=data.split(':')
        try:
            if parts[0] in ('next_join','next_skip'):return int(parts[1])
            if parts[0] in ('night','vote','detective_mode','confirm_exec','kamikaze','st','next_alert','leave_select'):
                for value in reversed(parts[1:]):
                    if value.startswith('-'):return int(value)
        except ValueError:return None
        command=(getattr(event,'text','') or '').split(maxsplit=1)
        if len(command)==2 and command[0].split('@')[0]=='/start' and command[1].startswith('join_'):
            try:return int(command[1][5:])
            except ValueError:return None
        # /leave in private can mutate one of several games. Lock only when unambiguous.
        if (getattr(event,'text','') or '').split('@')[0].split(' ')[0] in ('/leave','/quit','/exit'):
            uid=getattr(getattr(event,'from_user',None),'id',None)
            ids=[cid for cid,g in self.runtime.app.games.items() if uid in g.get('players',{})]
            if len(ids)==1:return ids[0]
        return None
    async def __call__(self,handler,event,data):
        if self.runtime.draining:
            if getattr(event,'data',None):await self.runtime.app.fast_ack(event)
            return
        task=asyncio.current_task();self.runtime.updates.add(task)
        try:return await self.handle(handler,event,data)
        finally:self.runtime.updates.discard(task)
    async def handle(self,handler,event,data):
        cid=self.chat_id(event)
        if cid is None:return await handler(event,data)
        lock=self.runtime.lock(cid)
        if getattr(event,'data',None) and lock.lock.locked():
            await self.runtime.app.fast_ack(event)
        async with lock:
            try:
                before=self.runtime.app.games.get(cid)
                result=await handler(event,data)
                after=self.runtime.app.games.get(cid)
                if after:await self.runtime.checkpoint(cid,after)
                elif before:await self.runtime.checkpoint(cid,before,'aborted' if before.get('phase')=='aborted' else 'finished')
                return result
            except asyncio.CancelledError:raise
            except Exception:
                log.exception('Game update failed: chat=%s',cid)
                if cid in self.runtime.app.games:await self.runtime.abort(cid,'update failed')
                else:raise


def install(app):
    runtime=Runtime(app)
    app.bot.session.middleware(runtime.transport)
    for observer in (app.dp.message,app.dp.callback_query):observer.outer_middleware(GameIsolation(runtime))
    return runtime
