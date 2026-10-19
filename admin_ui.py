"""Group onboarding, rental cards and ID display; game rules unchanged."""
from datetime import datetime, timezone
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder
from database import get_pool
import owner_features as owner
import copy

COPY = {
 'ru': {
  'inactive':'Аренда данного бота не активирована',
  'activation':'Активация бота на 30 дней стоит 💎 12',
  'balance':'Баланс чата: 💎 {balance}', 'rent':'Арендовать 🤵🏻', 'buy':'Купить 💎',
  'contribute':'Скинуться 💎', 'active':'Аренда данного бота активна до {expiry} UTC',
  'renew':'Продление бота на 30 дней стоит 💎 12',
  'welcome':'Привет!\nЯ бот-ведущий для игры в 🤵🏻 Мафию\nДля начала игры дай мне следующие права администратора:\n☑️ удалять сообщения\n☑️ блокировать пользователей\n☑️ закреплять сообщения',
  'rights':'<b>Права администратора получены!</b>\nЧтобы начать игру, используйте команду /game',
  'language':'🇷🇺 Язык / Language', 'help':'ℹ️ Помощь',
  'choose':'Сколько кристаллов перевести в чат «{title}»?\nТвой баланс: 💎 {balance}\n\nКристаллы будут списаны с твоего личного баланса.',
  'confirm':'Перевести 💎 {amount} в чат «{title}»?', 'yes':'Подтвердить 💎 {amount}',
  'done':'В чат переведено 💎 {amount}\nБаланс чата: 💎 {balance}',
  'id':'Твой ID: <code>{uid}</code>', 'need':'Недостаточно кристаллов. Нужно 💎 12.\nБаланс чата: 💎 {balance}',
  'private':'Открой бота в личке или отправь /id от своего аккаунта.',
 },
 'kk': {
  'inactive':'Бұл боттың жалға алу мерзімі белсендірілмеген',
  'activation':'Ботты 30 күнге белсендіру құны: 💎 12',
  'balance':'Чат теңгерімі: 💎 {balance}', 'rent':'Жалға алу 🤵🏻', 'buy':'Сатып алу 💎',
  'contribute':'Үлес қосу 💎', 'active':'Боттың жалға алу мерзімі: {expiry} UTC дейін',
  'renew':'Ботты 30 күнге ұзарту құны: 💎 12',
  'welcome':'Сәлем!\nМен 🤵🏻 Мафия ойынын жүргізетін ботпын\nОйынды бастау үшін маған мына әкімші құқықтарын бер:\n☑️ хабарламаларды жою\n☑️ пайдаланушыларды шектеу\n☑️ хабарламаларды бекіту',
  'rights':'<b>Әкімші құқықтары берілді!</b>\nОйынды бастау үшін /game командасын қолданыңыз',
  'language':'🇰🇿 Тіл / Language', 'help':'ℹ️ Көмек',
  'choose':'«{title}» чатына қанша кристалл аударасың?\nСенің теңгерімің: 💎 {balance}\n\nКристалдар жеке теңгеріміңнен алынады.',
  'confirm':'«{title}» чатына 💎 {amount} аударылсын ба?', 'yes':'Растау 💎 {amount}',
  'done':'Чатқа 💎 {amount} аударылды\nЧат теңгерімі: 💎 {balance}',
  'id':'Сенің ID нөмірің: <code>{uid}</code>', 'need':'Кристалл жеткіліксіз. 💎 12 қажет.\nЧат теңгерімі: 💎 {balance}',
  'private':'Ботты жекеде аш немесе /id командасын өз аккаунтыңнан жібер.',
 },
 'en': {
  'inactive':'Rental for this bot is not activated',
  'activation':'Activating the bot for 30 days costs 💎 12',
  'balance':'Chat balance: 💎 {balance}', 'rent':'Rent 🤵🏻', 'buy':'Buy 💎',
  'contribute':'Contribute 💎', 'active':'Bot rental is active until {expiry} UTC',
  'renew':'Extending the bot for 30 days costs 💎 12',
  'welcome':'Hello!\nI host 🤵🏻 Mafia games\nTo start playing, give me these administrator permissions:\n☑️ delete messages\n☑️ restrict users\n☑️ pin messages',
  'rights':'<b>Administrator permissions received!</b>\nTo start a game, use /game',
  'language':'🇺🇸 Language', 'help':'ℹ️ Help',
  'choose':'How many crystals would you like to transfer to “{title}”?\nYour balance: 💎 {balance}\n\nCrystals will be deducted from your personal balance.',
  'confirm':'Transfer 💎 {amount} to “{title}”?', 'yes':'Confirm 💎 {amount}',
  'done':'Transferred 💎 {amount} to the chat\nChat balance: 💎 {balance}',
  'id':'Your ID: <code>{uid}</code>', 'need':'Not enough crystals. 💎 12 required.\nChat balance: 💎 {balance}',
  'private':'Open the bot privately or send /id from your own account.',
 }}


def text(lang,key,**values):return COPY.get(lang,COPY['en'])[key].format(**values)


def private_url(app,payload):
    return f'https://t.me/{app.BOT_USERNAME}?start={payload}' if app.BOT_USERNAME else None


def balance_keyboard(app,chat_id):
    b=InlineKeyboardBuilder()
    url=private_url(app,'buy_diamond')
    if url:b.button(text=text(app.get_chat_settings(chat_id)['language'],'buy'),url=url)
    url=private_url(app,f'contribute_{chat_id}')
    if url:b.button(text=text(app.get_chat_settings(chat_id)['language'],'contribute'),url=url)
    b.adjust(1)
    return b.as_markup()


def rental_keyboard(app,chat_id,message_can_pay=True):
    b=InlineKeyboardBuilder();lang=app.get_chat_settings(chat_id)['language']
    if message_can_pay:b.button(text=text(lang,'rent'),callback_data=f'rent:activate:{chat_id}')
    url=private_url(app,'buy_diamond')
    if url:b.button(text=text(lang,'buy'),url=url)
    b.adjust(2)
    return b.as_markup()


async def rental_card(app,chat_id,edit_message=None,paid=False):
    pool=await get_pool()
    async with pool.acquire() as c:
        expiry=await c.fetchval('SELECT expires_at FROM mafia_rentals WHERE chat_id=$1',chat_id)
    balance=await app.get_chat_diamonds(chat_id)
    lang=app.get_chat_settings(chat_id)['language']
    active=expiry is not None and expiry>datetime.now(timezone.utc)
    heading=text(lang,'active',expiry=expiry.strftime('%d.%m.%Y %H:%M')) if active else text(lang,'inactive')
    body=f'<b>{app.esc(heading)}</b>\n\n'+text(lang,'renew' if active else 'activation')+'\n'+text(lang,'balance',balance=balance)
    keyboard=rental_keyboard(app,chat_id,not paid)
    if edit_message:
        await edit_message.edit_text(body,parse_mode='HTML',reply_markup=keyboard)
    else:
        await app.bot.send_message(chat_id,body,parse_mode='HTML',reply_markup=keyboard)


async def welcome(app,chat_id,rights=False):
    lang=app.get_chat_settings(chat_id)['language']
    if rights:await app.bot.send_message(chat_id,text(lang,'rights'),parse_mode='HTML')
    b=InlineKeyboardBuilder()
    b.button(text=text(lang,'language'),callback_data=f'group_language:{chat_id}')
    if app.BOT_USERNAME:b.button(text=text(lang,'help'),url=private_url(app,'help'))
    b.adjust(2)
    await app.bot.send_message(chat_id,text(lang,'welcome'),reply_markup=b.as_markup())


async def transfer(app,uid,chat_id,amount,request_key):
    """Atomic, idempotent personal-to-chat transfer with cache synchronization."""
    owner.positive_number(str(amount))
    if chat_id>=0:raise ValueError('Invalid group ID')
    async with owner.ECONOMY_LOCK:
        profile=app.get_user(uid)
        await app.save_user.__wrapped__(uid)
        pool=await get_pool()
        async with pool.acquire() as c:
            async with c.transaction():
                # Serialize transfers made by the same payer, including duplicate callbacks.
                await c.fetchval('SELECT diamonds FROM users WHERE telegram_id=$1 FOR UPDATE',uid)
                previous=await c.fetchrow('SELECT chat_id,amount FROM mafia_chat_transfers WHERE user_id=$1 AND request_key=$2',uid,request_key)
                if previous:
                    if previous['chat_id']!=chat_id or previous['amount']!=amount:raise ValueError('Transfer request mismatch')
                    return int(await c.fetchval('SELECT diamonds FROM mafia_chat_economy WHERE chat_id=$1',chat_id) or 0)
                balance=await c.fetchval('UPDATE users SET diamonds=diamonds-$2,updated_at=NOW() WHERE telegram_id=$1 AND diamonds >= $2 RETURNING diamonds',uid,amount)
                if balance is None:raise ValueError('❌ Недостаточно кристаллов на личном балансе.')
                chat_balance=await c.fetchval('''INSERT INTO mafia_chat_economy(chat_id,diamonds) VALUES($1,$2)
                  ON CONFLICT(chat_id) DO UPDATE SET diamonds=mafia_chat_economy.diamonds+$2,updated_at=NOW() RETURNING diamonds''',chat_id,amount)
                await c.execute('INSERT INTO mafia_chat_transfers(user_id,request_key,chat_id,amount) VALUES($1,$2,$3,$4)',uid,request_key,chat_id,amount)
        profile['diamonds']=balance
        app._saved_users[uid]=copy.deepcopy(profile)
        return chat_balance


async def contribute(app,message,chat_id):
    chat=await app.bot.get_chat(chat_id)
    if chat.type not in ('group','supergroup'):raise ValueError('Invalid group')
    uid=message.from_user.id;profile=app.get_user(uid,message.from_user.full_name);lang=app.get_lang(uid)
    b=InlineKeyboardBuilder()
    for amount in (1,5,10,12,30,50):b.button(text=f'💎 {amount}',callback_data=f'contribute:select:{chat_id}:{amount}')
    b.adjust(3)
    await message.answer(text(lang,'choose',title=chat.title or str(chat_id),balance=profile['diamonds']),reply_markup=b.as_markup(),parse_mode=None)


def install(app):
    @app.dp.message(Command('id'))
    async def own_id(message):
        if message.sender_chat or not message.from_user:
            await message.answer(text('ru','private'))
            return
        lang=app.get_lang(message.from_user.id)
        replied = getattr(message, 'reply_to_message', None)
        if replied is not None:
            target = getattr(replied, 'from_user', None)
            if getattr(replied, 'sender_chat', None) or target is None:
                notice = {
                    'ru': 'У этого сообщения нет открытого ID пользователя: оно отправлено от имени группы или канала.',
                    'kk': 'Бұл хабарлама топ не арна атынан жіберілген. Пайдаланушының ID нөмірі ашық емес.',
                    'en': 'This message was sent on behalf of a group or channel; a user ID is unavailable.',
                }.get(lang, 'A user ID is unavailable for this message.')
                await message.answer(notice)
                return
            name = app.esc(target.full_name)
            await message.answer(f'<a href="tg://user?id={target.id}">{name}</a>\nID: <code>{target.id}</code>', parse_mode='HTML')
            return
        await message.answer(text(lang,'id',uid=message.from_user.id),parse_mode='HTML')

    @app.dp.callback_query(lambda c:c.data and c.data.startswith('rent:activate:'))
    async def rent_button(callback):
        try:
            cid=int(callback.data.split(':')[2])
            if not callback.message or callback.message.chat.id!=cid or cid>=0:raise ValueError('Invalid group')
            if not owner.owner_only_id(callback.from_user.id) and not await app.is_group_admin(cid,callback.from_user.id):
                await callback.answer('❌ Только администратор группы.',show_alert=True);return
            if await app.get_chat_diamonds(cid)<owner.RENT_COST:
                lang=app.get_chat_settings(cid)['language'];balance=await app.get_chat_diamonds(cid)
                await callback.answer(text(lang,'need',balance=balance),show_alert=True);return
            await owner.purchase_rental(cid,callback.from_user.id,callback.message.message_id)
            await callback.answer()
            await rental_card(app,cid,callback.message,paid=True)
        except (ValueError,IndexError,TelegramBadRequest,TelegramForbiddenError) as exc:
            await callback.answer(str(exc),show_alert=True)

    @app.dp.callback_query(lambda c:c.data and c.data.startswith('group_language:'))
    async def group_language(callback):
        try:cid=int(callback.data.split(':')[1])
        except (ValueError,IndexError):return
        if not callback.message or callback.message.chat.id!=cid:return
        if not await app.is_settings_admin(cid,callback.from_user.id):
            await callback.answer('Нет доступа',show_alert=True);return
        try:
            await app.bot.send_message(callback.from_user.id,app.stx(app.get_chat_settings(cid)['language'],'choose_lang'),reply_markup=app.language_settings_keyboard(cid))
        except (TelegramBadRequest, TelegramForbiddenError):
            await callback.answer('Сначала открой бота в личке и нажми /start.',show_alert=True)
            return
        await callback.answer()

    @app.dp.callback_query(lambda c:c.data and c.data.startswith('contribute:'))
    async def contribute_button(callback):
        if not callback.message or callback.message.chat.type!='private':
            await callback.answer('Открой бота в личке.',show_alert=True);return
        try:
            _,mode,cid,raw=callback.data.split(':');cid=int(cid);amount=owner.positive_number(raw)
            if amount not in (1,5,10,12,30,50) or cid>=0:raise ValueError('Invalid contribution')
            uid=callback.from_user.id;lang=app.get_lang(uid)
            if mode=='select':
                chat=await app.bot.get_chat(cid);b=InlineKeyboardBuilder()
                b.button(text=text(lang,'yes',amount=amount),callback_data=f'contribute:pay:{cid}:{amount}')
                await callback.answer()
                await callback.message.edit_text(text(lang,'confirm',amount=amount,title=chat.title or str(cid)),reply_markup=b.as_markup(),parse_mode=None)
            elif mode=='pay':
                balance=await transfer(app,uid,cid,amount,f'button:{callback.message.message_id}')
                await callback.answer()
                await callback.message.edit_text(text(lang,'done',amount=amount,balance=balance),reply_markup=None)
            else:raise ValueError('Invalid action')
        except (ValueError,IndexError,TelegramBadRequest,TelegramForbiddenError) as exc:
            await callback.answer(str(exc),show_alert=True)
