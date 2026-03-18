# bot.py — Мафия бот (Мафия + Баланс + Платежи + Рефералка)

import asyncio
import logging
import time
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command, CommandObject
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.client.session.aiohttp import AiohttpSession

import db
from config import (BOT_TOKEN, ADMIN_ID, CARD_NUMBER, CARD_HOLDER,
                    MAFIA_TEAM_SIZE, MAFIA_MIN_TEAMS, MAFIA_MAX_TEAMS,
                    MAFIA_PREMIUM_FEE)

from handlers.mafia     import router as mafia_router
from handlers.broadcast import router as broadcast_router

# ── Инициализация ─────────────────────────────────────────────
_session = AiohttpSession(timeout=60)
bot = Bot(token=BOT_TOKEN, session=_session)
dp  = Dispatcher(storage=MemoryStorage())

dp.include_router(mafia_router)
dp.include_router(broadcast_router)


class GameStates(StatesGroup):
    waiting_for_card = State()


async def is_user_admin(chat_id: int, user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(chat_id, user_id)
        return member.status in ["creator", "administrator"]
    except:
        return False


# ── /start ────────────────────────────────────────────────────
@dp.message(Command("start"))
async def cmd_start(message: types.Message, command: CommandObject):
    if message.chat.type != "private":
        return

    uid       = message.from_user.id
    uname     = message.from_user.username or message.from_user.first_name
    full_name = message.from_user.full_name
    args      = command.args

    ref_id    = int(args) if args and args.isdigit() and int(args) != uid else None
    user_data = db.db_query("SELECT id FROM users WHERE id=%s", (uid,), fetchone=True)

    if not user_data:
        db.register_user(uid, uname, full_name, 'ru', ref_id)
        if ref_id:
            try:
                await bot.send_message(ref_id,
                    "🔔 <b>У вас новый реферал!</b>", parse_mode="HTML")
            except:
                pass
    else:
        db.db_query("UPDATE users SET username=%s, full_name=%s WHERE id=%s",
                    (uname, full_name, uid), commit=True)

    builder = InlineKeyboardBuilder()
    builder.row(
        types.InlineKeyboardButton(text="🇷🇺 Русский",   callback_data="set_lang_ru"),
        types.InlineKeyboardButton(text="🇺🇿 O'zbekcha", callback_data="set_lang_uz")
    )
    await message.answer(
        f"👋 Привет / Salom, <b>{message.from_user.first_name}</b>!\n"
        "Выберите язык / Tilni tanlang:",
        reply_markup=builder.as_markup(), parse_mode="HTML"
    )


# ── Язык ──────────────────────────────────────────────────────
@dp.callback_query(F.data.startswith("set_lang_"))
async def set_lang_callback(call: types.CallbackQuery):
    lang = call.data.split("_")[2]
    uid  = call.from_user.id
    db.db_query("UPDATE users SET lang=%s, username=%s, full_name=%s WHERE id=%s",
                (lang, call.from_user.username or '', call.from_user.full_name, uid),
                commit=True)
    await _send_main_menu(call, lang)
    await call.answer()


@dp.callback_query(F.data == "main_menu_back")
async def back_to_main(call: types.CallbackQuery, state: FSMContext):
    await call.answer()
    await state.clear()
    uid  = call.from_user.id
    res  = db.db_query("SELECT lang FROM users WHERE id=%s", (uid,), fetchone=True)
    lang = res['lang'] if res else 'ru'
    await _send_main_menu(call, lang)


# ── Главное меню ──────────────────────────────────────────────
async def _send_main_menu(call: types.CallbackQuery, lang: str):
    uid = call.from_user.id
    res = db.db_query("SELECT balance, bonus_balance FROM users WHERE id=%s",
                      (uid,), fetchone=True)
    balance = int(res['balance'] or 0) if res else 0
    bonus   = int(res['bonus_balance'] or 0) if res else 0

    fmt_bal   = f"{balance:,}".replace(",", " ")
    fmt_bonus = f"{bonus:,}".replace(",", " ")
    builder   = InlineKeyboardBuilder()

    if lang == "ru":
        text = f"👋 <b>Добро пожаловать!</b>\n\n💰 Баланс: <b>{fmt_bal} сум</b>"
        if bonus > 0:
            text += f"\n🎁 Бонусы: <b>{fmt_bonus} сум</b>"
        text += "\n\nВыберите действие:"
        builder.row(types.InlineKeyboardButton(text="🎭 Мафия", callback_data="mafia_menu"))
        builder.row(types.InlineKeyboardButton(
            text="👥 Добавить в группу",
            url="https://t.me/intelectgamebot?startgroup=true"))
        builder.row(
            types.InlineKeyboardButton(text="💰 Баланс",    callback_data="balance_menu"),
            types.InlineKeyboardButton(text="🎁 Рефералка", callback_data="ref_menu")
        )
        builder.row(types.InlineKeyboardButton(text="📜 Правила", callback_data="show_rules"))
    else:
        text = f"👋 <b>Xush kelibsiz!</b>\n\n💰 Balans: <b>{fmt_bal} so'm</b>"
        if bonus > 0:
            text += f"\n🎁 Bonus: <b>{fmt_bonus} so'm</b>"
        text += "\n\nHarakatni tanlang:"
        builder.row(types.InlineKeyboardButton(text="🎭 Mafiya", callback_data="mafia_menu"))
        builder.row(types.InlineKeyboardButton(
            text="👥 Guruhga qo'shish",
            url="https://t.me/intelectgamebot?startgroup=true"))
        builder.row(
            types.InlineKeyboardButton(text="💰 Balans",  callback_data="balance_menu"),
            types.InlineKeyboardButton(text="🎁 Referal", callback_data="ref_menu")
        )
        builder.row(types.InlineKeyboardButton(text="📜 Qoidalar", callback_data="show_rules"))

    try:
        await call.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode="HTML")
    except:
        await call.message.answer(text, reply_markup=builder.as_markup(), parse_mode="HTML")


# ── Мафия меню ────────────────────────────────────────────────
@dp.callback_query(F.data == "mafia_menu")
async def mafia_menu_handler(call: types.CallbackQuery):
    uid         = call.from_user.id
    lang        = db.get_lang(uid)
    fmt_premium = f"{MAFIA_PREMIUM_FEE:,}".replace(",", " ")

    if lang == 'ru':
        text = (
            "🎭 <b>МАФИЯ — Командный турнир</b>\n\n"
            "🎮 <b>Вход бесплатный!</b>\n"
            f"👥 Команды: {MAFIA_MIN_TEAMS}–{MAFIA_MAX_TEAMS}, по {MAFIA_TEAM_SIZE} игрока\n\n"
            f"✨ <b>Премиум роль: {fmt_premium} сум</b>\n"
            "Гарантия топ-роли: 👑 Дон · 🔍 Комиссар · 👼 Ангел · 💥 Бомбардир · 🥷 Ниндзя\n\n"
            "🎮 Игра проходит в группе.\n"
            "<i>Добавь бота в группу и используй /grouptur</i>"
        )
        builder = InlineKeyboardBuilder()
        builder.row(types.InlineKeyboardButton(
            text=f"✨ Купить премиум роль ({fmt_premium} сум)",
            callback_data="mafia_premium_info"))
        builder.row(types.InlineKeyboardButton(text="📖 Правила",         callback_data="mafia_rules"))
        builder.row(types.InlineKeyboardButton(text="👥 Добавить в группу",
                                               url="https://t.me/intelectgamebot?startgroup=true"))
        builder.row(types.InlineKeyboardButton(text="⬅️ Назад",           callback_data="main_menu_back"))
    else:
        text = (
            "🎭 <b>MAFIYA — Jamoa turniri</b>\n\n"
            "🎮 <b>Kirish bepul!</b>\n"
            f"👥 Jamoalar: {MAFIA_MIN_TEAMS}–{MAFIA_MAX_TEAMS}, {MAFIA_TEAM_SIZE} kishidan\n\n"
            f"✨ <b>Premium rol: {fmt_premium} so'm</b>\n"
            "Top-rol kafolati: 👑 Don · 🔍 Komissar · 👼 Angel · 💥 Bombardir · 🥷 Ninja\n\n"
            "🎮 O'yin guruhda o'tkaziladi.\n"
            "<i>Botni guruhga qo'shing va /grouptur ishlating</i>"
        )
        builder = InlineKeyboardBuilder()
        builder.row(types.InlineKeyboardButton(
            text=f"✨ Premium rol ({fmt_premium} so'm)",
            callback_data="mafia_premium_info"))
        builder.row(types.InlineKeyboardButton(text="📖 Qoidalar",        callback_data="mafia_rules"))
        builder.row(types.InlineKeyboardButton(text="👥 Guruhga qo'shish",
                                               url="https://t.me/intelectgamebot?startgroup=true"))
        builder.row(types.InlineKeyboardButton(text="⬅️ Orqaga",          callback_data="main_menu_back"))

    try:
        await call.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode="HTML")
    except:
        await call.message.answer(text, reply_markup=builder.as_markup(), parse_mode="HTML")
    await call.answer()


# ── Баланс ────────────────────────────────────────────────────
@dp.callback_query(F.data == "balance_menu")
async def balance_menu_handler(call: types.CallbackQuery):
    await call.answer()
    uid = call.from_user.id
    res = db.db_query("SELECT balance, lang, bonus_balance FROM users WHERE id=%s",
                      (uid,), fetchone=True)
    balance  = int(res['balance'] or 0)      if res else 0
    lang     = res['lang']                    if res else 'ru'
    bonus_bal= int(res['bonus_balance'] or 0) if res else 0

    fmt_bal   = f"{balance:,}".replace(",", " ")
    fmt_bonus = f"{bonus_bal:,}".replace(",", " ")

    if lang == 'ru':
        text = f"🏦 <b>Ваш кошелёк</b>\n\n🆔 ID: <code>{uid}</code>\n💰 Баланс: <b>{fmt_bal} сум</b>\n"
        if bonus_bal > 0:
            text += f"🎁 Бонусный счёт: <b>{fmt_bonus} сум</b>\n"
        text += "\nПополните счёт или выведите выигрыш."
        btns = ["💳 Пополнить", "💸 Вывести", "⬅️ Назад"]
    else:
        text = f"🏦 <b>Hamyoningiz</b>\n\n🆔 ID: <code>{uid}</code>\n💰 Balans: <b>{fmt_bal} so'm</b>\n"
        if bonus_bal > 0:
            text += f"🎁 Bonus: <b>{fmt_bonus} so'm</b>\n"
        text += "\nHisobni to'ldiring yoki yutug'ingizni yeching."
        btns = ["💳 To'ldirish", "💸 Yechib olish", "⬅️ Orqaga"]

    builder = InlineKeyboardBuilder()
    builder.row(
        types.InlineKeyboardButton(text=btns[0], callback_data="topup_menu"),
        types.InlineKeyboardButton(text=btns[1], callback_data="withdraw_menu")
    )
    builder.row(types.InlineKeyboardButton(text=btns[2], callback_data="main_menu_back"))
    try:
        await call.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode="HTML")
    except:
        pass


# ── Пополнение ────────────────────────────────────────────────
@dp.callback_query(F.data == "topup_menu")
async def topup_menu_handler(call: types.CallbackQuery):
    await call.answer()
    uid      = call.from_user.id
    res      = db.db_query("SELECT lang FROM users WHERE id=%s", (uid,), fetchone=True)
    lang     = res['lang'] if res else 'ru'
    currency = "сум" if lang == 'ru' else "so'm"
    back_btn = "⬅️ Назад" if lang == 'ru' else "⬅️ Orqaga"
    text     = ("💵 <b>Выберите сумму пополнения:</b>" if lang == 'ru'
                else "💵 <b>To'ldirish summasini tanlang:</b>")

    builder = InlineKeyboardBuilder()
    for amt in [20000, 30000, 50000, 100000]:
        fmt = f"{amt:,}".replace(",", " ")
        builder.button(text=f"{fmt} {currency}", callback_data=f"buy_{amt}")
    builder.adjust(2)
    builder.row(types.InlineKeyboardButton(text=back_btn, callback_data="balance_menu"))
    try:
        await call.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode="HTML")
    except:
        pass


@dp.callback_query(F.data.startswith("buy_"))
async def process_buy_amount(call: types.CallbackQuery):
    await call.answer()
    try:
        base_amount   = int(call.data.split("_")[1])
        uid           = call.from_user.id
        unique_tail   = ((uid + int(time.time())) % 999) + 1
        unique_amount = base_amount + unique_tail
        now           = int(time.time())

        db.db_query("UPDATE users SET pending_amount=%s, pending_created_at=%s WHERE id=%s",
                    (unique_amount, now, uid), commit=True)
        db.db_query("INSERT INTO payments (user_id, amount, created_at, status) VALUES (%s,%s,%s,'pending')",
                    (uid, unique_amount, now), commit=True)

        res  = db.db_query("SELECT lang FROM users WHERE id=%s", (uid,), fetchone=True)
        lang = res['lang'] if res else 'ru'
        fmt  = f"{unique_amount:,}".replace(",", " ")

        if lang == "ru":
            text = (f"💳 <b>Пополнение баланса</b>\n\n"
                    f"💰 <b>К переводу точно:</b>\n<code>{fmt} сум</code>\n\n"
                    f"❗ Переведите <b>ТОЧНО ЭТУ СУММУ</b> для автозачисления\n"
                    f"🕒 Действительно 15 минут\n\n"
                    f"💳 <code>{CARD_NUMBER}</code>\n👤 {CARD_HOLDER}\n\nПосле оплаты нажмите 👇")
            btn_paid, btn_back = "✅ Я оплатил", "⬅️ Назад"
        else:
            text = (f"💳 <b>Balansni to'ldirish</b>\n\n"
                    f"💰 <b>To'lov summasi:</b>\n<code>{fmt} so'm</code>\n\n"
                    f"❗ <b>AYNAN SHU SUMMANI</b> o'tkazing\n"
                    f"🕒 15 daqiqa amal qiladi\n\n"
                    f"💳 <code>{CARD_NUMBER}</code>\n👤 {CARD_HOLDER}\n\nTo'lovdan so'ng 👇")
            btn_paid, btn_back = "✅ To'ladim", "⬅️ Orqaga"

        builder = InlineKeyboardBuilder()
        builder.button(text=btn_paid, callback_data="check_payment")
        builder.button(text=btn_back, callback_data="topup_menu")
        builder.adjust(1)
        await call.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode="HTML")
    except Exception as e:
        logging.error(f"buy_handler error: {e}")


@dp.callback_query(F.data == "check_payment")
async def check_payment(call: types.CallbackQuery):
    uid  = call.from_user.id
    res  = db.db_query("SELECT lang FROM users WHERE id=%s", (uid,), fetchone=True)
    lang = res['lang'] if res else "ru"
    try:
        await call.message.delete()
    except:
        pass

    wait_text   = ("⏳ <b>Подождите 40 секунд...</b>\nПроверяем платёж." if lang == "ru"
                   else "⏳ <b>40 soniya kuting...</b>")
    waiting_msg = await call.message.answer(wait_text, parse_mode="HTML")

    for _ in range(8):
        payment = db.db_query("""
            SELECT id, amount, status FROM payments
            WHERE user_id=%s AND status IN ('confirmed','processing','completed')
            ORDER BY id DESC LIMIT 1
        """, (uid,), fetchone=True)

        if payment:
            p_id           = payment['id']
            raw_amount     = payment['amount']
            current_status = payment['status']

            u_data     = db.db_query("SELECT bonus_received, referrer_id FROM users WHERE id=%s",
                                     (uid,), fetchone=True)
            u_received = u_data['bonus_received'] if u_data else False
            ref_id     = u_data['referrer_id']    if u_data else None
            clean_amount = (raw_amount // 1000) * 1000
            bonus_amount = 0

            if current_status == 'confirmed':
                db.db_query("UPDATE payments SET status='processing' WHERE id=%s",
                            (p_id,), commit=True)
                if clean_amount >= 20000 and not u_received:
                    bonus_amount = int(clean_amount * 0.5)
                    db.db_query(
                        "UPDATE users SET balance=balance+%s, bonus_balance=bonus_balance+%s,"
                        " bonus_received=TRUE WHERE id=%s",
                        (clean_amount, bonus_amount, uid), commit=True)
                else:
                    db.db_query("UPDATE users SET balance=balance+%s WHERE id=%s",
                                (clean_amount, uid), commit=True)
                db.db_query("UPDATE payments SET status='completed' WHERE id=%s",
                            (p_id,), commit=True)

            if ref_id:
                ref_bonus = int(clean_amount * 0.05)
                db.db_query(
                    "UPDATE users SET balance=balance+%s, bonus_balance=bonus_balance+%s WHERE id=%s",
                    (ref_bonus, ref_bonus, ref_id), commit=True)
                try:
                    inv_lang = db.get_lang(ref_id)
                    fmt_ref  = f"{ref_bonus:,}".replace(",", " ")
                    await bot.send_message(ref_id,
                        f"🎁 <b>Реферальный бонус!</b>\n+5%: <b>+{fmt_ref} сум</b>"
                        if inv_lang == "ru"
                        else f"🎁 <b>Referal bonus!</b>\n+5%: <b>+{fmt_ref} so'm</b>",
                        parse_mode="HTML")
                except:
                    pass

            res_b        = db.db_query("SELECT balance FROM users WHERE id=%s",
                                       (uid,), fetchone=True)
            new_balance  = res_b['balance'] if res_b else 0
            fmt_amount   = f"{clean_amount:,}".replace(",", " ")
            fmt_balance  = f"{new_balance:,}".replace(",", " ")
            success_text = (f"✅ <b>Баланс пополнен!</b>\n\n💰 +{fmt_amount} сум"
                            if lang == "ru"
                            else f"✅ <b>Balans to'ldirildi!</b>\n\n💰 +{fmt_amount} so'm")
            if bonus_amount > 0:
                fmt_b        = f"{bonus_amount:,}".replace(",", " ")
                success_text += (f"\n🎁 Бонус +50%: {fmt_b} сум" if lang == "ru"
                                 else f"\n🎁 Bonus +50%: {fmt_b} so'm")
            success_text += (f"\n\n💳 Итого: {fmt_balance} сум" if lang == "ru"
                             else f"\n\n💳 Jami: {fmt_balance} so'm")

            builder = InlineKeyboardBuilder()
            builder.button(text="💰 Кошелёк" if lang == "ru" else "💰 Hamyon",
                           callback_data="balance_menu")
            try:
                await waiting_msg.delete()
            except:
                pass
            return await call.message.answer(success_text,
                                             reply_markup=builder.as_markup(), parse_mode="HTML")
        await asyncio.sleep(5)

    try:
        await waiting_msg.delete()
    except:
        pass
    builder = InlineKeyboardBuilder()
    builder.button(text="📩 Написать админу" if lang == "ru" else "📩 Adminga yozish",
                   url="https://t.me/Simplejon")
    builder.button(text="🏠 Меню" if lang == "ru" else "🏠 Menyu",
                   callback_data="main_menu_back")
    builder.adjust(1)
    await call.message.answer(
        "⚠️ <b>Платёж не обнаружен.</b>\nЕсли оплатили — подождите ещё пару минут."
        if lang == "ru" else "⚠️ <b>To'lov topilmadi.</b>",
        reply_markup=builder.as_markup(), parse_mode="HTML")


# ── Вывод ─────────────────────────────────────────────────────
@dp.callback_query(F.data == "withdraw_menu")
async def withdraw_init(call: types.CallbackQuery, state: FSMContext):
    uid = call.from_user.id
    res = db.db_query("SELECT balance, lang, bonus_balance FROM users WHERE id=%s",
                      (uid,), fetchone=True)
    balance   = int(res['balance'] or 0)       if res else 0
    lang      = res['lang']                     if res else 'ru'
    bonus_bal = int(res['bonus_balance'] or 0)  if res else 0
    real_money = max(0, balance - bonus_bal)

    if real_money < 50000:
        alert = (f"❌ Недостаточно!\nБаланс: {balance:,} сум\nБонусы: {bonus_bal:,} сум\n"
                 f"Доступно: {real_money:,} сум\nМинимум: 50 000 сум"
                 if lang == 'ru'
                 else f"❌ Yetarli emas!\nBalans: {balance:,} so'm\nBonus: {bonus_bal:,} so'm\n"
                      f"Mavjud: {real_money:,} so'm\nMinimal: 50 000 so'm")
        return await call.answer(alert.replace(",", " "), show_alert=True)

    await state.set_state(GameStates.waiting_for_card)
    fmt_real = f"{real_money:,}".replace(",", " ")

    if lang == 'ru':
        text     = (f"💰 <b>Доступно: {fmt_real} сум</b>\n\n"
                    "Введите номер карты и сумму через пробел:\n"
                    "📝 Пример: <code>9860123412341234 50000</code>")
        btn_back = "⬅️ Отмена"
    else:
        text     = (f"💰 <b>Yechish mumkin: {fmt_real} so'm</b>\n\n"
                    "Karta raqami va summani kiriting:\n"
                    "📝 Namuna: <code>9860123412341234 50000</code>")
        btn_back = "⬅️ Bekor qilish"

    builder = InlineKeyboardBuilder()
    builder.row(types.InlineKeyboardButton(text=btn_back, callback_data="balance_menu"))
    try:
        await call.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode="HTML")
    except:
        pass
    await call.answer()


@dp.message(GameStates.waiting_for_card)
async def withdraw_step2(message: types.Message, state: FSMContext):
    if not message.text or message.text.startswith("/"):
        await state.clear()
        return
    uid = message.from_user.id
    try:
        parts = message.text.split()
        if len(parts) < 2:
            return await message.answer("⚠️ Введите карту и сумму через пробел!")
        card_info = parts[0]
        amount    = int("".join(parts[1:]))

        res     = db.db_query("SELECT balance, lang FROM users WHERE id=%s", (uid,), fetchone=True)
        balance = int(res['balance'] or 0) if res else 0
        lang    = res['lang'] if res else 'ru'

        if amount < 50000:
            return await message.answer("❌ Минимум 50 000 сум" if lang == 'ru'
                                        else "❌ Minimal 50 000 so'm")
        if amount > balance:
            fmt = f"{balance:,}".replace(",", " ")
            return await message.answer(f"❌ Недостаточно. Баланс: {fmt} сум" if lang == 'ru'
                                        else f"❌ Yetarli emas. Balans: {fmt} so'm")

        db.db_query("UPDATE users SET balance=balance-%s WHERE id=%s",
                    (amount, uid), commit=True)
        await state.clear()

        builder = InlineKeyboardBuilder()
        builder.button(text="✅ ОПЛАЧЕНО",  callback_data=f"payout_done_{uid}_{amount}")
        builder.button(text="❌ ОТКЛОНИТЬ", callback_data=f"payout_reject_{uid}_{amount}")
        builder.adjust(1)
        admin_text = (f"💸 <b>ЗАЯВКА НА ВЫВОД</b>\n\n"
                      f"👤 {message.from_user.full_name}\n"
                      f"💳 Карта: <code>{card_info}</code>\n"
                      f"💰 Сумма: <b>{amount:,} сум</b>\n"
                      f"🆔 ID: <code>{uid}</code>").replace(",", " ")
        await bot.send_message(ADMIN_ID, admin_text,
                               parse_mode="HTML", reply_markup=builder.as_markup())
        await message.answer(
            "✅ <b>Заявка принята!</b>\nОжидайте до 24 часов." if lang == 'ru'
            else "✅ <b>So'rov qabul qilindi!</b>\n24 soat ichida.", parse_mode="HTML")
    except ValueError:
        await message.answer("⚠️ Введите сумму числом!")
    except Exception as e:
        logging.error(f"Withdraw error: {e}")


@dp.callback_query(F.data.startswith("payout_done_"), F.from_user.id == ADMIN_ID)
async def payout_confirm(call: types.CallbackQuery):
    _, _, uid_s, amt_s = call.data.split("_")
    uid, amt = int(uid_s), int(amt_s)
    lang = db.get_lang(uid)
    msg  = (f"🌟 <b>Перевод выполнен!</b>\n💸 <b>{amt:,} сум</b> поступили на карту.".replace(",", " ")
            if lang == 'ru'
            else f"🌟 <b>To'lov bajarildi!</b>\n💸 <b>{amt:,} so'm</b> kartangizga o'tdi.".replace(",", " "))
    try:
        kb = InlineKeyboardBuilder()
        kb.button(text="🏠 Меню" if lang == 'ru' else "🏠 Menyu", callback_data="main_menu_back")
        await bot.send_message(uid, msg, reply_markup=kb.as_markup(), parse_mode="HTML")
    except:
        pass
    await call.message.edit_text(f"✅ Выплачено {amt:,} → {uid}".replace(",", " "))
    await call.answer("✅")


@dp.callback_query(F.data.startswith("payout_reject_"), F.from_user.id == ADMIN_ID)
async def payout_reject(call: types.CallbackQuery):
    _, _, uid_s, amt_s = call.data.split("_")
    uid, amt = int(uid_s), int(amt_s)
    db.db_query("UPDATE users SET balance=balance+%s WHERE id=%s", (amt, uid), commit=True)
    lang = db.get_lang(uid)
    msg  = (f"⚠️ <b>Отказ.</b>\n{amt:,} сум возвращены на баланс.".replace(",", " ")
            if lang == 'ru'
            else f"⚠️ <b>Rad etildi.</b>\n{amt:,} so'm balansga qaytarildi.".replace(",", " "))
    try:
        await bot.send_message(uid, msg, parse_mode="HTML")
    except:
        pass
    await call.message.edit_text(f"❌ Отклонено. {amt:,} возвращено → {uid}".replace(",", " "))
    await call.answer()


# ── Рефералка ─────────────────────────────────────────────────
@dp.callback_query(F.data == "ref_menu")
async def ref_menu_handler(call: types.CallbackQuery):
    await call.answer()
    uid  = call.from_user.id
    lang = db.get_lang(uid)

    ref_count_res = db.db_query("SELECT COUNT(*) FROM users WHERE referrer_id=%s",
                                (uid,), fetchone=True)
    ref_count = list(ref_count_res.values())[0] if isinstance(ref_count_res, dict) else ref_count_res[0]
    bot_info  = await bot.get_me()
    ref_link  = f"https://t.me/{bot_info.username}?start={uid}"

    if lang == "ru":
        text = (f"🎁 <b>Реферальная программа</b>\n\n"
                f"Получайте <b>5%</b> от каждого пополнения рефералов!\n\n"
                f"👥 Приглашено: <b>{ref_count} чел.</b>\n\n"
                f"🔗 Ваша ссылка:\n<code>{ref_link}</code>")
        btn_back = "⬅️ Назад"
    else:
        text = (f"🎁 <b>Referal dasturi</b>\n\n"
                f"Har bir to'lovdan <b>5%</b> bonus oling!\n\n"
                f"👥 Taklif etilgan: <b>{ref_count} kishi</b>\n\n"
                f"🔗 Havolangiz:\n<code>{ref_link}</code>")
        btn_back = "⬅️ Orqaga"

    builder = InlineKeyboardBuilder()
    builder.row(types.InlineKeyboardButton(text=btn_back, callback_data="main_menu_back"))
    try:
        await call.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode="HTML")
    except:
        pass


# ── Правила ───────────────────────────────────────────────────
@dp.message(Command("rules"))
@dp.callback_query(F.data == "show_rules")
async def show_rules_handler(event: types.Message | types.CallbackQuery):
    uid         = event.from_user.id
    is_callback = isinstance(event, types.CallbackQuery)
    message     = event.message if is_callback else event
    lang        = db.get_lang(uid)

    if lang == 'ru':
        text = ("<b>📜 ПРАВИЛА МАФИИ</b>\n\n"
                "🎭 Командный турнир: 2–10 команд по 4 игрока\n"
                "🎮 Вход бесплатный\n"
                "✨ Премиум роль — гарантия топ-роли\n\n"
                "🌙 <b>Ночь:</b> Все действуют по своей роли\n"
                "☀️ <b>День:</b> Обсуждение в группе\n"
                "🗳 <b>Голосование:</b> Казнят подозреваемого\n\n"
                "🏆 <b>Победа:</b> Последняя выжившая команда")
        btn_back = "⬅️ Назад"
    else:
        text = ("<b>📜 MAFIYA QOIDALARI</b>\n\n"
                "🎭 Jamoa turniri: 2–10 jamoa, 4 kishidan\n"
                "🎮 Kirish bepul\n"
                "✨ Premium rol — top-rol kafolati\n\n"
                "🌙 <b>Kecha:</b> Har biri o'z roliga ko'ra harakat qiladi\n"
                "☀️ <b>Kun:</b> Guruhda muhokama\n"
                "🗳 <b>Ovoz berish:</b> Shubhali osib o'ldiriladi\n\n"
                "🏆 <b>G'alaba:</b> Oxirgi tirik qolgan jamoa")
        btn_back = "⬅️ Orqaga"

    builder = InlineKeyboardBuilder()
    if message.chat.type == "private":
        builder.row(types.InlineKeyboardButton(text=btn_back, callback_data="main_menu_back"))
        kb = builder.as_markup()
    else:
        kb = None

    if is_callback:
        await event.answer()
        try:
            await message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        except:
            await message.answer(text, reply_markup=kb, parse_mode="HTML")
    else:
        await message.answer(text, reply_markup=kb, parse_mode="HTML")


# ── Бот добавлен в группу ─────────────────────────────────────
@dp.message(F.new_chat_members)
async def on_bot_added(message: types.Message):
    bot_obj = await bot.get_me()
    if not any(m.id == bot_obj.id for m in message.new_chat_members):
        return
    try:
        await message.delete()
    except:
        pass
    cid  = message.chat.id
    lang = db.get_group_lang(cid)
    if lang == 'ru':
        text = ("👋 <b>Привет! Я — Мафия бот.</b>\n\n"
                "🎭 Запустить турнир: /grouptur\n\n"
                "⚙️ Назначьте меня <b>Администратором</b> с правом удаления сообщений.")
    else:
        text = ("👋 <b>Salom! Men — Mafiya botiman.</b>\n\n"
                "🎭 Turnirni boshlash: /grouptur\n\n"
                "⚙️ Meni guruhga <b>Admin</b> qiling.")
    await message.answer(text, parse_mode="HTML")


@dp.my_chat_member()
async def on_admin_status(event: types.ChatMemberUpdated):
    bot_user = await bot.get_me()
    if event.new_chat_member.user.id != bot_user.id:
        return
    if event.new_chat_member.status not in ("administrator", "creator"):
        return
    if event.chat.type == "private":
        return
    cid = event.chat.id
    db.db_query("INSERT INTO groups (id,lang) VALUES(%s,'ru') ON CONFLICT(id) DO NOTHING",
                (cid,), commit=True)
    builder = InlineKeyboardBuilder()
    builder.button(text="🇷🇺 Русский",   callback_data=f"setlang_ru_{cid}")
    builder.button(text="🇺🇿 O'zbekcha", callback_data=f"setlang_uz_{cid}")
    builder.adjust(2)
    await bot.send_message(cid,
        "👋 <b>Готов к турнирам!</b>\nВыберите язык / Tilni tanlang:",
        reply_markup=builder.as_markup(), parse_mode="HTML")


@dp.callback_query(F.data.startswith("setlang_"))
async def set_group_lang(call: types.CallbackQuery):
    cid  = call.message.chat.id
    uid  = call.from_user.id
    if not await is_user_admin(cid, uid):
        return await call.answer("❌ Только для админа!", show_alert=True)
    lang_code = call.data.split("_")[1]
    db.db_query(
        "INSERT INTO groups (id,lang) VALUES(%s,%s) ON CONFLICT(id) DO UPDATE SET lang=EXCLUDED.lang",
        (cid, lang_code), commit=True)
    msg = ("✅ Язык: Русский 🇷🇺\n\n🎭 Мафия: /grouptur"
           if lang_code == 'ru'
           else "✅ Til: O'zbek 🇺🇿\n\n🎭 Mafiya: /grouptur")
    await call.message.edit_text(msg, parse_mode="HTML")
    await call.answer("✅")


# ── Запуск ────────────────────────────────────────────────────
async def main():
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s - %(levelname)s - %(message)s")
    db.init_db()
    print("🎭 Мафия бот запущен!")
    await bot.delete_webhook(drop_pending_updates=True)

    from aiogram.types import BotCommand, BotCommandScopeAllGroupChats, BotCommandScopeAllPrivateChats
    group_cmds = [
        BotCommand(command="grouptur",     description="🎭 Запустить турнир Мафии"),
        BotCommand(command="start_mafia",  description="🚀 Начать игру"),
        BotCommand(command="stop_mafia",   description="🛑 Остановить турнир"),
        BotCommand(command="extend_mafia", description="⏰ Продлить набор на 2 мин"),
        BotCommand(command="stat_mafia",   description="📊 Статистика убийств"),
    ]
    private_cmds = [
        BotCommand(command="start", description="🏠 Главное меню"),
        BotCommand(command="rules", description="📖 Правила"),
    ]
    try:
        await bot.set_my_commands(group_cmds,   scope=BotCommandScopeAllGroupChats())
        await bot.set_my_commands(private_cmds, scope=BotCommandScopeAllPrivateChats())
    except Exception as e:
        logging.warning(f"set_my_commands error: {e}")

    await dp.start_polling(bot)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logging.info("Бот остановлен!")
