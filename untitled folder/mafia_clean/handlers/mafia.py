# handlers/mafia.py
# ИСПРАВЛЕНО И УЛУЧШЕНО:
#   1) deduct_balance учитывает bonus_balance (в db.py)
#   2) Уведомление -5000 при вступлении, +5000 при возврате (отмена/мало игроков)
#   3) Команды /start_mafia, /stop_mafia, /extend_mafia — привязаны к группе
#   4) Премиум роль: кнопка после вступления → списание → топ-роль при старте
#   5) Полная логика ночей, голосований, командного чата в ЛС бота
# ── ПАТЧ v2 (исправления багов):
#   FIX-1) Убран дублирующий `if a_action == 'kill'` → исправлен на elif
#   FIX-2) Судья: кнопка отмены голосования больше НЕ видна всем —
#           отправляется только в ЛС самого судьи
#   FIX-3) Комиссар: добавлен счётчик использований (лимит 2 раза за игру)
#   FIX-4) angel_used ALTER TABLE убран из рантайма —
#           теперь колонки создаются в init_db() (см. db.py)

import asyncio
import random
import logging
from aiohttp import ClientOSError, ServerDisconnectedError, ClientConnectorError
from aiogram import Router, Bot, F
from aiogram.types import Message, CallbackQuery, InlineKeyboardButton, ChatPermissions
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

import db
from config import (ADMIN_ID, MAFIA_ENTRY_FEE, MAFIA_TEAM_SIZE,
                    MAFIA_MIN_TEAMS, MAFIA_MAX_TEAMS,
                    MAFIA_PREMIUM_FEE, MAFIA_PREMIUM_ROLES,
                    get_mafia_prize_and_commission,
                    NIGHT_DURATION, DAY_DURATION, VOTE_DURATION)
from handlers.mafia_roles import (TEAM_COLORS, ROLES, distribute_roles,
                         get_role_name, get_role_desc, get_role_side,
                         is_evil_role, EVIL_ROLES,
                         can_mafia_chat, is_immune_to_bombardier)

router = Router()


# ── Утилита: отправка с авто-повтором при сетевых ошибках ────
_NET_ERRORS = (ClientOSError, ServerDisconnectedError, ClientConnectorError, OSError, ConnectionError)

async def safe_send(bot: Bot, chat_id: int, text: str, retries: int = 7, **kwargs):
    last_err = None
    for attempt in range(retries):
        try:
            return await bot.send_message(chat_id, text, **kwargs)
        except _NET_ERRORS as e:
            last_err = e
            delay = min(2 ** attempt, 30)  # 1, 2, 4, 8, 16, 30, 30...
            logging.warning(f"[safe_send] attempt {attempt+1}/{retries} delay={delay}s err={e}")
            await asyncio.sleep(delay)
        except Exception as e:
            raise
    logging.error(f"[safe_send] FAILED all {retries} attempts chat={chat_id}")
    raise last_err


# ── FSM ─────────────────────────────────────────────────────
class MafiaFSM(StatesGroup):
    team_chat    = State()   # пишет в командный чат
    death_note   = State()   # предсмертное письмо


# ── Хранилища ────────────────────────────────────────────────
_reg_msgs: dict   = {}   # tid → {'msg_id': int, 'chat_id': int}
_extend_tasks: dict = {} # tid → asyncio.Task (таймер ожидания набора)




# ── HELPERS ──────────────────────────────────────────────────
def pname(p) -> str:
    return p.get('full_name') or p.get('username') or str(p.get('user_id', '?'))


def _glang(cid: int) -> str:
    return db.get_group_lang(cid)


# ── СООБЩЕНИЕ НАБОРА ─────────────────────────────────────────
def _reg_text_kb(tid: int, lang: str, seconds_left: int = None):
    teams         = db.get_all_teams(tid)
    team_count    = len(teams)
    total_players = sum(db.count_team_members(t['team_id'], tid) for t in teams)

    # ── Таймер ──────────────────────────────────────────────
    if seconds_left is not None:
        timer_str = f" ⏳ <b>{seconds_left}</b> сек." if lang == 'ru' else f" ⏳ <b>{seconds_left}</b> son."
    else:
        timer_str = ""

    # ── Заголовок ────────────────────────────────────────────
    if lang == 'ru':
        text  = f"🎭 <b>МАФИЯ — Набор игроков</b>{timer_str}\n"
        text += f"👥 Всего: <b>{total_players}</b> игроков\n"
        text += "━━━━━━━━━━━━━━━━━━━━\n"
    else:
        text  = f"🎭 <b>MAFIYA — O'yinchilar ro'yxati</b>{timer_str}\n"
        text += f"👥 Jami: <b>{total_players}</b> o'yinchi\n"
        text += "━━━━━━━━━━━━━━━━━━━━\n"

    # ── Список игроков — каждый на своей строке с цветом ─────
    if teams:
        for t in teams:
            members = db.get_team_members(t['team_id'], tid)
            emoji   = t.get('color_emoji', '⚫')
            for m in members:
                name = pname(m)
                text += f'{emoji} <a href="tg://user?id={m["user_id"]}">{name}</a>\n'
        text += "\n"
    else:
        if lang == 'ru':
            text += "\n<i>Нажмите на цвет ниже чтобы вступить!</i>\n"
        else:
            text += "\n<i>Quyidagi rang tugmasini bosib qo'shiling!</i>\n"

    if lang == 'ru':
        text += "\n🎮 <b>Вход бесплатный!</b>"
    else:
        text += "\n🎮 <b>Kirish bepul!</b>"

    # ── Кнопки цветов — показываем счётчик X/4 если есть игроки ──
    teams_map = {t['color_name']: t for t in teams}
    builder   = InlineKeyboardBuilder()

    for color in TEAM_COLORS:
        existing = teams_map.get(color['name'])
        if existing:
            count    = db.count_team_members(existing['team_id'], tid)
            btn_text = f"{color['emoji']} {count}/{MAFIA_TEAM_SIZE}"
        else:
            btn_text = color['emoji']
        builder.button(text=btn_text, callback_data=f"mj:{color['name']}")

    builder.adjust(5)
    builder.row(InlineKeyboardButton(
        text="📖 Правила" if lang == 'ru' else "📖 Qoidalar",
        callback_data="mafia_rules"
    ))
    min_players_to_start = max(MAFIA_MIN_TEAMS * 2, 4)
    if team_count >= MAFIA_MIN_TEAMS and total_players >= min_players_to_start:
        builder.row(InlineKeyboardButton(
            text=f"🚀 Начать игру ({total_players} игр.)" if lang == 'ru' else f"🚀 Boshlash ({total_players} o'y.)",
            callback_data=f"mafia_start:{tid}"
        ))
    builder.row(InlineKeyboardButton(
        text="❌ Отменить набор" if lang == 'ru' else "❌ Bekor qilish",
        callback_data=f"mafia_cancel:{tid}"
    ))
    return text, builder.as_markup()


async def _update_reg_msg(bot: Bot, tid: int, lang: str):
    info = _reg_msgs.get(tid)
    if not info:
        return
    text, kb = _reg_text_kb(tid, lang)
    try:
        await bot.edit_message_text(
            text, chat_id=info['chat_id'],
            message_id=info['msg_id'],
            reply_markup=kb, parse_mode="HTML"
        )
    except Exception:
        pass


# ── ТАЙМЕР НАБОРА — живой секундный отсчёт ───────────────────
REGISTRATION_TIMEOUT = 120

async def _reg_timeout(bot: Bot, cid: int, tid: int, lang: str, duration: int = None):
    total = duration or REGISTRATION_TIMEOUT

    for left in range(total, -1, -1):
        # Редактируем сообщение каждые 5 сек и последние 10 сек — каждую секунду
        if left % 5 == 0 or left <= 10:
            try:
                text, kb = _reg_text_kb(tid, lang, seconds_left=left)
                info = _reg_msgs.get(tid)
                if info:
                    await bot.edit_message_text(
                        text, chat_id=info['chat_id'],
                        message_id=info['msg_id'],
                        reply_markup=kb, parse_mode="HTML"
                    )
            except Exception:
                pass

        if left <= 0:
            break
        await asyncio.sleep(1)

    tournament = db.get_tournament(tid)
    if not tournament or tournament['status'] != 'waiting':
        return

    players = db.get_all_players(tid)
    min_pl  = MAFIA_MIN_TEAMS * 2
    if len(players) < min_pl:
        msg = (f"⏰ <b>Время вышло!</b> Набралось {len(players)} из {min_pl}. Взносы возвращены."
               if lang == 'ru' else
               f"⏰ <b>Vaqt tugadi!</b> {len(players)}/{min_pl} o'yinchi. To'lovlar qaytarildi.")
        await bot.send_message(cid, msg, parse_mode="HTML")
        # Удаляем сообщение набора
        info = _reg_msgs.pop(tid, None)
        if info:
            try:
                await bot.delete_message(info['chat_id'], info['msg_id'])
            except:
                pass
        from handlers.mafia_game import cancel_tournament
        await cancel_tournament(bot, cid, tid, lang, refund=True)

# ── /grouptur — запуск набора ─────────────────────────────────
@router.message(Command("grouptur"))
async def cmd_grouptur(message: Message, bot: Bot):
    cid  = message.chat.id
    uid  = message.from_user.id
    lang = 'ru'

    logging.info(f"[grouptur] cid={cid} uid={uid} chat_type={message.chat.type}")

    try:
        await message.delete()
    except:
        pass

    # В личке — не работает
    if message.chat.type == "private":
        try:
            lang = db.get_lang(uid)
        except:
            pass
        await bot.send_message(uid,
            "❌ Команда /grouptur работает только в группе!" if lang == 'ru'
            else "❌ /grouptur buyrug'i faqat guruhda ishlaydi!")
        return

    # Проверяем права
    if uid != ADMIN_ID:
        try:
            member = await bot.get_chat_member(cid, uid)
            if member.status not in ["creator", "administrator"]:
                return
        except Exception as e:
            logging.warning(f"[grouptur] get_chat_member failed (ignoring): {e}")

    # Берём язык группы
    try:
        db.ensure_group(cid)
        lang = _glang(cid)
    except Exception as e:
        logging.error(f"[grouptur] ensure_group/lang error: {e}")

    # Показываем выбор языка перед стартом
    lang_kb = InlineKeyboardBuilder()
    lang_kb.button(text="🇷🇺 Русский", callback_data=f"grouptur_lang:{cid}:ru")
    lang_kb.button(text="🇺🇿 O'zbek", callback_data=f"grouptur_lang:{cid}:uz")
    lang_kb.adjust(2)
    await bot.send_message(
        cid,
        "🎭 Выберите язык игры / O'yin tilini tanlang:",
        reply_markup=lang_kb.as_markup()
    )


@router.callback_query(F.data.startswith("grouptur_lang:"))
async def grouptur_lang_cb(callback: CallbackQuery, bot: Bot):
    parts = callback.data.split(":")
    cid   = int(parts[1])
    lang  = parts[2]
    uid   = callback.from_user.id

    # Сохраняем язык группы
    db.db_query(
        "INSERT INTO groups (id,lang) VALUES(%s,%s) ON CONFLICT(id) DO UPDATE SET lang=EXCLUDED.lang",
        (cid, lang), commit=True
    )
    try:
        await callback.message.delete()
    except:
        pass
    await callback.answer()
    await _start_grouptur(bot, cid, uid, lang)


async def _start_grouptur(bot: Bot, cid: int, uid: int, lang: str):

    # Проверяем нет ли уже активного турнира
    try:
        existing = db.get_active_tournament(cid)
        if existing:
            tid_old = existing['id']
            if tid_old not in _reg_msgs:
                # Мёртвый турнир (сообщение не отправилось) — удаляем и создаём заново
                db.db_query(
                    "UPDATE mafia_tournament SET status='cancelled' WHERE id=%s",
                    (tid_old,), commit=True
                )
                logging.info(f"[grouptur] Removed dead tournament tid={tid_old}, creating new one")
            else:
                await bot.send_message(cid,
                    "❌ Турнир уже идёт! Используйте /stop_mafia для остановки."
                    if lang == 'ru' else
                    "❌ Turnir allaqachon bor! To'xtatish: /stop_mafia")
                return
    except Exception as e:
        logging.error(f"[grouptur] get_active_tournament error: {e}")
        await bot.send_message(cid, "⚠️ Ошибка БД. Попробуйте позже.")
        return

    # Создаём турнир
    try:
        tid = db.create_tournament(cid)
        if not tid:
            await bot.send_message(cid, "⚠️ Не удалось создать турнир. Попробуйте ещё раз.")
            return
    except Exception as e:
        logging.error(f"[grouptur] create_tournament error: {e}")
        await bot.send_message(cid, f"⚠️ Ошибка создания турнира: {e}")
        return

    # Отправляем сообщение набора — retry с нарастающей паузой
    sent = None
    for _att in range(6):
        try:
            text, kb = _reg_text_kb(tid, lang)
            sent = await bot.send_message(cid, text, reply_markup=kb, parse_mode="HTML")
            logging.info(f"[grouptur] OK tid={tid} msg_id={sent.message_id}")
            break
        except Exception as e:
            delay = min(2 ** _att, 30)
            logging.warning(f"[grouptur] send attempt {_att + 1}/6 failed: {e}, retry in {delay}s")
            await asyncio.sleep(delay)

    if not sent:
        logging.error(f"[grouptur] send FAILED after 6 attempts, aborting tid={tid}")
        db.db_query("UPDATE mafia_tournament SET status='cancelled' WHERE id=%s", (tid,), commit=True)
        return

    _reg_msgs[tid] = {'msg_id': sent.message_id, 'chat_id': cid}
    try:
        await bot.pin_chat_message(cid, sent.message_id, disable_notification=True)
    except Exception as pin_err:
        logging.warning(f"[grouptur] pin failed: {pin_err}")
# Запускаем авто-отмену
    try:
        task = asyncio.create_task(_reg_timeout(bot, cid, tid, lang))
        _extend_tasks[tid] = task
    except Exception as e:
        logging.error(f"[grouptur] create_task error: {e}")
# ── /start_mafia — принудительный старт (если набрано мин. команд) ─
@router.message(Command("start_mafia"))
async def cmd_start_mafia(message: Message, bot: Bot):
    """Принудительно запустить игру (для этой группы)."""
    cid = message.chat.id
    uid = message.from_user.id
    try:
        await message.delete()
    except:
        pass

    if message.chat.type == "private":
        return

    try:
        member = await bot.get_chat_member(cid, uid)
        if uid != ADMIN_ID and member.status not in ["creator", "administrator"]:
            return
    except:
        return

    tournament = db.get_active_tournament(cid)
    if not tournament or tournament['status'] != 'waiting':
        lang = _glang(cid)
        await message.answer("❌ Нет активного набора!" if lang == 'ru' else "❌ Faol ro'yxat yo'q!")
        return

    tid  = tournament['id']
    lang = _glang(cid)
    teams    = db.get_all_teams(tid)
    all_p    = db.get_all_players(tid)
    min_pl   = max(MAFIA_MIN_TEAMS * 2, 4)

    if len(teams) < MAFIA_MIN_TEAMS:
        await message.answer(
            f"❌ Минимум {MAFIA_MIN_TEAMS} команды! Сейчас: {len(teams)}" if lang == 'ru'
            else f"❌ Kamida {MAFIA_MIN_TEAMS} jamoa! Hozir: {len(teams)}"
        )
        return

    if len(all_p) < min_pl:
        await message.answer(
            f"❌ Минимум {min_pl} игрока! Сейчас: {len(all_p)}" if lang == 'ru'
            else f"❌ Kamida {min_pl} o'yinchi! Hozir: {len(all_p)}"
        )
        return

    # Отменяем авто-таймер
    if tid in _extend_tasks:
        _extend_tasks[tid].cancel()
        del _extend_tasks[tid]

    db.update_tournament(tid, status='active', team_count=len(teams))

    # Удаляем сообщение набора
    info = _reg_msgs.pop(tid, None)
    if info:
        try:
            await bot.delete_message(info['chat_id'], info['msg_id'])
        except:
            pass

    await _distribute_roles_and_start(bot, cid, tid, lang)


# ── /stop_mafia — остановить турнир ──────────────────────────
@router.message(Command("stop_mafia"))
async def cmd_stop_mafia(message: Message, bot: Bot):
    """Остановить активный турнир этой группы с возвратом денег (если ещё не началась игра)."""
    cid = message.chat.id
    uid = message.from_user.id
    try:
        await message.delete()
    except:
        pass

    if message.chat.type == "private":
        return

    try:
        member = await bot.get_chat_member(cid, uid)
        if uid != ADMIN_ID and member.status not in ["creator", "administrator"]:
            return
    except:
        return

    tournament = db.get_active_tournament(cid)
    if not tournament:
        lang = _glang(cid)
        await message.answer("❌ Нет активного турнира!" if lang == 'ru' else "❌ Faol turnir yo'q!")
        return

    tid     = tournament['id']
    lang    = _glang(cid)
    in_game = tournament['status'] == 'active'
    refund  = not in_game  # Возврат только если ещё в наборе

    # Отменяем таймер
    if tid in _extend_tasks:
        _extend_tasks[tid].cancel()
        del _extend_tasks[tid]

    from handlers.mafia_game import cancel_tournament
    await cancel_tournament(bot, cid, tid, lang, refund=refund)

    info = _reg_msgs.pop(tid, None)
    if info:
        try:
            await bot.delete_message(info['chat_id'], info['msg_id'])
        except:
            pass


# ── /extend_mafia — продлить время набора на 2 минуты ─────────
@router.message(Command("extend_mafia"))
async def cmd_extend_mafia(message: Message, bot: Bot):
    cid = message.chat.id
    uid = message.from_user.id
    try:
        await message.delete()
    except:
        pass

    if message.chat.type == "private":
        return

    try:
        member = await bot.get_chat_member(cid, uid)
        if uid != ADMIN_ID and member.status not in ["creator", "administrator"]:
            return
    except:
        return

    tournament = db.get_active_tournament(cid)
    if not tournament or tournament['status'] != 'waiting':
        lang = _glang(cid)
        await message.answer("❌ Нет активного набора!" if lang == 'ru' else "❌ Faol ro'yxat yo'q!")
        return

    tid  = tournament['id']
    lang = _glang(cid)

    # Отменяем старый таймер
    if tid in _extend_tasks:
        _extend_tasks[tid].cancel()

    # Новый таймер на 120 сек
    task = asyncio.create_task(_reg_timeout(bot, cid, tid, lang, duration=120))
    _extend_tasks[tid] = task

    try:
        await message.answer(
            "⏰ <b>Набор продлён ещё на 2 минуты!</b>" if lang == 'ru'
            else "⏰ <b>Ro'yxat yana 2 daqiqaga uzaytirildi!</b>",
            parse_mode="HTML"
        )
    except:
        pass

# ── ВСТУПЛЕНИЕ В КОМАНДУ ──────────────────────────────────────
@router.callback_query(F.data.startswith("mj:"))
async def mafia_join_color(callback: CallbackQuery, bot: Bot):
    cid        = callback.message.chat.id
    uid        = callback.from_user.id
    lang       = _glang(cid)
    color_name = callback.data.split(":")[1]

    color_data = next((c for c in TEAM_COLORS if c['name'] == color_name), None)
    if not color_data:
        await callback.answer("❌")
        return

    tournament = db.get_active_tournament(cid)
    if not tournament or tournament['status'] != 'waiting':
        await callback.answer("Набор закрыт" if lang == 'ru' else "Ro'yxat yopiq", show_alert=True)
        return

    tid = tournament['id']



    existing_player = db.get_mafia_player(tid, uid)

    # Ищем или создаём команду нужного цвета
    teams      = db.get_all_teams(tid)
    color_team = next((t for t in teams if t['color_name'] == color_name), None)

    if color_team:
        members_count = db.count_team_members(color_team['team_id'], tid)
        # Если игрок уже в этой команде — просто игнорируем
        if existing_player and existing_player.get('team_id') == color_team['team_id']:
            await callback.answer(
                "✅ Вы уже в этой команде!" if lang == 'ru' else "✅ Siz allaqachon bu jamoadasiz!",
                show_alert=True
            )
            return
        # Команда заполнена и игрок не переходит из неё
        if members_count >= MAFIA_TEAM_SIZE:
            await callback.answer("Команда заполнена!" if lang == 'ru' else "Jamoa to'lgan!", show_alert=True)
            return
        new_team_id = color_team['team_id']
    else:
        if len(teams) >= MAFIA_MAX_TEAMS:
            await callback.answer("Максимум команд!" if lang == 'ru' else "Maksimal jamoalar!", show_alert=True)
            return
        new_team_id = db.create_team(
            tid, cid,
            color_data['ru'], color_data['ru'], color_data['uz'],
            color_data['emoji'], color_data['name'], uid
        )

    if not new_team_id:
        await callback.answer("❌ Ошибка создания команды")
        return

    u_lang = db.get_lang(uid)

    if existing_player:
        old_team_id = existing_player.get('team_id')
        db.join_mafia_team(tid, uid, new_team_id)
        if old_team_id and old_team_id != new_team_id:
            try:
                color_n = color_data['ru'] if u_lang == 'ru' else color_data['uz']
                await bot.send_message(
                    uid,
                    f"🔄 Вы перешли в команду {color_data['emoji']} <b>{color_n}</b>"
                    if u_lang == 'ru' else
                    f"🔄 {color_data['emoji']} <b>{color_n}</b> jamoasiga o'tdingiz",
                    parse_mode="HTML"
                )
            except:
                pass
        await callback.answer(f"🔄 → {color_data['emoji']}")
    else:
        # Вход бесплатный

        db.add_player(tid, uid, callback.from_user.full_name, callback.from_user.username or "")
        db.join_mafia_team(tid, uid, new_team_id)
        await callback.answer(f"✅ {color_data['emoji']}")

    # Обновляем приз — динамически по числу игроков
    all_teams   = db.get_all_teams(tid)
    all_pl      = db.get_all_players(tid)
    player_count = len(all_pl)
    if len(all_teams) >= MAFIA_MIN_TEAMS and player_count > 0:
        db.update_tournament(tid, prize_pool=0, commission=0, team_count=len(all_teams))

    await _update_reg_msg(bot, tid, lang)


# ── ПОКУПКА ПРЕМИУМ РОЛИ ─────────────────────────────────────
@router.callback_query(F.data.startswith("mafia_buy_premium:"))
async def buy_premium_role_cb(callback: CallbackQuery):
    uid = callback.from_user.id
    tid = int(callback.data.split(":")[1])
    lang = db.get_lang(uid)
    fmt_p = f"{MAFIA_PREMIUM_FEE:,}".replace(",", " ")

    player = db.get_mafia_player(tid, uid)
    if not player:
        await callback.answer("❌ Вы не в турнире" if lang == 'ru' else "❌ Siz turnirda emassiz",
                               show_alert=True)
        return

    # Проверяем дубли
    already = db.db_query(
        "SELECT 1 FROM coin_transactions WHERE user_id=%s AND type='mafia_premium' "
        "AND description LIKE %s LIMIT 1",
        (uid, f"%tid:{tid}%"), fetchone=True
    )
    if already:
        await callback.answer("✅ Уже куплено!" if lang == 'ru' else "✅ Allaqachon sotib olingan!",
                               show_alert=True)
        return

    ok = db.deduct_balance(uid, MAFIA_PREMIUM_FEE, 'mafia_premium', f'Премиум роль tid:{tid}')
    if not ok:
        await callback.answer(
            f"❌ Нужно {fmt_p} сум!" if lang == 'ru' else f"❌ {fmt_p} so'm kerak!",
            show_alert=True
        )
        return

    # Помечаем что хочет премиум (роль назначится при старте)
    db.db_query(
        "UPDATE mafia_players SET role='premium_pending' "
        "WHERE tournament_id=%s AND user_id=%s AND (role IS NULL OR role='')",
        (tid, uid), commit=True
    )

    await callback.message.edit_text(
        f"✨ <b>Оплачено!</b> {fmt_p} сум.\n\n"
        f"🎲 При старте игры вы получите одну из топ-ролей!"
        if lang == 'ru' else
        f"✨ <b>To'landi!</b> {fmt_p} so'm.\n\n"
        f"🎲 O'yin boshlanishida top-rollardan biri beriladi!",
        parse_mode="HTML"
    )
    await callback.answer()


# ── ПРАВИЛА ───────────────────────────────────────────────────
@router.callback_query(F.data == "mafia_rules")
async def mafia_rules_cb(callback: CallbackQuery):
    uid  = callback.from_user.id
    if callback.message.chat.type == "private":
        lang = db.get_lang(uid)
    else:
        lang = _glang(callback.message.chat.id)
    fmt_p = f"{MAFIA_PREMIUM_FEE:,}".replace(",", " ")


    if lang == 'ru':
        text = (
            "📖 <b>ПРАВИЛА МАФИИ</b>\n\n"
            f"🎭 Командный турнир: {MAFIA_MIN_TEAMS}–{MAFIA_MAX_TEAMS} команд по {MAFIA_TEAM_SIZE} игрока.\n"
            "🎮 Вход бесплатный!\n\n"
            "🌙 <b>Ночь:</b> Все действуют по своей роли\n"
            "☀️ <b>День:</b> Обсуждение в группе\n"
            "🗳 <b>Голосование:</b> Большинством вешают подозреваемого\n\n"
            "🏆 <b>Победа:</b> Команда, у которой остались живые игроки, "
            "когда все остальные команды выбыли."
        )
    else:
        text = (
            "📖 <b>MAFIYA QOIDALARI</b>\n\n"
            f"🎭 Jamoa turniri: {MAFIA_MIN_TEAMS}–{MAFIA_MAX_TEAMS} jamoa, {MAFIA_TEAM_SIZE} kishidan.\n"
            "🎮 Kirish bepul!\n\n"
            "🌙 <b>Kecha:</b> Har biri o'z roliga ko'ra harakat qiladi\n"
            "☀️ <b>Kun:</b> Guruhda muhokama\n"
            "🗳 <b>Ovoz berish:</b> Ko'pchilik bilan shubhali osib o'ldiriladi\n\n"
            "🏆 <b>G'alaba:</b> Boshqa barcha jamoalar chiqqanda tirik qolgan jamoa g'olib."
        )

    builder = InlineKeyboardBuilder()
    builder.button(text="⬅️ Назад" if lang == 'ru' else "⬅️ Orqaga", callback_data="mafia_rules_back")
    try:
        await callback.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode="HTML")
    except:
        await callback.message.answer(text, reply_markup=builder.as_markup(), parse_mode="HTML")
    await callback.answer()

@router.callback_query(F.data == "mafia_rules_back")
async def mafia_rules_back_cb(callback: CallbackQuery):
    await callback.answer()
    if callback.message.chat.type == "private":
        # Перенаправляем в полное меню мафии
        # Просто вызываем mafia_menu напрямую
        uid  = callback.from_user.id
        lang = db.get_lang(uid)
        if lang == 'ru':
            text = (
                "🎭 <b>МАФИЯ — Командный турнир</b>\n\n"
                "🎮 Вход бесплатный!\n"
                f"👥 Команды: {MAFIA_MIN_TEAMS}–{MAFIA_MAX_TEAMS}, по {MAFIA_TEAM_SIZE} игрока\n\n"
                "🎮 Игра проходит в группе."
            )
        else:
            text = (
                "🎭 <b>MAFIYA — Jamoa turniri</b>\n\n"
                "🎮 Kirish bepul!\n"
                f"👥 Jamoalar: {MAFIA_MIN_TEAMS}–{MAFIA_MAX_TEAMS}, {MAFIA_TEAM_SIZE} kishidan\n\n"
                "🎮 O'yin guruhda o'tkaziladi."
            )
        builder = InlineKeyboardBuilder()
        if lang == 'ru':
            builder.row(InlineKeyboardButton(text="📖 Правила мафии", callback_data="mafia_rules"))
            builder.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="main_menu_back"))
        else:
            builder.row(InlineKeyboardButton(text="📖 Mafiya qoidalari", callback_data="mafia_rules"))
            builder.row(InlineKeyboardButton(text="⬅️ Orqaga", callback_data="main_menu_back"))
        try:
            await callback.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode="HTML")
        except:
            await callback.message.answer(text, reply_markup=builder.as_markup(), parse_mode="HTML")

# ── СТАРТ ИГРЫ (кнопка) ───────────────────────────────────────
@router.callback_query(F.data.startswith("mafia_start:"))
async def mafia_start_cb(callback: CallbackQuery, bot: Bot):
    cid = callback.message.chat.id
    uid = callback.from_user.id

    try:
        member = await bot.get_chat_member(cid, uid)
        if uid != ADMIN_ID and member.status not in ["creator", "administrator"]:
            await callback.answer("❌ Только для администратора!", show_alert=True)
            return
    except:
        pass

    tid = int(callback.data.split(":")[1])
    tournament = db.get_tournament(tid)
    if not tournament or tournament['status'] != 'waiting':
        await callback.answer("❌")
        return

    lang  = _glang(cid)
    teams = db.get_all_teams(tid)
    all_p = db.get_all_players(tid)
    team_count   = len(teams)
    player_count = len(all_p)
    min_players  = max(MAFIA_MIN_TEAMS * 2, 4)

    if team_count < MAFIA_MIN_TEAMS:
        msg = (f"❌ Нужно минимум {MAFIA_MIN_TEAMS} команды! Сейчас: {team_count}" if lang == 'ru'
               else f"❌ Kamida {MAFIA_MIN_TEAMS} jamoa kerak! Hozir: {team_count}")
        await callback.answer(msg, show_alert=True)
        return

    if player_count < min_players:
        msg = (f"❌ Нужно минимум {min_players} игрока! Сейчас: {player_count}" if lang == 'ru'
               else f"❌ Kamida {min_players} o'yinchi kerak! Hozir: {player_count}")
        await callback.answer(msg, show_alert=True)
        return

    # Отменяем авто-таймер
    if tid in _extend_tasks:
        _extend_tasks[tid].cancel()
        del _extend_tasks[tid]

    db.update_tournament(tid, status='active', team_count=len(teams))

    try:
        await callback.message.delete()
    except:
        pass
    _reg_msgs.pop(tid, None)
    await callback.answer()
    await _distribute_roles_and_start(bot, cid, tid, lang)


# ── РАЗДАЧА РОЛЕЙ ─────────────────────────────────────────────
async def _distribute_roles_and_start(bot: Bot, cid: int, tid: int, lang: str):
    all_players = db.get_all_players(tid)
    count       = len(all_players)

    # ── Проверка мин/макс числа игроков ────────────────────
    total_min = MAFIA_MIN_TEAMS * 2          # минимум 2 игрока на команду
    total_max = MAFIA_MAX_TEAMS * MAFIA_TEAM_SIZE  # абсолютный максимум

    if count < total_min:
        msg = (f"❌ Недостаточно игроков! Минимум {total_min}, сейчас {count}. Взносы возвращены."
               if lang == 'ru' else
               f"❌ O'yinchilar yetarli emas! Kamida {total_min}, hozir {count}. To'lovlar qaytarildi.")
        await bot.send_message(cid, msg, parse_mode="HTML")
        from handlers.mafia_game import cancel_tournament
        await cancel_tournament(bot, cid, tid, lang, refund=True)
        return

    premium_count = 0
    regular_count = count
    roles = distribute_roles(regular_count) if regular_count > 0 else []

    # Список игроков пронумерованный
    players_list = "\n".join(
        f"  {i+1}. <a href=\"tg://user?id={p['user_id']}\">{pname(p)}</a>"
        for i, p in enumerate(all_players)
    )
    start_text = (
        f"<b>МАФИЯ — Игра началась.</b>\n"
        f"Игроков: <b>{count}</b>\n\n"
        f"Участники:\n{players_list}\n\n"
        f"Роли отправлены в личные сообщения.\n"
        f"<i>Ночь 1 начинается...</i>"
        if lang == 'ru' else
        f"<b>MAFIYA — O'yin boshlandi.</b>\n"
        f"O'yinchilar: <b>{count}</b>\n\n"
        f"Ishtirokchilar:\n{players_list}\n\n"
        f"Rollar shaxsiy xabarlarga yuborildi.\n"
        f"<i>1-kecha boshlanmoqda...</i>"
    )
    await safe_send(bot, cid, start_text, parse_mode="HTML")

    # Блокируем сообщения в группе на время игры
    try:
        await bot.set_chat_permissions(
            cid,
            ChatPermissions(can_send_messages=False)
        )
    except Exception as e:
        logging.warning(f"[lock_chat] {e}")

    # ── Шаг 1: Назначаем ВСЕ роли сразу ────────────────────
    role_idx           = 0
    assigned_roles     = {}   # uid → role_key

    for player in all_players:
        uid = player['user_id']
        role_key = roles[role_idx]
        role_idx += 1
        db.set_player_role(tid, uid, role_key)
        assigned_roles[uid] = role_key

    # ── Шаг 2: Рассылаем уведомления когда все роли известны ─
    for player in all_players:
        uid      = player['user_id']
        u_lang   = db.get_lang(uid)
        role_key = assigned_roles[uid]
        role_n   = get_role_name(role_key, u_lang)
        role_d   = get_role_desc(role_key, u_lang)

        # Простое сообщение: роль + описание + команда
        if u_lang == 'ru':
            text = f"Твоя роль — <b>{role_n}</b>\n\n<i>{role_d}</i>"
        else:
            text = f"Sening roling — <b>{role_n}</b>\n\n<i>{role_d}</i>"

        # Команда игрока
        player_team = next((t for t in db.get_all_teams(tid) if t['team_id'] == player['team_id']), None)
        if player_team:
            team_members = db.get_team_members(player_team['team_id'], tid)
            color_emoji  = player_team.get('color_emoji', '🟡')
            color_name   = player_team.get('color_ru' if u_lang == 'ru' else 'color_uz', '?')
            lines = []
            for tm in team_members:
                tm_uid   = tm['user_id']
                tm_role  = assigned_roles.get(tm_uid, '')
                tm_rname = get_role_name(tm_role, u_lang)
                marker   = "▶ " if tm_uid == uid else "  "
                lines.append(f"{marker}<a href=\"tg://user?id={tm_uid}\">{pname(tm)}</a> — {tm_rname}")
            team_header = (f"\n\nКоманда {color_emoji} {color_name}:"
                          if u_lang == 'ru' else
                          f"\n\nJamoa {color_emoji} {color_name}:")
            text += team_header + "\n" + "\n".join(lines)

        b = InlineKeyboardBuilder()
        b.row(InlineKeyboardButton(
            text="🔁 Напомнить роль" if u_lang == 'ru' else "🔁 Rolni eslatish",
            callback_data=f"mafia_abilities:{role_key}"
        ))

        try:
            await safe_send(bot, uid, text, reply_markup=b.as_markup(), parse_mode="HTML")
            await asyncio.sleep(0.05)
        except Exception as e:
            logging.warning(f"[roles] Cannot send role to uid={uid}: {e}")

    # ── Открываем командные чаты ────────────────────────────
    await _open_team_chats(bot, tid, lang)
    await asyncio.sleep(5)
    await _start_night(bot, cid, tid, 1, lang)


# ── КОМАНДНЫЙ ЧАТ В ЛС ──────────────────────────────────────
async def _open_team_chats(bot: Bot, tid: int, lang: str):
    teams = db.get_all_teams(tid)
    for team in teams:
        team_id     = team['team_id']
        members     = db.get_team_members(team_id, tid)
        color_emoji = team['color_emoji']
        color_ru    = team['color_ru']
        color_uz    = team['color_uz']

        for m in members:
            uid    = m['user_id']
            u_lang = db.get_lang(uid)
            color  = color_ru if u_lang == 'ru' else color_uz

            members_list = "\n".join(f"  • <a href=\"tg://user?id={x['user_id']}\">{pname(x)}</a>" for x in members)
            if u_lang == 'ru':
                text = (
                    f"Командный чат {color_emoji} {color}.\n\n"
                    f"Состав команды:\n{members_list}\n\n"
                    f"Сообщения приходят анонимно всем участникам."
                )
            else:
                text = (
                    f"Jamoa chati {color_emoji} {color}.\n\n"
                    f"Jamoa tarkibi:\n{members_list}\n\n"
                    f"Xabarlar barcha a'zolarga anonim boradi."
                )

            try:
                await bot.send_message(uid, text, parse_mode="HTML")
            except:
                pass


@router.callback_query(F.data.startswith("team_chat_write:"))
async def team_chat_write_cb(callback: CallbackQuery, state: FSMContext):
    uid  = callback.from_user.id
    lang = db.get_lang(uid)
    parts   = callback.data.split(":")
    tid     = int(parts[1])
    team_id = int(parts[2])

    player = db.get_mafia_player(tid, uid)
    if not player or not player.get('is_alive'):
        await callback.answer("❌ Вы выбыли!" if lang == 'ru' else "❌ Siz chiqdingiz!", show_alert=True)
        return

    await state.update_data(tc_tid=tid, tc_team_id=team_id)
    await state.set_state(MafiaFSM.team_chat)
    await callback.message.answer(
        "💬 Напишите сообщение (до 300 символов). Придёт команде анонимно:"
        if lang == 'ru' else
        "💬 Xabar yozing (300 belgigacha). Jamoaga anonim boradi:"
    )
    await callback.answer()


@router.message(MafiaFSM.team_chat)
async def team_chat_msg(message: Message, state: FSMContext, bot: Bot):
    uid  = message.from_user.id
    lang = db.get_lang(uid)
    data = await state.get_data()
    await state.clear()

    tid     = data.get('tc_tid')
    team_id = data.get('tc_team_id')
    text    = (message.text or "")[:300]

    members = db.get_team_members(team_id, tid)
    team    = db.get_team(team_id)
    emoji   = team['color_emoji'] if team else "🟡"
    color   = (team['color_ru'] if lang == 'ru' else team['color_uz']) if team else "?"

    msg_out  = f"💬 {emoji} <b>{color}:</b>\n<i>{text}</i>"
    sent_cnt = 0
    for m in members:
        if m['user_id'] == uid:
            continue
        try:
            await bot.send_message(m['user_id'], msg_out, parse_mode="HTML")
            sent_cnt += 1
        except:
            pass

    await message.answer(
        f"✅ Отправлено {sent_cnt} участникам." if lang == 'ru' else f"✅ {sent_cnt} a'zoga yuborildi."
    )

    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(
        text="💬 Ещё сообщение" if lang == 'ru' else "💬 Yana xabar",
        callback_data=f"team_chat_write:{tid}:{team_id}"
    ))
    await message.answer(
        "📩 Хотите написать ещё?" if lang == 'ru' else "📩 Yana yozmoqchimisiz?",
        reply_markup=b.as_markup()
    )


# ── ПРЕДСМЕРТНОЕ ПИСЬМО ───────────────────────────────────────
@router.callback_query(F.data.startswith("mdeathnote:"))
async def death_note_prompt(callback: CallbackQuery, state: FSMContext):
    # Оставлено для совместимости, но кнопка больше не используется
    await callback.answer()


@router.message(MafiaFSM.death_note)
async def death_note_msg(message: Message, state: FSMContext, bot: Bot):
    uid  = message.from_user.id
    lang = db.get_lang(uid)
    data = await state.get_data()
    tid  = data.get('dn_tid')
    cid  = data.get('dn_cid')
    await _save_and_publish_death_note(message, bot, uid, lang, tid, cid, state)


async def _save_and_publish_death_note(message: Message, bot: Bot,
                                        uid: int, lang: str,
                                        tid: int, cid: int, state=None):
    """Сохраняет и публикует предсмертное письмо в группу."""
    note = (message.text or "")[:200]
    db.db_query(
        "UPDATE mafia_players SET death_note=%s WHERE tournament_id=%s AND user_id=%s",
        (note, tid, uid), commit=True
    )
    if state:
        await state.clear()
    await message.answer(
        "✅ Ваше последнее слово опубликовано в группе!" if lang == 'ru'
        else "✅ Oxirgi so'zingiz guruhda e'lon qilindi!"
    )
    if cid and tid:
        player = db.get_mafia_player(tid, uid)
        name   = (player.get('full_name') or player.get('username') or str(uid)) if player else str(uid)
        try:
            letter_text = (
                f"📜 <b>Последние слова {name}:</b>\n<i>«{note}»</i>"
                if lang == 'ru' else
                f"📜 <b>{name}ning so\'nggi so\'zlari:</b>\n<i>«{note}»</i>"
            )
            await bot.send_message(cid, letter_text, parse_mode="HTML")
        except Exception as e:
            logging.warning(f"[death_note] Cannot send to group: {e}")


@router.message(F.chat.type == "private")
async def catch_dead_player_message(message: Message, bot: Bot, state: FSMContext):
    """
    Перехватывает любое сообщение мёртвого игрока в ЛС бота.
    Если у него стоит death_note='__pending__' — публикует как последнее слово.
    """
    uid = message.from_user.id

    # Не перехватываем если уже в другом FSM состоянии
    current_state = await state.get_state()
    if current_state and current_state != MafiaFSM.death_note:
        return

    # Ищем активный турнир где этот игрок мёртв и ждёт письма
    row = db.db_query(
        """SELECT mp.tournament_id, mt.group_id
           FROM mafia_players mp
           JOIN mafia_tournament mt ON mt.id = mp.tournament_id
           WHERE mp.user_id = %s
             AND mp.is_alive = FALSE
             AND mp.death_note = '__pending__'
             AND mt.status = 'active'
           ORDER BY mp.tournament_id DESC
           LIMIT 1""",
        (uid,), fetchone=True
    )
    if not row:
        return

    tid = row['tournament_id']
    cid = row['group_id']
    lang = db.get_lang(uid)
    await _save_and_publish_death_note(message, bot, uid, lang, tid, cid, state=None)


# ── НОЧЬ ─────────────────────────────────────────────────────
async def _start_night(bot: Bot, cid: int, tid: int, round_num: int, lang: str):
    db.update_tournament(tid, round=round_num, phase='night')
    db.reset_night_done(tid)
    # Сбрасываем angel_used каждую ночь (ангел может действовать каждый раунд)
    try:
        db.db_query(
            "UPDATE mafia_players SET angel_used=FALSE WHERE tournament_id=%s",
            (tid,), commit=True
        )
    except Exception as e:
        logging.warning(f"[reset_angel_used] {e}")

    alive = db.get_all_alive_players(tid)

    # GIF — ночной город
    NIGHT_GIF = "https://media.giphy.com/media/26BRuo6sLetdllPAQ/giphy.gif"
    try:
        await bot.send_animation(cid, NIGHT_GIF)
        await asyncio.sleep(0.5)
    except:
        pass

    # Красивый список живых с нумерацией
    alive_lines = "\n".join(
        f'{i+1}. <a href="tg://user?id={p["user_id"]}">{pname(p)}</a>'
        for i, p in enumerate(alive)
    )
    n_evil = sum(1 for p in alive if is_evil_role(p.get('role','')))
    n_good = sum(1 for p in alive if not is_evil_role(p.get('role','')) and get_role_side(p.get('role','')) != 'neutral')
    n_neutral = len(alive) - n_evil - n_good

    if lang == 'ru':
        role_summary = f"😇 Мирных: {n_good}   😈 Злых: {n_evil}"
        if n_neutral: role_summary += f"   👤 Нейтр: {n_neutral}"
        text = (
            f"🌙 <b>НОЧЬ {round_num}</b>\n"
            f"━━━━━━━━━━━━━━━\n"
            f"Tirik o'yinchilar ({len(alive)}):\n{alive_lines}\n\n"
            f"{role_summary}\n"
            f"━━━━━━━━━━━━━━━\n"
            f"Bot shaxsiy xabarida harakat qiling.\n"
            f"⏳ <b>{NIGHT_DURATION}</b> sek."
        )
    else:
        role_summary = f"😇 Tinch aholilar: {n_good}   😈 Mafiya: {n_evil}"
        if n_neutral: role_summary += f"   👤 Neytral: {n_neutral}"
        text = (
            f"🌙 <b>TUN {round_num}</b>\n"
            f"━━━━━━━━━━━━━━━\n"
            f"Tirik o'yinchilar ({len(alive)}):\n{alive_lines}\n\n"
            f"{role_summary}\n"
            f"━━━━━━━━━━━━━━━\n"
            f"Bot shaxsiy xabarida harakat qiling.\n"
            f"⏳ <b>{NIGHT_DURATION}</b> sek."
        )
    sent = None
    try:
        sent = await bot.send_message(cid, text, parse_mode="HTML")
    except:
        pass

    for player in alive:
        uid      = player['user_id']
        role_key = player.get('role', '')
        if not role_key:
            continue
        asyncio.create_task(_send_night_action(bot, tid, uid, role_key, round_num, alive))

    asyncio.create_task(_night_timer(bot, cid, tid, round_num, lang, sent.message_id if sent else None))


# Роли с несколькими действиями на выбор
_MULTI_ACTIONS = {
    # role_key → [(action, label_ru, label_uz), ...]
    'commissioner': [('kill',  '🔫 Убить',      '🔫 O\'ldirish'),
                      ('check', '🔍 Проверить',  '🔍 Tekshirish')],
    'don':          [('kill',  '🔫 Убить',      '🔫 O\'ldirish')],
    'boss':         [('kill',  '🔫 Убить',      '🔫 O\'ldirish'),
                      ('check', '🔍 Проверить',  '🔍 Tekshirish')],
    'mafia':        [('kill',  '🔫 Убить',      '🔫 O\'ldirish')],
    'doctor':       [('heal',  '💉 Вылечить',   '💉 Davolash')],
    'angel':        [('angel', '🕊 Защитить/Воскресить',   '🕊 Himoya/Tiriltirish')],
    'ninja':        [('ninja_kill', '🌑 Убить скрытно', '🌑 Yashirin o\'ldirish')],
    'maniac':       [('kill',  '🪚 Убить',      '🪚 O\'ldirish')],
    'bodyguard':    [('guard', '🛡 Охранять',   '🛡 Qo\'riqlash')],
    'blocker':      [('block', '⛔ Заблокировать', '⛔ Bloklash')],
    'witch':        [('curse', '🧿 Проклясть',  '🧿 La\'natlash')],
    'priest':       [('bless', '📿 Благословить', '📿 Barakot bering')],
    'seer':         [('see',   '🔮 Узнать сторону', '🔮 Tomoni bilish')],
    'spy':          [('spy',   '🕶 Следить',    '🕶 Kuzatish')],
    'bum':          [('eavesdrop', '🏚 Узнать роль', '🏚 Rolini bilish')],
    'taxi':         [('swap',  '🚕 Поменять цели', '🚕 Nishonlarni almashtirish')],
    'shadow':       [('copy',  '🫥 Скопировать', '🫥 Nusxalash')],
    'lawyer':       [('protect_check', '⚖️ Защитить от проверки', '⚖️ Tekshirishdan himoya')],
    'saboteur':     [('sabotage', '🔩 Сломать', '🔩 Buzish')],
    'detective':    [('detect', '🕵️ Активные', '🕵️ Faollar')],
    'tracker':      [('track', '👣 Перемещения', '👣 Ko\'chishlar')],
    'oracle':       [('oracle', '🌟 Предсказать', '🌟 Bashorat')],
    'hunter':       [('shoot', '🏹 Стрелять',   '🏹 Otish')],
    'disguiser':    [('disguise', '🎭 Замаскироваться', '🎭 Niqob kiyish')],
    'bombardier':   [],  # пассивная — реагирует на атаку
}

def _is_role_actionable(role_key: str) -> bool:
    """Проверяет, есть ли у роли ночное действие (включая роли только в _MULTI_ACTIONS)."""
    role_cfg = ROLES.get(role_key, {})
    if role_cfg.get('passive'):
        return False
    if role_cfg.get('action'):
        return True
    # Роли типа don/mafia/boss — action=None в ROLES, но есть в _MULTI_ACTIONS
    return bool(_MULTI_ACTIONS.get(role_key))


def _build_player_list_kb(others, tid, round_num, action, lang):
    """Строит клавиатуру со списком игроков для данного действия."""
    b = InlineKeyboardBuilder()
    for p in others:
        b.button(text=pname(p), callback_data=f"mnight:{tid}:{round_num}:{action}:{p['user_id']}")
    b.adjust(1)
    b.row(InlineKeyboardButton(
        text="◀️ Назад" if lang == 'ru' else "◀️ Orqaga",
        callback_data=f"mnight_menu:{tid}:{round_num}"
    ))
    return b.as_markup()

def _build_action_menu_kb(role_key, tid, round_num, lang):
    """Строит меню выбора действия."""
    actions = _MULTI_ACTIONS.get(role_key, [])
    b = InlineKeyboardBuilder()
    for action, label_ru, label_uz in actions:
        label = label_ru if lang == 'ru' else label_uz
        b.button(text=label, callback_data=f"mnight_act:{tid}:{round_num}:{role_key}:{action}")
    b.adjust(1)
    b.row(InlineKeyboardButton(
        text="⏭ Пропустить" if lang == 'ru' else "⏭ O'tkazib yuborish",
        callback_data=f"mnight:{tid}:{round_num}:skip:0"
    ))
    return b.as_markup()

async def _send_night_action(bot: Bot, tid: int, uid: int, role_key: str,
                              round_num: int, alive: list):
    lang        = db.get_lang(uid)
    role_config = ROLES.get(role_key, {})
    action      = role_config.get('action')
    passive     = role_config.get('passive')
    role_n      = get_role_name(role_key, lang)

    if action is None and passive:
        return  # пассивная роль — ничего не отправляем

    # Бомбардир — нет активного действия, но не пассивная
    if role_key == 'bombardier':
        try:
            await bot.send_message(
                uid,
                f"Ночь. Ты — <b>{role_n}</b>.\n\nТы пассивно защищён: если кто-то нападёт на тебя — он погибнет." if lang == 'ru'
                else f"Kecha. Siz — <b>{role_n}</b>.\n\nSiz passiv himoyalanasiz: kimdir sizga hujum qilsa — u halok bo'ladi.",
                parse_mode="HTML"
            )
        except:
            pass
        return

    # Fix 3: Проверяем _MULTI_ACTIONS раньше — роли типа Don имеют action=None в ROLES,
    # но есть в _MULTI_ACTIONS. Используем multi-action если есть.
    multi = _MULTI_ACTIONS.get(role_key, [])
    if action is None and not multi:
        return

    others = [p for p in alive if p['user_id'] != uid]

    # Доктор может вылечить себя 1 раз за игру
    if role_key == 'doctor' and action == 'heal':
        player_row = db.get_mafia_player(tid, uid)
        doctor_self_used = player_row.get('doctor_self_used', False) if player_row else True
        if not doctor_self_used:
            self_entry = next((p for p in alive if p['user_id'] == uid), None)
            if self_entry:
                others = [self_entry] + others  # себя первым

    if not others and action not in ('detect', 'track', 'oracle') and not multi:
        return

    # (multi уже определено выше)

    # Роли с несколькими действиями (комиссар: убить + проверить) — показываем меню
    if len(multi) > 1:
        if lang == 'ru':
            hdr = f"Ночь. Ты — <b>{role_n}</b>.\n\nВыберите действие:"
        else:
            hdr = f"Kecha. Siz — <b>{role_n}</b>.\n\nHarakatni tanlang:"
        try:
            await bot.send_message(
                uid, hdr,
                reply_markup=_build_action_menu_kb(role_key, tid, round_num, lang),
                parse_mode="HTML"
            )
        except:
            pass
        return

    # Если роль имеет 1 действие в _MULTI_ACTIONS но action=None в ROLES (напр. don) — используем multi
    if action is None and len(multi) == 1:
        action = multi[0][0]  # первое действие из multi

    # Роли с одним действием — сразу список игроков
    if action in ('detect', 'track', 'oracle'):
        b = InlineKeyboardBuilder()
        b.button(
            text="Использовать" if lang == 'ru' else "Ishlatish",
            callback_data=f"mnight:{tid}:{round_num}:{action}:0"
        )
        b.row(InlineKeyboardButton(
            text="⏭ Пропустить" if lang == 'ru' else "⏭ O'tkazib yuborish",
            callback_data=f"mnight:{tid}:{round_num}:skip:0"
        ))
        kb = b.as_markup()
        player_lines = ""
    elif action == 'angel':
        # Ангел видит И живых (защита) И мёртвых (воскрешение)
        all_players_list = db.get_all_players(tid) if hasattr(db, 'get_all_players') else alive
        dead_players = [p for p in all_players_list if not p.get('is_alive') and p['user_id'] != uid]
        b = InlineKeyboardBuilder()
        alive_label = "— 🟢 Живые —" if lang == 'ru' else "— 🟢 Tiriklar —"
        dead_label = "— 💀 Мёртвые (воскрешение) —" if lang == 'ru' else "— 💀 O'liklar (tiriltirish) —"
        if others:
            b.button(text=alive_label, callback_data=f"mnight:{tid}:{round_num}:skip:0")
            for p in others:
                b.button(text=pname(p), callback_data=f"mnight:{tid}:{round_num}:angel:{p['user_id']}")
        if dead_players:
            b.button(text=dead_label, callback_data=f"mnight:{tid}:{round_num}:skip:0")
            for p in dead_players:
                b.button(text=f"💀 {pname(p)}", callback_data=f"mnight:{tid}:{round_num}:angel:{p['user_id']}")
        b.adjust(1)
        b.row(InlineKeyboardButton(
            text="⏭ Пропустить" if lang == 'ru' else "⏭ O'tkazib yuborish",
            callback_data=f"mnight:{tid}:{round_num}:skip:0"
        ))
        kb = b.as_markup()
        player_lines = ""
    elif action == 'swap':
        kb = _build_player_list_kb(others, tid, round_num, 'swap1', lang)
        player_lines = "\n" + "\n".join(f"  {pname(p)}" for p in others)
    else:
        kb = _build_player_list_kb(others, tid, round_num, action, lang)
        player_lines = "\n" + "\n".join(f"  {pname(p)}" for p in others)

    action_labels_ru = {
        'kill': "Кого убить?", 'ninja_kill': "Кого убить скрытно?",
        'heal': "Кого вылечить?", 'check': "Кого проверить?",
        'block': "Кого заблокировать?", 'guard': "Кого охранять?",
        'shoot': "В кого стрелять?", 'bless': "Кого благословить?",
        'curse': "Кого проклясть?", 'disguise': "Под кого замаскироваться?",
        'angel': "Кого защитить/воскресить?", 'see': "Чью сторону узнать?",
        'spy': "За кем следить?", 'eavesdrop': "Чью роль узнать?",
        'swap': "Выберите первую цель:", 'copy': "Чью способность скопировать?",
        'protect_check': "Кого защитить от проверки?",
        'sabotage': "Чью способность сломать?",
        'detect': "Посмотреть кто действовал?",
        'track': "Посмотреть перемещения?", 'oracle': "Получить подсказку?",
    }
    action_labels_uz = {
        'kill': "Kimni o'ldirish?", 'ninja_kill': "Kimni yashirin o'ldirish?",
        'heal': "Kimni davolash?", 'check': "Kimni tekshirish?",
        'block': "Kimni bloklash?", 'guard': "Kimni qo'riqlash?",
        'shoot': "Kimga otish?", 'bless': "Kimni barakotlash?",
        'curse': "Kimni la'natlash?", 'disguise': "Kimga o'xshash?",
        'angel': "Kimni himoya/tiriltirish?", 'see': "Kimning tomonini bilish?",
        'spy': "Kimni kuzatish?", 'eavesdrop': "Kimning rolini bilish?",
        'swap': "Birinchi nishonni tanlang:", 'copy': "Kimning qobiliyatini nusxalash?",
        'protect_check': "Kimni tekshirishdan himoya?",
        'sabotage': "Kimning qobiliyatini buzish?",
        'detect': "Kim harakat qildi?",
        'track': "Ko'chishlarni ko'rish?", 'oracle': "Maslahat olish?",
    }

    prompt = (action_labels_ru if lang == 'ru' else action_labels_uz).get(action, "Выберите игрока:")

    if lang == 'ru':
        text = f"Ночь. Ты — <b>{role_n}</b>.\n\n{prompt}"
    else:
        text = f"Kecha. Siz — <b>{role_n}</b>.\n\n{prompt}"

    try:
        await bot.send_message(uid, text, reply_markup=kb, parse_mode="HTML")
    except:
        pass



# ── МЕНЮ ДЕЙСТВИЙ — выбор действия роли ─────────────────────
@router.callback_query(F.data.startswith("mnight_act:"))
async def night_action_menu_cb(callback: CallbackQuery, bot: Bot):
    """Игрок выбрал действие (убить/проверить) — показываем список игроков."""
    uid    = callback.from_user.id
    parts  = callback.data.split(":")
    tid    = int(parts[1])
    round_n = int(parts[2])
    role_key = parts[3]
    action   = parts[4]
    lang     = db.get_lang(uid)

    player = db.get_mafia_player(tid, uid)
    if not player or not player.get('is_alive'):
        await callback.answer("❌")
        return
    if player.get('night_done'):
        await callback.answer("✅ Уже сделано" if lang == 'ru' else "✅ Bajarildi", show_alert=True)
        return

    alive  = db.get_all_alive_players(tid)
    others = [p for p in alive if p['user_id'] != uid]
    role_n = get_role_name(role_key, lang)

    if action == 'swap':
        kb = _build_player_list_kb(others, tid, round_n, 'swap1', lang)
    else:
        kb = _build_player_list_kb(others, tid, round_n, action, lang)

    player_lines = "\n" + "\n".join(f"  {pname(p)}" for p in others)

    action_lbl_ru = {
        'kill': "Кого убить?", 'ninja_kill': "Кого убить скрытно?",
        'heal': "Кого вылечить?", 'check': "Кого проверить?",
        'block': "Кого заблокировать?", 'guard': "Кого охранять?",
        'shoot': "В кого стрелять?", 'bless': "Кого благословить?",
        'curse': "Кого проклясть?", 'disguise': "Под кого замаскироваться?",
        'angel': "Кого защитить/воскресить?", 'see': "Чью сторону узнать?",
        'spy': "За кем следить?", 'eavesdrop': "Чью роль узнать?",
        'swap': "Выберите первую цель:", 'copy': "Чью способность скопировать?",
        'protect_check': "Кого защитить от проверки?",
        'sabotage': "Чью способность сломать?",
    }
    action_lbl_uz = {
        'kill': "Kimni o'ldirish?", 'ninja_kill': "Kimni yashirin o'ldirish?",
        'heal': "Kimni davolash?", 'check': "Kimni tekshirish?",
        'block': "Kimni bloklash?", 'guard': "Kimni qo'riqlash?",
        'shoot': "Kimga otish?", 'bless': "Kimni barakotlash?",
        'curse': "Kimni la'natlash?", 'disguise': "Kimga o'xshash?",
        'angel': "Kimni himoya/tiriltirish?", 'see': "Kimning tomonini bilish?",
        'spy': "Kimni kuzatish?", 'eavesdrop': "Kimning rolini bilish?",
        'swap': "Birinchi nishonni tanlang:", 'copy': "Kimning qobiliyatini nusxalash?",
        'protect_check': "Kimni tekshirishdan himoya?",
        'sabotage': "Kimning qobiliyatini buzish?",
    }
    prompt = (action_lbl_ru if lang == 'ru' else action_lbl_uz).get(action, "Выберите игрока:" if lang == 'ru' else "O'yinchini tanlang:")

    if lang == 'ru':
        text = f"Ты — <b>{role_n}</b>.\n\n{prompt}"
    else:
        text = f"Siz — <b>{role_n}</b>.\n\n{prompt}"

    try:
        await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except:
        pass
    await callback.answer()


# ── ВОЗВРАТ В МЕНЮ ДЕЙСТВИЙ ────────────────────────────────
@router.callback_query(F.data.startswith("mnight_menu:"))
async def night_menu_back_cb(callback: CallbackQuery, bot: Bot):
    """Кнопка Назад — возвращает в меню выбора действия."""
    uid    = callback.from_user.id
    parts  = callback.data.split(":")
    tid    = int(parts[1])
    round_n = int(parts[2])
    lang   = db.get_lang(uid)

    player = db.get_mafia_player(tid, uid)
    if not player or not player.get('is_alive'):
        await callback.answer("❌")
        return

    role_key = player.get('role', '')
    role_n   = get_role_name(role_key, lang)

    if lang == 'ru':
        hdr = f"Ночь. Ты — <b>{role_n}</b>.\n\nВыберите действие:"
    else:
        hdr = f"Kecha. Siz — <b>{role_n}</b>.\n\nHarakatni tanlang:"

    try:
        await callback.message.edit_text(
            hdr,
            reply_markup=_build_action_menu_kb(role_key, tid, round_n, lang),
            parse_mode="HTML"
        )
    except:
        pass
    await callback.answer()

@router.callback_query(F.data.startswith("mnight:"))
async def night_action_cb(callback: CallbackQuery, bot: Bot):
    uid     = callback.from_user.id
    parts   = callback.data.split(":")
    tid     = int(parts[1])
    round_n = int(parts[2])
    action  = parts[3]
    target  = int(parts[4]) if parts[4] != '0' else 0
    lang    = db.get_lang(uid)

    player = db.get_mafia_player(tid, uid)
    if not player or not player.get('is_alive'):
        await callback.answer("❌")
        return

    if player.get('night_done'):
        await callback.answer("✅ Уже сделано" if lang == 'ru' else "✅ Bajarildi", show_alert=True)
        return

    # ── Комиссар: лимит 2 проверки за игру ──────────────────
    if action == 'check':
        uses_done = db.db_query(
            "SELECT COUNT(*) as cnt FROM mafia_night_actions "
            "WHERE tournament_id=%s AND user_id=%s AND action='check' AND processed=TRUE",
            (tid, uid), fetchone=True
        )
        used_count = uses_done['cnt'] if uses_done else 0
        if used_count >= 2:
            await callback.answer(
                "🔍 Лимит проверок исчерпан (2/2)!" if lang == 'ru'
                else "🔍 Tekshirish limiti tugadi (2/2)!",
                show_alert=True
            )
            return

    if action == 'swap1':
        await callback.answer(
            "1️⃣ Выбрано. Выберите вторую цель." if lang == 'ru'
            else "1️⃣ Tanlandi. Ikkinchi nishonni tanlang."
        )
        alive  = db.get_all_alive_players(tid)
        others = [p for p in alive if p['user_id'] != uid and p['user_id'] != target]
        b = InlineKeyboardBuilder()
        for p in others:
            b.button(text=pname(p), callback_data=f"mnight:{tid}:{round_n}:swap2:{target}_{p['user_id']}")
        b.adjust(2)
        try:
            await callback.message.edit_reply_markup(reply_markup=b.as_markup())
        except:
            pass
        return

    # ── Тень: shadow_<action> — сохраняем как реальное действие ──
    if action.startswith('shadow_'):
        real_action = action[7:]  # убираем префикс 'shadow_'
        db.save_night_action(tid, uid, real_action, target, round_n)
        ok_text = "Выбор принят. Ожидайте окончания ночи." if lang == 'ru' else "Tanlov qabul qilindi. Kecha tugashini kuting."
        try:
            await callback.message.edit_text(ok_text, parse_mode="HTML")
        except:
            pass
        await callback.answer(ok_text)
        # Проверяем завершение ночи
        alive = db.get_all_alive_players(tid)
        actionable = [p for p in alive if _is_role_actionable(p.get('role', ''))]
        done = [p for p in actionable if p.get('night_done')]
        if len(done) >= len(actionable) and actionable:
            tournament = db.get_tournament(tid)
            if tournament and tournament.get('phase') == 'night' and tournament.get('round') == round_n:
                cid = tournament['group_id']
                glang = _glang(cid)
                await _process_night(bot, cid, tid, round_n, glang)
        return

    if action == 'swap2':
        db.save_night_action(tid, uid, 'swap', target, round_n)
    elif action != 'skip':
        db.save_night_action(tid, uid, action, target, round_n)
        # Уведомить игрока в ЛС о выборе
        try:
            target_p = db.get_mafia_player(tid, target) if target else None
            if target_p:
                tname = pname(target_p)
                await callback.bot.send_message(
                    uid,
                    f"✅ Вы выбрали: <b>{tname}</b>. Ожидайте окончания ночи."
                    if lang == 'ru' else
                    f"✅ Siz tanladingiz: <b>{tname}</b>. Kecha tugashini kuting.",
                    parse_mode="HTML"
                )
        except:
            pass
        # Театральное сообщение в группу о том что роль выбрала цель
        try:
            tournament_g = db.get_tournament(tid)
            group_cid = tournament_g['group_id'] if tournament_g else None
            if group_cid:
                player_row = db.get_mafia_player(tid, uid)
                role_key_g = player_row.get('role', '') if player_row else ''
                glang_g = _glang(group_cid)
                role_n_g = get_role_name(role_key_g, glang_g)
                target_pg = db.get_mafia_player(tid, target) if target else None
                tname_g = pname(target_pg) if target_pg else "?"

                # Театральные фразы по роли и действию — с именем игрока
                NIGHT_ROLE_PHRASES_RU = {
                    'kill':        ["{name} вышел на охоту тёмной ночью... 🌑", "{name} выбрал жертву 🔪"],
                    'ninja_kill':  ["{name} растворился в темноте... 🌑", "{name} бесшумно движется к цели 🥷"],
                    'heal':        ["{name} вышел на ночное дежурство 💉", "{name} спешит на вызов 🏥"],
                    'angel':       ["{name} расправил крылья... 🕊", "{name} летит к избранному 🕊"],
                    'check':       ["{name} вышел искать улики 🔍", "{name} изучает подозреваемого 🔎"],
                    'guard':       ["{name} заступил на пост охраны 🛡", "{name} охраняет подопечного 🛡"],
                    'block':       ["{name} расставил ловушку ⛔", "{name} не пропустит никого ⛔"],
                    'curse':       ["{name} зажёг тёмную свечу 🧿", "{name} готовит проклятие..."],
                    'bless':       ["{name} читает молитву 📿", "{name} благословляет избранного"],
                    'see':         ["{name} смотрит в хрустальный шар 🔮", "{name} узнаёт тайну..."],
                    'spy':         ["{name} взял бинокль 🕶", "{name} следит за подозреваемым"],
                    'eavesdrop':   ["{name} подслушивает у двери 🏚", "{name} разузнаёт секреты..."],
                    'shoot':       ["{name} взял пистолет 🔫", "{name} прицеливается в темноте..."],
                    'swap':        ["{name} меняет адреса 🚕", "{name} путает маршруты 🚕"],
                    'copy':        ["{name} изучает чужой образ 🫥", "{name} принимает чужой облик..."],
                    'protect_check': ["{name} прикрывает союзника ⚖️", "{name} выставляет защиту"],
                    'sabotage':    ["{name} готовит диверсию 🔩", "{name} планирует вредительство..."],
                    'detect':      ["{name} включил слежку 🕵️", "{name} анализирует обстановку..."],
                    'track':       ["{name} пустил собак по следу 👣", "{name} отслеживает передвижения..."],
                    'oracle':      ["{name} входит в транс 🌟", "{name} видит будущее..."],
                    'disguise':    ["{name} надевает маску 🎭", "{name} меняет личность..."],
                }
                NIGHT_ROLE_PHRASES_UZ = {
                    'kill':        ["{name} kimnikigadir ichkilik butila olish uchun ketdi... 🌑", "{name} qurbonini tanladi 🔪"],
                    'ninja_kill':  ["{name} zulmatga singib ketdi... 🥷", "{name} jim qadam bosmoqda 🌑"],
                    'heal':        ["{name} tungi navbatchilikga ketdi 💉", "{name} chaqiruvga shoshmoqda 🏥"],
                    'angel':       ["{name} qanotlarini yoydi... 🕊", "{name} tanlagan tomonga uchdi 🕊"],
                    'check':       ["{name} yovuzlarni qidirishga ketdi 🔍", "{name} shubhalilarni tekshirmoqda 🔎"],
                    'guard':       ["{name} postkа turdi 🛡", "{name} himoya qilmoqda 🛡"],
                    'block':       ["{name} to'siq qo'ydi ⛔", "{name} yo'lni blokladi ⛔"],
                    'curse':       ["{name} qora shamni yoqdi 🧿", "{name} la'nat tayyorlamoqda..."],
                    'bless':       ["{name} duo o'qimoqda 📿", "{name} barakot bermoqda"],
                    'see':         ["{name} billur sharni ko'rdi 🔮", "{name} sirni bilib olmoqda..."],
                    'spy':         ["{name} durbin oldi 🕶", "{name} kuzatuv olib bormoqda"],
                    'eavesdrop':   ["{name} eshik tagida tingladi 🏚", "{name} sirlarni bilib olmoqda..."],
                    'shoot':       ["{name} qurol oldi 🔫", "{name} nishonga oldi..."],
                    'swap':        ["{name} manzillarni almashtirdi 🚕", "{name} yo'nalishlarni chalkashtirdi 🚕"],
                    'copy':        ["{name} boshqa qiyofani o'rganmoqda 🫥", "{name} boshqa ko'rinish qabul qildi..."],
                    'protect_check': ["{name} himoya qo'ydi ⚖️", "{name} qalqon o'rnatdi"],
                    'sabotage':    ["{name} diversiya tayyorladi 🔩", "{name} zarar yetkazmoqchi..."],
                    'detect':      ["{name} kuzatuvni yoqdi 🕵️", "{name} vaziyatni tahlil qilmoqda..."],
                    'track':       ["{name} iz topmoqda 👣", "{name} harakatlarni kuzatmoqda..."],
                    'oracle':      ["{name} transga kirdi 🌟", "{name} kelajakni ko'rmoqda..."],
                    'disguise':    ["{name} niqob kiydi 🎭", "{name} shaxsini o'zgartirdi..."],
                    'angel':       ["{name} qandaydir mehmoni bor ekan... 🕊", "{name} qanotlarini yoydi 🕊"],
                }
                # Специальные фразы для определённых ролей
                ROLE_SPECIFIC_UZ = {
                    'doctor':      "{name} tungi navbatchilikga ketdi...",
                    'commissioner': "{name} katani yovuzlarni qidirishga ketdi...",
                    'mashuqa':     "{name}ning qandaydir mehmoni bor ekan...",
                    'bodyguard':   "{name} kimnidir qo'riqlashga ketdi...",
                    'don':         "{name} navbatdagi o'ljasini tanladi...",
                    'mafia':       "{name} ov qilishga chiqdi...",
                    'ninja':       "{name} tunning qorong'isiga singib ketdi...",
                    'seer':        "{name} shamollar tundagi mish-mishlarni butun shaharga yetkazmoqda...",
                }
                ROLE_SPECIFIC_RU = {
                    'doctor':      "{name} вышел на ночное дежурство...",
                    'commissioner': "{name} вышел искать злодеев...",
                    'mashuqa':     "У {name} неожиданный гость ночью...",
                    'bodyguard':   "{name} вышел охранять...",
                    'don':         "{name} выбрал следующую жертву...",
                    'mafia':       "{name} вышел на охоту...",
                    'ninja':       "{name} растворился в ночи...",
                    'seer':        "Шамолы ночи разносят слухи по городу...",
                }

                # Use role name for night announcements (not player name) - True Mafia style
                # {name} in phrases now = role name (anonymous)
                phrase_name = role_n_g  # show role, not player
                specific = (ROLE_SPECIFIC_UZ if glang_g != 'ru' else ROLE_SPECIFIC_RU).get(role_key_g)
                if specific:
                    phrase = specific.format(name=phrase_name, role=role_n_g)
                else:
                    phrases = (NIGHT_ROLE_PHRASES_RU if glang_g == 'ru' else NIGHT_ROLE_PHRASES_UZ).get(action, [])
                    if phrases:
                        phrase = random.choice(phrases).format(name=phrase_name, role=role_n_g)
                    else:
                        phrase = None
                if phrase:
                    await bot.send_message(group_cid, phrase, parse_mode="HTML")
        except Exception as e:
            logging.warning(f"[group_action_announce] {e}")
    else:
        # Пропуск — помечаем как выполнил
        db.db_query("UPDATE mafia_players SET night_done=TRUE WHERE tournament_id=%s AND user_id=%s",
                    (tid, uid), commit=True)

    ok_text = "Выбор принят. Ожидайте окончания ночи." if lang == 'ru' else "Tanlov qabul qilindi. Kecha tugashini kuting."
    try:
        await callback.message.edit_text(ok_text, parse_mode="HTML")
    except:
        pass
    await callback.answer(ok_text)

    # Проверяем: все ли живые сделали ход?
    alive = db.get_all_alive_players(tid)
    actionable = [p for p in alive if _is_role_actionable(p.get('role', ''))]

    done = [p for p in actionable if p.get('night_done')]
    if len(done) >= len(actionable) and actionable:
        # Все сделали — досрочно обрабатываем ночь
        tournament = db.get_tournament(tid)
        if tournament and tournament.get('phase') == 'night' and tournament.get('round') == round_n:
            cid = tournament['group_id']
            glang = _glang(cid)
            await _process_night(bot, cid, tid, round_n, glang)


async def _night_timer(bot: Bot, cid: int, tid: int, round_num: int, lang: str, msg_id: int = None):
    """Ночной таймер 60 сек. Обновляет сообщение каждые 10 сек."""
    total = NIGHT_DURATION
    step  = 5   # update every 5 seconds for smoother countdown
    for i in range(1, total // step + 1):
        await asyncio.sleep(step)

        tournament = db.get_tournament(tid)
        if not tournament or tournament.get('phase') != 'night' or tournament.get('round') != round_num:
            return  # ночь уже закончилась досрочно

        left = total - i * step
        if left < 0:
            left = 0

        # Update timer in group message every 5 seconds
        if msg_id and left >= 0:
            alive = db.get_all_alive_players(tid)
            done  = sum(1 for p in alive if p.get('night_done'))
            actionable = sum(
                1 for p in alive
                if _is_role_actionable(p.get('role', ''))
                and p.get('role') != 'bombardier'
            )
            prog = f" ({done}/{actionable})" if actionable else ""
            try:
                if lang == 'ru':
                    upd = f"🌙 <b>НОЧЬ {round_num}</b>{prog}\nДействуйте в личных сообщениях бота.\n⏳ <b>{left}</b> сек."
                else:
                    upd = f"🌙 <b>TUN {round_num}</b>{prog}\nBot shaxsiy xabarida harakat qiling.\n⏳ <b>{left}</b> sek."
                await bot.edit_message_text(upd, chat_id=cid, message_id=msg_id, parse_mode="HTML")
            except:
                pass

    tournament = db.get_tournament(tid)
    if not tournament or tournament.get('phase') != 'night' or tournament.get('round') != round_num:
        return
    await _process_night(bot, cid, tid, round_num, lang)


async def _process_night(bot: Bot, cid: int, tid: int, round_num: int, lang: str):
    """Обрабатываем все ночные действия — ВСЕ РОЛИ."""
    tournament = db.get_tournament(tid)
    if not tournament or tournament.get('phase') != 'night':
        return

    db.update_tournament(tid, phase='processing')

    # ── Задача 2: убиваем бездействующих 2+ ночи ────────────────
    from handlers.mafia_game import check_inactive_players
    await check_inactive_players(bot, cid, tid, round_num, lang)

    actions     = db.get_night_actions(tid, round_num)
    alive       = db.get_all_alive_players(tid)
    alive_ids   = {p['user_id'] for p in alive}
    players_map = {p['user_id']: p for p in db.get_all_players(tid)}

    # ── Сначала собираем блоки ───────────────────────────────
    block_targets = set()  # полная блокировка (mashuqa/mafia_blocker)
    sabotage_targets = set()  # только ломает способность, но действие проходит
    for act in actions:
        if act['user_id'] in alive_ids and act.get('target_uid'):
            if act['action'] == 'block':
                block_targets.add(act['target_uid'])
            elif act['action'] == 'sabotage':
                sabotage_targets.add(act['target_uid'])

    # ── Собираем все действия (с учётом блока) ───────────────
    kill_targets    = {}  # victim → killer
    ninja_kills     = {}  # victim → killer
    heal_targets    = set()
    protected_check = set()
    guard_map       = {}  # guardian → target
    swap_targets    = {}  # swapper → (t1, t2)
    curse_map       = {}  # cursed → fallen_angel
    bless_targets   = set()
    shoot_map       = {}  # bob → target
    spy_map         = {}  # spy → target
    eavesdrop_map   = {}  # bum → target
    see_map         = {}  # seer → target
    angel_map       = {}  # angel → target

    for act in actions:
        a_uid    = act['user_id']
        a_action = act['action']
        a_target = act.get('target_uid', 0)

        # ── Павший Ангел: отложенное проклятие — срабатывает даже если автор мёртв ──
        if a_action == 'fa_curse' and a_target:
            target_p = players_map.get(a_target)
            if target_p and a_target in alive_ids and a_target not in bless_targets:
                kill_targets[a_target] = a_uid
                try:
                    t_lang = db.get_lang(a_target)
                    await bot.send_message(
                        a_target,
                        "☠️ <b>Проклятие Павшего Ангела настигло вас!</b>"
                        if t_lang == 'ru' else
                        "☠️ <b>Tushgan Farishta la'nati sizni tutdi!</b>",
                        parse_mode="HTML"
                    )
                except:
                    pass
            continue

        if a_uid not in alive_ids:
            continue
        if a_uid in block_targets:
            continue
        # Саботёр: ломает активное действие (kill/heal/check), но разведка проходит
        if a_uid in sabotage_targets and a_action in ('kill', 'ninja_kill', 'heal', 'shoot', 'guard', 'angel'):
            continue
        # Павший Ангел: маскировка — сохраняем в БД его "видимую" роль
        if a_action == 'disguise' and a_target:
            # a_target здесь = uid игрока чью роль копируем для маскировки
            target_p = players_map.get(a_target)
            masked_role = target_p.get('role', '') if target_p else ''
            if masked_role:
                db.db_query(
                    "UPDATE mafia_players SET disguise_role=%s "
                    "WHERE tournament_id=%s AND user_id=%s",
                    (masked_role, tid, a_uid), commit=True
                )
            try:
                fa_lang = db.get_lang(a_uid)
                rname = get_role_name(masked_role, fa_lang)
                await bot.send_message(
                    a_uid,
                    f"🎭 Этой ночью вы притворяетесь: <b>{rname}</b>\n"
                    f"Разведчики увидят вас именно так."
                    if fa_lang == 'ru' else
                    f"🎭 Bu kecha siz ko'rinasiz: <b>{rname}</b>\n"
                    f"Razvedkachilar sizni shunday ko'radi.",
                    parse_mode="HTML"
                )
            except:
                pass
            continue

        if a_action == 'kill' and a_target:
            kill_targets[a_target] = a_uid
        elif a_action == 'ninja_kill' and a_target:
            ninja_kills[a_target] = a_uid
        elif a_action == 'heal' and a_target:
            heal_targets.add(a_target)
            # Если доктор лечит себя — ставим флаг (1 раз за игру)
            if a_target == a_uid:
                try:
                    db.db_query(
                        "UPDATE mafia_players SET doctor_self_used=TRUE WHERE tournament_id=%s AND user_id=%s",
                        (tid, a_uid), commit=True
                    )
                except:
                    pass
        elif a_action == 'protect_check' and a_target:
            protected_check.add(a_target)
        elif a_action == 'guard' and a_target:
            guard_map[a_uid] = a_target
        elif a_action == 'curse' and a_target:
            curse_map[a_target] = a_uid
        elif a_action == 'bless' and a_target:
            bless_targets.add(a_target)
        elif a_action == 'shoot' and a_target:
            shoot_map[a_uid] = a_target
        elif a_action == 'spy' and a_target:
            spy_map[a_uid] = a_target
        elif a_action == 'eavesdrop' and a_target:
            eavesdrop_map[a_uid] = a_target
        elif a_action == 'see' and a_target:
            see_map[a_uid] = a_target
        elif a_action == 'angel' and a_target:
            angel_map[a_uid] = a_target
        elif a_action == 'swap' and a_target:
            parts = str(a_target).split('_')
            if len(parts) == 2:
                try:
                    swap_targets[a_uid] = (int(parts[0]), int(parts[1]))
                except:
                    pass
        elif a_action == 'copy' and a_target:
            target_p = players_map.get(a_target)
            copy_role = target_p.get('role', '') if target_p else ''
            copy_action = ROLES.get(copy_role, {}).get('action')
            sh_lang = db.get_lang(a_uid)
            role_n = get_role_name(copy_role, sh_lang)
            tournament_round = round_num

            if copy_action and copy_action not in ('detect', 'track', 'oracle'):
                # Сохраняем в БД что тень имеет скопированную роль на этот раунд
                db.db_query(
                    "UPDATE mafia_players SET disguise_role=%s WHERE tournament_id=%s AND user_id=%s",
                    (copy_role, tid, a_uid), commit=True
                )
                # Показываем кнопки скопированной роли
                others_for_copy = [p for p in alive if p['user_id'] != a_uid]
                if others_for_copy:
                    action_labels_ru = {
                        'kill': "Кого убить?", 'ninja_kill': "Кого убить скрытно?",
                        'heal': "Кого вылечить?", 'check': "Кого проверить?",
                        'block': "Кого заблокировать?", 'guard': "Кого охранять?",
                        'shoot': "В кого стрелять?", 'bless': "Кого благословить?",
                        'angel': "Кого защитить?", 'see': "Чью сторону узнать?",
                        'spy': "За кем следить?", 'eavesdrop': "Чью роль узнать?",
                        'protect_check': "Кого защитить от проверки?",
                        'sabotage': "Чью способность сломать?",
                        'swap': "Выберите первую цель:",
                    }
                    action_labels_uz = {
                        'kill': "Kimni o'ldirish?", 'ninja_kill': "Kimni yashirin o'ldirish?",
                        'heal': "Kimni davolash?", 'check': "Kimni tekshirish?",
                        'block': "Kimni bloklash?", 'guard': "Kimni qo'riqlash?",
                        'shoot': "Kimga otish?", 'bless': "Kimni barakotlash?",
                        'angel': "Kimni himoya qilish?", 'see': "Kimning tomonini bilish?",
                        'spy': "Kimni kuzatish?", 'eavesdrop': "Kimning rolini bilish?",
                        'protect_check': "Kimni tekshirishdan himoya?",
                        'sabotage': "Kimning qobiliyatini buzish?",
                        'swap': "Birinchi nishonni tanlang:",
                    }
                    prompt = (action_labels_ru if sh_lang == 'ru' else action_labels_uz).get(
                        copy_action, "Выберите цель:" if sh_lang == 'ru' else "Nishon tanlang:"
                    )
                    kb = _build_player_list_kb(others_for_copy, tid, tournament_round,
                                               f"shadow_{copy_action}", sh_lang)
                    try:
                        await bot.send_message(
                            a_uid,
                            (f"👤 Вы скопировали роль <b>{role_n}</b>.\n"
                             f"Действуете как {role_n} — на 1 раунд!\n\n{prompt}"
                             if sh_lang == 'ru' else
                             f"👤 Siz <b>{role_n}</b> rolini nusxaladingiz.\n"
                             f"{role_n} sifatida harakat qilasiz — 1 raundga!\n\n{prompt}"),
                            reply_markup=kb,
                            parse_mode="HTML"
                        )
                    except:
                        pass
                else:
                    try:
                        await bot.send_message(
                            a_uid,
                            f"👤 Роль скопирована: <b>{role_n}</b>. Нет целей для действия."
                            if sh_lang == 'ru' else
                            f"👤 Rol nusxalandi: <b>{role_n}</b>. Nishon yo'q.",
                            parse_mode="HTML"
                        )
                    except:
                        pass
            else:
                # Пассивная роль или нет действия
                try:
                    await bot.send_message(
                        a_uid,
                        f"👤 Вы скопировали роль <b>{role_n}</b>. Эта роль пассивна — эффект применён автоматически."
                        if sh_lang == 'ru' else
                        f"👤 Siz <b>{role_n}</b> rolini nusxaladingiz. Bu passiv rol — effekt avtomatik qo'llandi.",
                        parse_mode="HTML"
                    )
                except:
                    pass

    # ── ТАКСИСТ: меняет цели убийц ───────────────────────────
    for swapper_uid, (t1, t2) in swap_targets.items():
        for victim, killer in list(kill_targets.items()):
            if victim == t1:
                kill_targets.pop(t1)
                kill_targets[t2] = killer
                break
            elif victim == t2:
                kill_targets.pop(t2)
                kill_targets[t1] = killer
                break
        taxi_lang = db.get_lang(swapper_uid)
        p1 = players_map.get(t1)
        p2 = players_map.get(t2)
        n1 = pname(p1) if p1 else str(t1)
        n2 = pname(p2) if p2 else str(t2)
        try:
            await bot.send_message(
                swapper_uid,
                f"🚕 Вы поменяли цели: <b>{n1}</b> ↔ <b>{n2}</b>"
                if taxi_lang == 'ru' else
                f"🚕 Nishonlarni almashtirgansiz: <b>{n1}</b> ↔ <b>{n2}</b>",
                parse_mode="HTML"
            )
        except:
            pass

    # ── Итоговые убийства ────────────────────────────────────
    all_kills_map   = {**kill_targets, **ninja_kills}
    all_kills       = set(all_kills_map.keys())
    final_kills     = all_kills - heal_targets
    final_kills_map = {v: all_kills_map[v] for v in final_kills}

    # ── АНГЕЛ: спасает / воскрешает ─────────────────────────
    for angel_uid, target_uid in angel_map.items():
        angel_p = players_map.get(angel_uid)
        if not angel_p:
            continue
        # Берём актуальное значение angel_used из БД, а не из кэша
        angel_db = db.get_mafia_player(tid, angel_uid)
        if not angel_db or angel_db.get('angel_used'):
            continue
        target_p = players_map.get(target_uid)
        if not target_p:
            continue
        # Помечаем использование
        try:
            db.db_query(
                "UPDATE mafia_players SET angel_used=TRUE WHERE tournament_id=%s AND user_id=%s",
                (tid, angel_uid), commit=True
            )
        except Exception as e:
            logging.warning(f"[angel] angel_used update error: {e}")
        a_lang = db.get_lang(angel_uid)
        tname  = pname(target_p)

        if target_uid in final_kills:
            # Спасает от убийства этой ночью
            final_kills.discard(target_uid)
            final_kills_map.pop(target_uid, None)
            try:
                await bot.send_message(
                    angel_uid,
                    f"👼 Вы спасли <b>{tname}</b> от смерти!"
                    if a_lang == 'ru' else
                    f"👼 <b>{tname}</b>ni o'limdan qutqardingiz!",
                    parse_mode="HTML"
                )
            except:
                pass
        else:
            # Воскрешение — берём АКТУАЛЬНЫЙ статус из БД (не из кэша!)
            target_db = db.get_mafia_player(tid, target_uid)
            if target_db and not target_db.get('is_alive') and round_num <= 4:
                db.db_query(
                    "UPDATE mafia_players SET is_alive=TRUE, death_note=NULL WHERE tournament_id=%s AND user_id=%s",
                    (tid, target_uid), commit=True
                )
                t_lang = db.get_lang(target_uid)
                try:
                    await bot.send_message(
                        target_uid,
                        "👼 <b>Ангел воскресил вас!</b> Вы снова в игре."
                        if t_lang == 'ru' else
                        "👼 <b>Farishta sizni tiriltirdi!</b> Yana o'yindasiz.",
                        parse_mode="HTML"
                    )
                    await bot.send_message(
                        angel_uid,
                        f"👼 Вы воскресили <b>{tname}</b>!"
                        if a_lang == 'ru' else
                        f"👼 <b>{tname}</b>ni tiriltirdingiz!",
                        parse_mode="HTML"
                    )
                    await bot.send_message(
                        cid,
                        f"👼 <b>Чудо!</b> Ангел вернул <b>{tname}</b> к жизни!"
                        if lang == 'ru' else
                        f"👼 <b>Mo'jiza!</b> Farishta <b>{tname}</b>ni qaytardi!",
                        parse_mode="HTML"
                    )
                except:
                    pass
            else:
                # Цель жива и не под атакой — уведомляем ангела
                try:
                    await bot.send_message(
                        angel_uid,
                        f"👼 <b>{tname}</b> жив — защита не потребовалась."
                        if a_lang == 'ru' else
                        f"👼 <b>{tname}</b> tirik — himoya kerak emas edi.",
                        parse_mode="HTML"
                    )
                except:
                    pass

    # ── ТЕЛОХРАНИТЕЛЬ: умирает вместо защищаемого ───────────
    for guardian_uid, target_uid in guard_map.items():
        if target_uid in final_kills:
            guardian_p = players_map.get(guardian_uid)
            if guardian_p and guardian_p.get('is_alive'):
                final_kills.discard(target_uid)
                final_kills_map.pop(target_uid, None)
                final_kills.add(guardian_uid)
                final_kills_map[guardian_uid] = all_kills_map.get(target_uid, 0)
                g_lang = db.get_lang(guardian_uid)
                t_lang = db.get_lang(target_uid)
                tname  = pname(players_map.get(target_uid, {}))
                try:
                    await bot.send_message(
                        guardian_uid,
                        f"🛡 Вы погибли защищая <b>{tname}</b>. Честь вам!"
                        if g_lang == 'ru' else
                        f"🛡 <b>{tname}</b>ni himoya qilib halok bo'ldingiz!",
                        parse_mode="HTML"
                    )
                    await bot.send_message(
                        target_uid,
                        "🛡 Телохранитель погиб вместо вас!"
                        if t_lang == 'ru' else
                        "🛡 Qo'riqchi siz o'rniga halok bo'ldi!",
                        parse_mode="HTML"
                    )
                except:
                    pass

    # ── БОБ: убивает злых, сам умирает если мирный ──────────
    for bob_uid, target_uid in shoot_map.items():
        if bob_uid in block_targets:
            continue
        target_p  = players_map.get(target_uid)
        bob_lang  = db.get_lang(bob_uid)
        if not target_p:
            continue
        tname = pname(target_p)
        if is_evil_role(target_p.get('role', '')):
            final_kills.add(target_uid)
            final_kills_map[target_uid] = bob_uid
            try:
                await bot.send_message(
                    bob_uid,
                    f"🔫 Попал! <b>{tname}</b> — злодей. Цель поражена."
                    if bob_lang == 'ru' else
                    f"🔫 Tegdi! <b>{tname}</b> — yovuz.",
                    parse_mode="HTML"
                )
            except:
                pass
        else:
            final_kills.add(bob_uid)
            final_kills_map[bob_uid] = 0
            try:
                await bot.send_message(
                    bob_uid,
                    f"🔫 <b>{tname}</b> оказался мирным — вы застрелились от стыда."
                    if bob_lang == 'ru' else
                    f"🔫 <b>{tname}</b> tinch edi — uyatdan o'zingizni otdingiz.",
                    parse_mode="HTML"
                )
            except:
                pass

    # ── Бомбардир: все кто пришёл УБИВАТЬ/БЛОКИРОВАТЬ — умирают ─
    # Сам бомбардир НЕ умирает. Ангелы иммунны.
    BOMB_TRIGGER_ACTIONS = {'kill', 'ninja_kill', 'block', 'sabotage'}
    for bomb in [p for p in alive if p.get('role') == 'bombardier']:
        bomb_uid  = bomb['user_id']
        bomb_name = pname(bomb)
        # Убираем бомбардира из цели убийства (он не умирает от атаки)
        final_kills.discard(bomb_uid)
        final_kills_map.pop(bomb_uid, None)
        # Собираем кто пришёл с агрессивным действием
        attackers_to_bomb = [
            act['user_id'] for act in actions
            if act.get('target_uid') == bomb_uid
            and act['action'] in BOMB_TRIGGER_ACTIONS
            and act['user_id'] in alive_ids
            and not is_immune_to_bombardier(players_map.get(act['user_id'], {}).get('role', ''))
        ]
        if attackers_to_bomb:
            # Атакующие умирают
            for attacker in attackers_to_bomb:
                final_kills.add(attacker)
                final_kills_map[attacker] = bomb_uid
                try:
                    a_lang = db.get_lang(attacker)
                    await bot.send_message(
                        attacker,
                        f"💣 Вы пришли к Бомбардиру <b>{bomb_name}</b> — взрыв! Вы погибли."
                        if a_lang == 'ru' else
                        f"💣 Bombardir <b>{bomb_name}</b>ga keldingiz — portlash! Halok bo'ldingiz.",
                        parse_mode="HTML"
                    )
                except:
                    pass
            # Уведомляем Бомбардира
            try:
                b_lang = db.get_lang(bomb_uid)
                attacker_count = len(attackers_to_bomb)
                await bot.send_message(
                    bomb_uid,
                    f"💣 К вам пришли с плохими намерениями — взрыв! Погибло {attacker_count} чел. Вы живы."
                    if b_lang == 'ru' else
                    f"💣 Sizga yomon niyat bilan kelishdi — portlash! {attacker_count} kishi halok bo'ldi. Siz tirik.",
                    parse_mode="HTML"
                )
            except:
                pass
    # ── Параноик: убивает проверяющего ──────────────────────
    for act in actions:
        if act['action'] == 'check':
            target_p = players_map.get(act.get('target_uid', 0))
            if target_p and target_p.get('role') == 'paranoid':
                final_kills.add(act['user_id'])
                final_kills_map[act['user_id']] = act.get('target_uid', 0)

    # ── Кто пришёл к каждому игроку этой ночью ──────────────
    visitors_map: dict = {}  # target_uid → [role_key, ...]
    for act in actions:
        a_uid   = act['user_id']
        a_action = act.get('action','')
        a_target = act.get('target_uid', 0)
        if a_target and a_action not in ('skip', 'detect', 'track', 'oracle'):
            visitors_map.setdefault(a_target, []).append(
                players_map.get(a_uid, {}).get('role', '')
            )

    # ── Применяем убийства ───────────────────────────────────
    dead_tonight = []
    for uid in list(final_kills):
        p = players_map.get(uid)
        if p and p.get('is_alive'):
            db.kill_mafia_player(tid, uid)
            dead_tonight.append(p)

    # ── Доктор: уведомляем ПОСЛЕ применения убийств ─────────
    for act in actions:
        if act['action'] == 'heal' and act.get('target_uid') and act['user_id'] in alive_ids:
            healed_uid = act['target_uid']
            healed_p   = players_map.get(healed_uid)
            if not healed_p:
                continue
            was_targeted = healed_uid in all_kills_map  # кто-то хотел убить
            t_lang = db.get_lang(healed_uid)
            d_lang = db.get_lang(act['user_id'])
            if was_targeted:
                # Доктор реально спас — сообщаем обоим
                try:
                    await bot.send_message(
                        healed_uid,
                        "💊 Этой ночью доктор спас вас от смерти!" if t_lang == 'ru'
                        else "💊 Bu kecha doktor sizni o'limdan saqlab qoldi!"
                    )
                    await bot.send_message(
                        act['user_id'],
                        f"💊 Вы спасли <b>{pname(healed_p)}</b> от смерти!"
                        if d_lang == 'ru' else
                        f"💊 <b>{pname(healed_p)}</b>ni o'limdan saqladingiz!",
                        parse_mode="HTML"
                    )
                except:
                    pass
            else:
                # Доктор пришёл, но убийства не было
                try:
                    await bot.send_message(
                        healed_uid,
                        "💊 Этой ночью доктор навестил вас." if t_lang == 'ru'
                        else "Bu kecha doktor sizni ko'rgani keldi."
                    )
                except:
                    pass

    # ── ПАВШИЙ АНГЕЛ: при смерти ПРОКЛИНАЕТ всех кто атаковал ───
    # Новая механика: не забирает собой, а проклинает атакующих.
    # Они умрут следующей ночью если их не благословит Священник.
    for dead_p in list(dead_tonight):
        if dead_p.get('role') == 'fallen_angel':
            fa_uid = dead_p['user_id']
            fa_lang = db.get_lang(fa_uid)
            # Находим всех кто атаковал Павшего Ангела этой ночью
            attackers = [
                act['user_id'] for act in actions
                if act.get('target_uid') == fa_uid
                   and act['action'] in ('kill', 'ninja_kill', 'shoot')
                   and act['user_id'] in alive_ids
            ]
            if attackers:
                # Добавляем проклятие на атакующих — умрут следующей ночью
                for att_uid in attackers:
                    db.db_query(
                        """INSERT INTO mafia_night_actions
                               (tournament_id, user_id, action, target_uid, round, processed)
                           VALUES (%s, %s, 'fa_curse', %s, %s, FALSE) ON CONFLICT DO NOTHING""",
                        (tid, fa_uid, att_uid, round_num + 1), commit=True
                    )
                    att_p = players_map.get(att_uid)
                    aname = pname(att_p) if att_p else str(att_uid)
                    a_lang = db.get_lang(att_uid)
                    try:
                        await bot.send_message(
                            att_uid,
                            "☠️ <b>Вы убили Павшего Ангела.</b>\n"
                            "Его проклятие настигнет вас следующей ночью...\n"
                            "Найдите Священника — только он спасёт вас!"
                            if a_lang == 'ru' else
                            "☠️ <b>Siz Tushgan Farishtani o'ldirdingiz.</b>\n"
                            "Uning la'nati sizni keyingi kechada tutadi...\n"
                            "Ruhoniyni toping — faqat u saqlab qoladi!",
                            parse_mode="HTML"
                        )
                    except:
                        pass
                att_names = ", ".join(
                    pname(players_map[u]) for u in attackers if u in players_map
                )
                await bot.send_message(
                    cid,
                    f"💔 <b>Павший Ангел проклял</b> тех кто его убил: <b>{att_names}</b>!\n"
                    f"Они умрут следующей ночью если их не спасёт Священник."
                    if lang == 'ru' else
                    f"💔 <b>Tushgan Farishta la'natladi</b> uni o'ldirganlarga: <b>{att_names}</b>!\n"
                    f"Ular keyingi kechada o'ladi — Ruhoniy saqlamasa.",
                    parse_mode="HTML"
                )

    # ── ПРОКЛЯТИЕ: если проклятый умер — убийца тоже ────────
    active_curses = {v: k for k, v in curse_map.items() if v not in bless_targets}
    for dead_p in list(dead_tonight):
        uid = dead_p['user_id']
        if uid in active_curses:
            killer_uid = final_kills_map.get(uid, 0)
            if killer_uid and killer_uid in alive_ids:
                killer_p = players_map.get(killer_uid)
                if killer_p and killer_p.get('is_alive'):
                    db.kill_mafia_player(tid, killer_uid)
                    if killer_p not in dead_tonight:
                        dead_tonight.append(killer_p)

    # ── Утренние новости ─────────────────────────────────────
    from handlers.mafia_game import announce_death, QUIET_NIGHT_RU, QUIET_NIGHT_UZ

    if dead_tonight:
        hdr = ("Ночь закончилась." if lang == 'ru' else "Kecha tugadi.")
        await bot.send_message(cid, hdr, parse_mode="HTML")
        await asyncio.sleep(0.5)
        for p in dead_tonight:
            killer_uid  = final_kills_map.get(p['user_id'], 0)
            killer_p    = players_map.get(killer_uid)
            killer_role = killer_p.get('role', '') if killer_p else ''
            is_ninja    = p['user_id'] in ninja_kills and p['user_id'] not in kill_targets

            # Кто приходил к умершему этой ночью (для сообщения в группе)
            visitors = visitors_map.get(p['user_id'], [])
            visitor_role_names = [get_role_name(r, lang) for r in visitors if r]

            await announce_death(
                bot=bot, cid=cid, victim=p, lang=lang,
                killer_uid=killer_uid, killer_role=killer_role,
                method='night', tid=tid, round_num=round_num,
                hide_role=is_ninja,
                visitors=visitor_role_names
            )

            # ── Задача 4: если умер Дон — повышаем нового ───────────
            if p.get('role') == 'don':
                from handlers.mafia_game import promote_new_don
                await promote_new_don(bot, tid, p['user_id'])
                await asyncio.sleep(0.5)
                await bot.send_message(
                    cid,
                    "👑 <b>Дон убит.</b> Новый лидер мафии выбран в тени..."
                    if lang == 'ru' else
                    "👑 <b>Don o'ldirildi.</b> Mafiyaning yangi rahbari soya ichida tanlandi...",
                    parse_mode="HTML"
                )

            await asyncio.sleep(0.8)
    else:
        quiet_msg = "Ночь закончилась. Все живы." if lang == 'ru' else "Kecha tugadi. Hammasi tirik."
        await bot.send_message(cid, quiet_msg, parse_mode="HTML")

    # ── Уведомляем убитых в ЛС ──────────────────────────────
    for p in dead_tonight:
        try:
            d_lang     = db.get_lang(p['user_id'])
            # Кто приходил к убитому этой ночью
            visitors = visitors_map.get(p['user_id'], [])
            visitor_role_names = [get_role_name(r, d_lang) for r in visitors if r]
            visitors_info = ""
            if visitor_role_names:
                v_list = ", ".join(visitor_role_names)
                visitors_info = (
                    f"\nЭтой ночью к вам приходили: {v_list}."
                    if d_lang == 'ru' else
                    f"\nBu kecha sizga kelishdi: {v_list}."
                )
            role_of_dead  = get_role_name(p.get('role',''), d_lang)
            await bot.send_message(
                p['user_id'],
                ("☠️ Вы выбыли из игры.\nВаша роль: " + role_of_dead + "." + visitors_info +
                 "\n\n✍️ Если хотите — напишите последнее слово прямо сейчас.\nОно появится в группе."
                 if d_lang == 'ru' else
                 "☠️ Siz o'yindan chiqdingiz.\nRolingiz: " + role_of_dead + "." + visitors_info +
                 "\n\n✍️ Xohlasangiz — hozir oxirgi so'zingizni yozing.\nU guruhda chiqadi."),
                parse_mode="HTML"
            )
            # Помечаем в БД что игрок ждёт предсмертного письма
            try:
                db.db_query(
                    "UPDATE mafia_players SET death_note='__pending__' WHERE tournament_id=%s AND user_id=%s AND death_note IS NULL",
                    (tid, p['user_id']), commit=True
                )
            except Exception as e:
                logging.warning(f"[death_note pending] {e}")
        except:
            pass

    # ── Охотник при смерти ───────────────────────────────────
    for p in dead_tonight:
        if p.get('role') == 'hunter':
            await _send_hunter_shot(bot, p, tid)

    # ── Результаты разведчиков ───────────────────────────────
    alive_after     = db.get_all_alive_players(tid)
    alive_after_ids = {p['user_id'] for p in alive_after}

    for act in actions:
        a_uid    = act['user_id']
        a_action = act['action']
        a_target = act.get('target_uid', 0)

        if a_uid not in alive_after_ids:
            continue
        if a_uid in block_targets:
            continue

        r_lang = db.get_lang(a_uid)

        # КОМИССАР
        if a_action == 'check' and a_target:
            target_p = players_map.get(a_target)
            if target_p and a_target not in protected_check:
                role_key = target_p.get('role', '')
                # Павший Ангел показывается как скопированная роль
                disguise = target_p.get('disguise_role', '')
                if disguise:
                    display_role = disguise
                elif role_key == 'traitor':
                    display_role = 'bum'
                else:
                    display_role = role_key
                role_n       = get_role_name(display_role, r_lang)
                tname        = pname(target_p)
                try:
                    await bot.send_message(
                        a_uid,
                        f"🔍 <b>{tname}</b> — {role_n}",
                        parse_mode="HTML"
                    )
                except:
                    pass

        # ПРОВИДЕЦ
        elif a_action == 'see' and a_target:
            target_p = players_map.get(a_target)
            if target_p:
                side  = get_role_side(target_p.get('role', ''))
                tname = pname(target_p)
                side_text = {
                    'evil':    ("😈 Злодей"  if r_lang == 'ru' else "😈 Yovuz"),
                    'neutral': ("👤 Нейтрал" if r_lang == 'ru' else "👤 Neytral"),
                }.get(side, "😇 Мирный" if r_lang == 'ru' else "😇 Tinch")
                try:
                    await bot.send_message(
                        a_uid,
                        f"🔮 <b>{tname}</b> — {side_text}",
                        parse_mode="HTML"
                    )
                except:
                    pass

        # ШПИОН
        elif a_action == 'spy' and a_target:
            target_p  = players_map.get(a_target)
            if target_p:
                tname      = pname(target_p)
                target_act = next((x for x in actions if x['user_id'] == a_target), None)
                if target_act and target_act['action']:
                    act_target_p = players_map.get(target_act.get('target_uid', 0))
                    act_tname    = pname(act_target_p) if act_target_p else '?'
                    msg = (f"🔭 <b>{tname}</b>: действие «{target_act['action']}» → <b>{act_tname}</b>"
                           if r_lang == 'ru' else
                           f"🔭 <b>{tname}</b>: «{target_act['action']}» → <b>{act_tname}</b>")
                else:
                    msg = (f"🔭 <b>{tname}</b> ночью ничего не делал."
                           if r_lang == 'ru' else
                           f"🔭 <b>{tname}</b> kechasi hech narsa qilmadi.")
                try:
                    await bot.send_message(a_uid, msg, parse_mode="HTML")
                except:
                    pass

        # БОМЖ
        elif a_action == 'eavesdrop' and a_target:
            target_p = players_map.get(a_target)
            if target_p:
                role_n = get_role_name(target_p.get('role', ''), r_lang)
                tname  = pname(target_p)
                try:
                    await bot.send_message(
                        a_uid,
                        f"🏚 <b>{tname}</b> — {role_n}"
                        if r_lang == 'ru' else
                        f"🏚 <b>{tname}</b> — {role_n}",
                        parse_mode="HTML"
                    )
                except:
                    pass

        # ДЕТЕКТИВ
        elif a_action == 'detect':
            active = [pname(players_map[x['user_id']])
                      for x in actions
                      if x['user_id'] != a_uid
                      and x['action'] not in ('skip', None)
                      and x['user_id'] in players_map]
            msg = (
                ("🕵️ Ночью действовали:\n<b>" + ", ".join(active) + "</b>"
                 if active else "🕵️ Ночью никто не действовал.")
                if r_lang == 'ru' else
                ("🕵️ Kechasi harakat qilganlar:\n<b>" + ", ".join(active) + "</b>"
                 if active else "🕵️ Kechasi hech kim harakat qilmadi.")
            )
            try:
                await bot.send_message(a_uid, msg, parse_mode="HTML")
            except:
                pass

        # СЛЕДОПЫТ
        elif a_action == 'track':
            moves = [
                f"• {pname(players_map[x['user_id']])} → {pname(players_map[x['target_uid']])}"
                for x in actions
                if x['user_id'] != a_uid
                and x.get('target_uid')
                and x['user_id'] in players_map
                and x['target_uid'] in players_map
            ]
            msg = (
                ("👣 Перемещения ночью:\n" + "\n".join(moves) if moves else "👣 Ночью никто не двигался.")
                if r_lang == 'ru' else
                ("👣 Ko'chishlar:\n" + "\n".join(moves) if moves else "👣 Kechasi hech kim harakatlanmadi.")
            )
            try:
                await bot.send_message(a_uid, msg, parse_mode="HTML")
            except:
                pass

        # ОРАКУЛ
        elif a_action == 'oracle':
            others = [p for p in alive if p['user_id'] != a_uid]
            if others:
                rnd_p  = random.choice(others)
                role_n = get_role_name(rnd_p.get('role', ''), r_lang)
                tname  = pname(rnd_p)
                try:
                    await bot.send_message(
                        a_uid,
                        f"🌟 Оракул: <b>{tname}</b> — {role_n}"
                        if r_lang == 'ru' else
                        f"🌟 Avliyo: <b>{tname}</b> — {role_n}",
                        parse_mode="HTML"
                    )
                except:
                    pass

        # СВЯЩЕННИК: результат благословения
        elif a_action == 'bless' and a_target:
            target_p = players_map.get(a_target)
            if target_p:
                tname = pname(target_p)
                try:
                    await bot.send_message(
                        a_uid,
                        f"📿 Вы благословили <b>{tname}</b>. Он защищён от проклятий этой ночью."
                        if r_lang == 'ru' else
                        f"📿 <b>{tname}</b>ga barakot berdingiz. U kecha la'natlardan himoyalangan.",
                        parse_mode="HTML"
                    )
                except:
                    pass

        # АДВОКАТ / LAWYER: результат защиты от проверки
        elif a_action == 'protect_check' and a_target:
            target_p = players_map.get(a_target)
            if target_p:
                tname = pname(target_p)
                try:
                    await bot.send_message(
                        a_uid,
                        f"⚖️ Вы защитили <b>{tname}</b> от проверок этой ночью."
                        if r_lang == 'ru' else
                        f"⚖️ <b>{tname}</b>ni bu kecha tekshirishlardan himoya qildingiz.",
                        parse_mode="HTML"
                    )
                except:
                    pass

        # САБОТЁР: результат диверсии
        elif a_action == 'sabotage' and a_target:
            target_p = players_map.get(a_target)
            if target_p:
                tname = pname(target_p)
                try:
                    await bot.send_message(
                        a_uid,
                        f"🔩 Вы сломали способность <b>{tname}</b> на эту ночь."
                        if r_lang == 'ru' else
                        f"🔩 <b>{tname}</b>ning qobiliyatini bu kecha buzdiniz.",
                        parse_mode="HTML"
                    )
                except:
                    pass

        # ЗАГРАДИТЕЛЬ/BLOCKER: результат блокировки
        elif a_action == 'block' and a_target:
            target_p = players_map.get(a_target)
            if target_p:
                tname = pname(target_p)
                try:
                    await bot.send_message(
                        a_uid,
                        f"⛔ Вы заблокировали <b>{tname}</b> этой ночью — он не смог действовать."
                        if r_lang == 'ru' else
                        f"⛔ <b>{tname}</b>ni bu kecha blokladingiz — u harakat qila olmadi.",
                        parse_mode="HTML"
                    )
                except:
                    pass

    db.mark_actions_processed(tid, round_num)

    # Проверка победы
    from handlers.mafia_game import check_win
    if await check_win(bot, cid, tid, lang):
        return

    # Fix 4: Если осталось 2 мирных + 1 злодей — пропускаем голосование, злодей побеждает
    alive_after_check = db.get_all_alive_players(tid)
    if len(alive_after_check) == 3:
        from handlers.mafia_roles import is_evil_role, EVIL_ROLES
        evil_alive = [p for p in alive_after_check if is_evil_role(p.get('role', ''))]
        peaceful_alive = [p for p in alive_after_check if not is_evil_role(p.get('role', '')) and p.get('role') != 'maniac']
        if len(evil_alive) == 1 and len(peaceful_alive) == 2:
            # Злодей побеждает автоматически — мирных меньше
            evil_p = evil_alive[0]
            team_id = evil_p.get('team_id')
            evil_name = pname(evil_p)
            await bot.send_message(
                cid,
                f"😈 <b>Злодей побеждает!</b>\n\n<b>{evil_name}</b> переиграл всех — у мирных нет шансов."
                if lang == 'ru' else
                f"😈 <b>Yovuz g'alaba qildi!</b>\n\n<b>{evil_name}</b> hammasini yutdi — tinchlarning imkoni yo'q.",
                parse_mode="HTML"
            )
            from handlers.mafia_game import _end_game
            await _end_game(bot, cid, tid, team_id, lang)
            return

    await _start_day(bot, cid, tid, round_num, lang)
# ── ДЕНЬ ─────────────────────────────────────────────────────
async def _start_day(bot: Bot, cid: int, tid: int, round_num: int, lang: str):
    db.update_tournament(tid, phase='day')
    alive      = db.get_all_alive_players(tid)

    n_evil     = sum(1 for p in alive if is_evil_role(p.get('role','')))
    n_good     = sum(1 for p in alive if not is_evil_role(p.get('role','')) and get_role_side(p.get('role','')) != 'neutral')
    n_singleton = sum(1 for p in alive if get_role_side(p.get('role','')) == 'neutral')

    alive_list = "\n".join(
        f'{i+1}. <a href="tg://user?id={p["user_id"]}">{pname(p)}</a>'
        for i, p in enumerate(alive)
    )

    role_parts = []
    if n_evil > 0:
        role_parts.append(f"😈 {'Злых' if lang == 'ru' else 'Yovuzlar'}: {n_evil}")
    if n_good > 0:
        role_parts.append(f"😇 {'Мирных' if lang == 'ru' else 'Tinchlar'}: {n_good}")
    if n_singleton > 0:
        role_parts.append(f"👤 {'Нейтр' if lang == 'ru' else 'Neytral'}: {n_singleton}")
    role_summary = "  ".join(role_parts)

    # GIF — рассвет/утро
    DAY_GIF = "https://media.giphy.com/media/3o7abKhOpu0NwenH3O/giphy.gif"
    try:
        await bot.send_animation(cid, DAY_GIF)
        await asyncio.sleep(0.5)
    except:
        pass

    # Одно сообщение — список + голосование сразу
    if lang == 'ru':
        text = (
            f"☀️ <b>УТРО {round_num}</b>\n"
            f"━━━━━━━━━━━━━━━\n"
            f"Живые ({len(alive)}):\n{alive_list}\n"
            f"{role_summary}\n"
            f"━━━━━━━━━━━━━━━\n"
            f"🗳 Голосуйте в личных сообщениях бота.\n"
            f"⏳ <b>{VOTE_DURATION}</b> сек."
        )
    else:
        text = (
            f"☀️ <b>{round_num}-kun ERTALAB</b>\n"
            f"━━━━━━━━━━━━━━━\n"
            f"Tirik o'yinchilar ({len(alive)}):\n{alive_list}\n"
            f"{role_summary}\n"
            f"━━━━━━━━━━━━━━━\n"
            f"🗳 Bot shaxsiy xabarida ovoz bering.\n"
            f"⏳ <b>{VOTE_DURATION}</b> sek."
        )
    try:
        await bot.send_message(cid, text, parse_mode="HTML")
    except:
        pass

    # Сразу запускаем голосование (рассылка кнопок в ЛС)
    await _start_vote(bot, cid, tid, round_num, lang)


async def _day_timer(bot: Bot, cid: int, tid: int, round_num: int, lang: str):
    """Заглушка — больше не используется, голосование начинается сразу."""
    pass


# ── ГОЛОСОВАНИЕ ───────────────────────────────────────────────
async def _start_vote(bot: Bot, cid: int, tid: int, round_num: int, lang: str):
    db.update_tournament(tid, phase='vote')
    try:
        db.db_query("UPDATE mafia_tournament SET exec_confirmed=NULL WHERE id=%s", (tid,), commit=True)
    except:
        pass
    alive = db.get_all_alive_players(tid)

    # Рассылаем кнопки голосования в ЛС
    for voter in alive:
        voter_uid  = voter['user_id']
        voter_lang = db.get_lang(voter_uid)

        targets = [p for p in alive if p['user_id'] != voter_uid]
        b = InlineKeyboardBuilder()
        for p in targets:
            b.button(text=pname(p), callback_data=f"mvote:{tid}:{round_num}:{p['user_id']}")
        b.adjust(1)

        pm_text = (
            "🗳 <b>ГОЛОСОВАНИЕ</b>\nКого выгнать?" if voter_lang == 'ru'
            else "🗳 <b>OVOZ BERISH</b>\nKimni chiqarish?"
        )
        try:
            await bot.send_message(voter_uid, pm_text, reply_markup=b.as_markup(), parse_mode="HTML")
        except:
            pass

    # Судья — кнопка отмены в ЛС
    judge = next((p for p in alive if p.get('role') == 'judge' and not p.get('judge_used')), None)
    if judge:
        judge_uid  = judge['user_id']
        j_lang     = db.get_lang(judge_uid)
        j_builder  = InlineKeyboardBuilder()
        j_builder.row(InlineKeyboardButton(
            text="⚖️ Отменить голосование" if j_lang == 'ru' else "⚖️ Ovozni bekor qilish",
            callback_data=f"mvote_cancel:{tid}:{round_num}:{judge_uid}"
        ))
        try:
            await bot.send_message(
                judge_uid,
                "⚖️ Вы — Судья. Можете отменить голосование (1 раз за игру):"
                if j_lang == 'ru' else
                "⚖️ Siz — Sudyasiz. Ovoz berishni bekor qilishingiz mumkin (1 marta):",
                reply_markup=j_builder.as_markup(), parse_mode="HTML"
            )
        except:
            pass

    asyncio.create_task(_vote_timer(bot, cid, tid, round_num, lang))


@router.callback_query(F.data.startswith("mvote_open:"))
async def vote_open_cb(callback: CallbackQuery, bot: Bot):
    """Кнопка 'ГОЛОСОВАТЬ' в группе — просит перейти в ЛС."""
    uid     = callback.from_user.id
    parts   = callback.data.split(":")
    tid     = int(parts[1])
    round_n = int(parts[2])
    lang    = db.get_lang(uid)

    player = db.get_mafia_player(tid, uid)
    if not player or not player.get('is_alive'):
        await callback.answer(
            "❌ Вы не участвуете в игре!" if lang == 'ru' else "❌ Siz o'yinda emassiz!",
            show_alert=True
        )
        return

    tournament = db.get_tournament(tid)
    if not tournament or tournament.get('phase') != 'vote':
        await callback.answer(
            "❌ Голосование уже завершено" if lang == 'ru' else "❌ Ovoz berish tugadi",
            show_alert=True
        )
        return

    await callback.answer(
        "📲 Голосуйте в ЛС бота!" if lang == 'ru' else "📲 Bot shaxsiy xabarida ovoz bering!",
        show_alert=True
    )


@router.callback_query(F.data.startswith("mvote:"))
async def vote_cb(callback: CallbackQuery, bot: Bot):
    uid     = callback.from_user.id
    parts   = callback.data.split(":")
    tid     = int(parts[1])
    round_n = int(parts[2])
    target  = int(parts[3])
    lang    = db.get_lang(uid)

    tournament = db.get_tournament(tid)
    if not tournament or tournament.get('phase') != 'vote':
        await callback.answer("❌ Голосование завершено" if lang == 'ru' else "❌ Ovoz berish tugadi")
        return

    player = db.get_mafia_player(tid, uid)
    if not player or not player.get('is_alive'):
        await callback.answer("❌ Вы выбыли!" if lang == 'ru' else "❌ Siz chiqdingiz!", show_alert=True)
        return

    # Проверяем не голосовал ли уже
    existing_vote = db.db_query(
        "SELECT 1 FROM mafia_votes WHERE tournament_id=%s AND user_id=%s AND round=%s LIMIT 1",
        (tid, uid, round_n), fetchone=True
    )
    if existing_vote:
        await callback.answer("✅ Вы уже проголосовали" if lang == 'ru' else "✅ Allaqachon ovoz berdingiz", show_alert=True)
        return

    db.save_mafia_vote(tid, uid, target, round_n)
    t_player = db.get_mafia_player(tid, target)
    tname    = pname(t_player) if t_player else str(target)
    voter_n  = pname(player)

    voter_link  = f'<a href="tg://user?id={uid}">{voter_n}</a>'
    target_link = f'<a href="tg://user?id={target}">{tname}</a>'

    # Подтверждение в ЛС — True Mafia стиль
    await callback.answer(f"✅ {tname}")
    try:
        await callback.message.edit_text(
            f"✔️ <b>Ваш голос принят.</b>\nВы проголосовали против:\n👉 <b>{tname}</b>"
            if lang == 'ru' else
            f"✔️ <b>Ovozingiz qabul qilindi.</b>\nSiz qarshi ovoz berdingiz:\n👉 <b>{tname}</b>",
            parse_mode="HTML"
        )
    except:
        pass

    # Notify group with links (True Mafia style - no bold, just mention links)
    cid = tournament.get('group_id')
    if cid:
        try:
            voter_name = pname(player)
            target_name = pname(t_player) if t_player else str(target)
            v_link = f'<a href="tg://user?id={uid}">{voter_name}</a>'
            t_link = f'<a href="tg://user?id={target}">{target_name}</a>'
            if lang == 'ru':
                announce = f"{v_link} проголосовал против {t_link}."
            else:
                announce = f"{v_link} {t_link}ga qarshi ovoz berdi."
            await bot.send_message(cid, announce, parse_mode="HTML")
        except:
            pass


@router.callback_query(F.data.startswith("mvote_cancel:"))
async def judge_cancel_vote(callback: CallbackQuery, bot: Bot):
    uid       = callback.from_user.id
    parts     = callback.data.split(":")
    tid       = int(parts[1])
    round_n   = int(parts[2])
    judge_uid = int(parts[3])
    lang      = db.get_lang(uid)

    if uid != judge_uid:
        await callback.answer("❌")
        return

    db.db_query("UPDATE mafia_players SET judge_used=TRUE WHERE tournament_id=%s AND user_id=%s",
                (tid, judge_uid), commit=True)
    db.update_tournament(tid, phase='judge_cancelled')  # уникальная фаза — vote_timer её пропустит

    await callback.message.edit_text(
        "⚖️ <b>Судья отменил голосование!</b> Следующая ночь." if lang == 'ru'
        else "⚖️ <b>Sudya ovoz berishni bekor qildi!</b> Keyingi kecha.",
        parse_mode="HTML"
    )
    await callback.answer("⚖️")

    tournament = db.get_tournament(tid)
    cid        = callback.message.chat.id
    next_round = (tournament.get('round') or 1) + 1
    glang      = _glang(cid)
    await asyncio.sleep(3)
    await _start_night(bot, cid, tid, next_round, glang)


async def _vote_timer(bot: Bot, cid: int, tid: int, round_num: int, lang: str):
    """Голосование — ждём и обрабатываем."""
    await asyncio.sleep(VOTE_DURATION)
    tournament = db.get_tournament(tid)
    if not tournament or tournament.get('phase') != 'vote':
        return
    await _process_vote(bot, cid, tid, round_num, lang)


async def _process_vote(bot: Bot, cid: int, tid: int, round_num: int, lang: str):
    # Защита от двойного вызова
    tournament = db.get_tournament(tid)
    if not tournament or tournament.get('phase') != 'vote':
        return

    db.update_tournament(tid, phase='processing_vote')

    votes      = db.get_mafia_votes(tid, round_num)
    alive      = db.get_all_alive_players(tid)
    all_players = {p['user_id']: p for p in db.get_all_players(tid)}

    vote_count: dict = {}
    for v in votes:
        t = v['target_uid']
        vote_count[t] = vote_count.get(t, 0) + 1

    if vote_count:
        max_votes = max(vote_count.values())
        top = [u for u, c in vote_count.items() if c == max_votes]
        hanged_uid = random.choice(top)
        hanged = all_players.get(hanged_uid)

        if hanged and hanged.get('is_alive'):
            tname = pname(hanged)
            tlink = f'<a href="tg://user?id={hanged_uid}">{tname}</a>'

            # Показываем результат и кнопки казнить/помиловать
            confirm_kb = InlineKeyboardBuilder()
            confirm_kb.button(text="👍 Казнить" if lang == 'ru' else "👍 Qatl",
                              callback_data=f"mexec_yes:{tid}:{round_num}:{hanged_uid}")
            confirm_kb.button(text="👎 Помиловать" if lang == 'ru' else "👎 Avf",
                              callback_data=f"mexec_no:{tid}:{round_num}:{hanged_uid}")
            confirm_kb.adjust(2)

            if lang == 'ru':
                confirm_text = f"🗳 Больше всего голосов у {tlink} — <b>{max_votes}</b>.\n\nКазнить?"
            else:
                confirm_text = f"🗳 Eng ko'p ovoz {tlink} — <b>{max_votes}</b>.\n\nQatl etasizmi?"

            try:
                await bot.send_message(cid, confirm_text, reply_markup=confirm_kb.as_markup(), parse_mode="HTML")
            except:
                pass

            # Ждём 15 секунд ответа
            await asyncio.sleep(15)

            # Проверяем результат
            exec_result = db.db_query(
                "SELECT exec_confirmed FROM mafia_tournament WHERE id=%s", (tid,), fetchone=True
            )
            confirmed = exec_result.get('exec_confirmed') if exec_result else None
            if confirmed == 'no':
                await _goto_next_night(bot, cid, tid, round_num, lang)
                return

            # Казним
            db.kill_mafia_player(tid, hanged_uid)

            from handlers.mafia_game import announce_death
            await announce_death(
                bot=bot, cid=cid, victim=hanged, lang=lang,
                killer_uid=0,
                killer_role='vote',
                method='vote', tid=tid, round_num=round_num
            )

            role_key = hanged.get('role', '')

            # Дон умер при казни — повышаем нового Дона
            if role_key == 'don':
                from handlers.mafia_game import promote_new_don
                await promote_new_don(bot, tid, hanged_uid)
                glang_cid = cid
                await bot.send_message(
                    glang_cid,
                    "👑 <b>Дон мёртв.</b> Мафия выбрала нового лидера..."
                    if lang == 'ru' else
                    "👑 <b>Don halok bo'ldi.</b> Mafiya yangi rahbar tanladi...",
                    parse_mode="HTML"
                )

            # Камикадзе — взрывается при казни
            if role_key == 'kamikaze':
                still_alive = [p for p in db.get_all_alive_players(tid)
                               if p['user_id'] != hanged_uid]
                if still_alive:
                    victim = random.choice(still_alive)
                    db.kill_mafia_player(tid, victim['user_id'])
                    vname = pname(victim)
                    name  = pname(hanged)
                    await bot.send_message(
                        cid,
                        f"💣 <b>КАМИКАДЗЕ!</b> {name} забрал с собой <b>{vname}</b>! 🔥"
                        if lang == 'ru' else
                        f"💣 <b>KAMIKADZE!</b> {name} <b>{vname}</b>ni olib ketdi! 🔥",
                        parse_mode="HTML"
                    )
                    db.save_kill_stat(
                        tid=tid, killer_uid=hanged_uid,
                        victim_uid=victim['user_id'],
                        killer_role='kamikaze',
                        victim_role=victim.get('role', ''),
                        round_num=round_num, method='kamikaze'
                    )
                    try:
                        vl = db.get_lang(victim['user_id'])
                        await bot.send_message(
                            victim['user_id'],
                            "💣 Камикадзе забрал вас с собой! Вы выбыли.\n\n✍️ Если хотите — напишите последнее слово прямо сейчас. Оно появится в группе." if vl == 'ru'
                            else "💣 Kamikadze sizi olib ketdi! Chiqdingiz.\n\n✍️ Xohlasangiz — hozir oxirgi so'zingizni yozing. U guruhda chiqadi."
                        )
                        db.db_query(
                            "UPDATE mafia_players SET death_note='__pending__' WHERE tournament_id=%s AND user_id=%s AND death_note IS NULL",
                            (tid, victim['user_id']), commit=True
                        )
                    except:
                        pass

            try:
                h_lang = db.get_lang(hanged_uid)
                await bot.send_message(
                    hanged_uid,
                    "⚰️ <b>Вас повесил народ!</b>\nВы выбыли из игры.\n\n✍️ Если хотите — напишите последнее слово прямо сейчас. Оно появится в группе." if h_lang == 'ru'
                    else "⚰️ <b>Xalq sizni osdi!</b>\nO'yindan chiqdingiz.\n\n✍️ Xohlasangiz — hozir oxirgi so'zingizni yozing. U guruhda chiqadi.",
                    parse_mode="HTML"
                )
                db.db_query(
                    "UPDATE mafia_players SET death_note='__pending__' WHERE tournament_id=%s AND user_id=%s AND death_note IS NULL",
                    (tid, hanged_uid), commit=True
                )
            except:
                pass
    else:
        await bot.send_message(
            cid,
            "🗳 Никто не проголосовал." if lang == 'ru' else "🗳 Hech kim ovoz bermadi."
        )

    await _goto_next_night(bot, cid, tid, round_num, lang)


async def _goto_next_night(bot: Bot, cid: int, tid: int, round_num: int, lang: str):
    """Проверяем победу и запускаем следующую ночь."""
    from handlers.mafia_game import check_win
    if await check_win(bot, cid, tid, lang):
        return

    tournament = db.get_tournament(tid)
    next_round = (tournament.get('round') or 1) + 1
    await asyncio.sleep(3)
    await _start_night(bot, cid, tid, next_round, lang)


@router.callback_query(F.data.startswith("mexec_yes:"))
async def exec_confirm_yes(callback: CallbackQuery, bot: Bot):
    """Подтверждение казни (👍)."""
    uid   = callback.from_user.id
    parts = callback.data.split(":")
    tid   = int(parts[1])
    lang  = db.get_lang(uid)
    # Просто убираем кнопки — казнь уже запланирована
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except:
        pass
    await callback.answer()


@router.callback_query(F.data.startswith("mexec_no:"))
async def exec_confirm_no(callback: CallbackQuery, bot: Bot):
    """Отмена казни (👎) — только если большинство против."""
    uid        = callback.from_user.id
    parts      = callback.data.split(":")
    tid        = int(parts[1])
    round_num  = int(parts[2])
    hanged_uid = int(parts[3])
    lang       = db.get_lang(uid)

    # Сохраняем что казнь отменена
    try:
        db.db_query(
            "UPDATE mafia_tournament SET exec_confirmed='no' WHERE id=%s",
            (tid,), commit=True
        )
    except:
        pass

    hanged_p = db.get_mafia_player(tid, hanged_uid)
    tname    = pname(hanged_p) if hanged_p else str(hanged_uid)

    try:
        await callback.message.edit_text(
            f"🏛️ Народ помиловал <b>{tname}</b>. Ночь продолжается..."
            if lang == 'ru' else
            f"🏛️ Xalq <b>{tname}</b>ni avf etdi. Kecha davom etmoqda...",
            parse_mode="HTML"
        )
    except:
        pass
    await callback.answer()


async def _send_hunter_shot(bot: Bot, hunter_player, tid: int):
    uid   = hunter_player['user_id']
    lang  = db.get_lang(uid)
    alive = db.get_all_alive_players(tid)

    b = InlineKeyboardBuilder()
    for p in alive:
        if p['user_id'] != uid:
            b.button(text=f"🏹 {pname(p)}", callback_data=f"mhunter:{tid}:{p['user_id']}")
    b.adjust(2)

    try:
        await bot.send_message(
            uid,
            "🏹 <b>Охотник! Выберите цель перед смертью (30 сек):</b>" if lang == 'ru'
            else "🏹 <b>Ovchi! O'limdan oldin nishon tanlang (30 son):</b>",
            reply_markup=b.as_markup(), parse_mode="HTML"
        )
    except:
        pass

    # Таймаут: если не выстрелил за 30 сек — пропускаем
    await asyncio.sleep(30)
    # Проверяем что выстрел так и не был сделан (игрок мёртв = выстрел не нужен)
    hunter_db = db.get_mafia_player(tid, uid)
    if hunter_db and not hunter_db.get('is_alive'):
        return  # уже выбыл, выстрел засчитан или не нужен


@router.callback_query(F.data.startswith("mhunter:"))
async def hunter_shot_cb(callback: CallbackQuery, bot: Bot):
    uid    = callback.from_user.id
    parts  = callback.data.split(":")
    tid    = int(parts[1])
    target = int(parts[2])
    lang   = db.get_lang(uid)

    target_p = db.get_mafia_player(tid, target)
    if target_p and target_p.get('is_alive'):
        db.kill_mafia_player(tid, target)
        tname = pname(target_p)
        await callback.message.edit_text(
            f"🏹 Последний выстрел охотника сразил <b>{tname}</b>!" if lang == 'ru'
            else f"🏹 Ovchining so'nggi o'qi <b>{tname}</b>ni urdi!",
            parse_mode="HTML"
        )
        try:
            vl = db.get_lang(target)
            tournament = db.get_mafia_player(tid, target)
            # Узнаём group_id из турнира
            t_row = db.db_query("SELECT group_id FROM mafia_tournament WHERE id=%s", (tid,), fetchone=True)
            group_cid = t_row['group_id'] if t_row else None
            await bot.send_message(
                target,
                "🏹 Охотник застрелил вас! Вы выбыли.\n\n✍️ Если хотите — напишите последнее слово прямо сейчас. Оно появится в группе." if vl == 'ru'
                else "🏹 Ovchi sizni otdi! Chiqdingiz.\n\n✍️ Xohlasangiz — hozir oxirgi so'zingizni yozing. U guruhda chiqadi."
            )
            db.db_query(
                "UPDATE mafia_players SET death_note='__pending__' WHERE tournament_id=%s AND user_id=%s AND death_note IS NULL",
                (tid, target), commit=True
            )
        except:
            pass
    await callback.answer()


# ── ОТМЕНА НАБОРА (кнопка) ────────────────────────────────────
@router.callback_query(F.data.startswith("mafia_cancel:"))
async def mafia_cancel_cb(callback: CallbackQuery, bot: Bot):
    cid = callback.message.chat.id
    uid = callback.from_user.id
    tid = int(callback.data.split(":")[1])

    try:
        member = await bot.get_chat_member(cid, uid)
        if uid != ADMIN_ID and member.status not in ["creator", "administrator"]:
            await callback.answer("❌ Только для администратора!", show_alert=True)
            return
    except:
        pass

    lang = _glang(cid)

    if tid in _extend_tasks:
        _extend_tasks[tid].cancel()
        del _extend_tasks[tid]

    from handlers.mafia_game import cancel_tournament
    await cancel_tournament(bot, cid, tid, lang, refund=True)
    try:
        await callback.message.delete()
    except:
        pass
    _reg_msgs.pop(tid, None)
    await callback.answer()


# ── ПОКАЗАТЬ РОЛЬ ─────────────────────────────────────────────
@router.callback_query(F.data.startswith("mafia_abilities:"))
async def show_abilities_cb(callback: CallbackQuery):
    role  = callback.data.split(":")[1]
    lang  = db.get_lang(callback.from_user.id)
    desc  = get_role_desc(role, lang)
    name  = get_role_name(role, lang)
    await callback.answer(f"{name}\n\n{desc[:200]}", show_alert=True)


# ── СМЕНА ЯЗЫКА ГРУППЫ ────────────────────────────────────────
@router.callback_query(F.data.startswith("SET_LANG_"))
async def set_group_lang_mafia(callback: CallbackQuery):
    cid = callback.message.chat.id
    uid = callback.from_user.id

    try:
        member = await callback.bot.get_chat_member(cid, uid)
        if uid != ADMIN_ID and member.status not in ["creator", "administrator"]:
            await callback.answer("❌ Только для админа!", show_alert=True)
            return
    except:
        pass

    lang_code = callback.data.replace("SET_LANG_", "").lower()
    if lang_code not in ("ru", "uz"):
        await callback.answer("❌")
        return

    db.db_query(
        "INSERT INTO groups (id,lang) VALUES(%s,%s) ON CONFLICT(id) DO UPDATE SET lang=EXCLUDED.lang",
        (cid, lang_code), commit=True
    )
    msg = ("✅ Язык изменён: Русский 🇷🇺" if lang_code == 'ru' else "✅ Til o'zgartirildi: O'zbek 🇺🇿")
    await callback.message.edit_text(msg, parse_mode="HTML")
    await callback.answer("✅")


# ── /stat_mafia — статистика убийств текущей/последней игры ──
@router.message(Command("stat_mafia"))
async def cmd_stat_mafia(message: Message, bot: Bot):
    cid = message.chat.id
    try:
        await message.delete()
    except:
        pass

    lang = _glang(cid) if message.chat.type != "private" else db.get_lang(message.from_user.id)

    # Найти последний турнир этой группы
    tournament = db.db_query(
        "SELECT * FROM mafia_tournament WHERE group_id=%s ORDER BY id DESC LIMIT 1",
        (cid,), fetchone=True
    )
    if not tournament:
        await message.answer("❌ Нет данных." if lang == 'ru' else "❌ Ma'lumot yo'q.")
        return

    tid   = tournament['id']
    stats = db.get_kill_stats(tid)

    if not stats:
        await message.answer(
            "📊 Статистика убийств пуста." if lang == 'ru' else "📊 O'ldirish statistikasi bo'sh."
        )
        return

    lines = []
    for s in stats:
        kname = s.get('killer_name') or s.get('killer_username') or str(s['killer_uid'])
        vname = s.get('victim_name') or s.get('victim_username') or str(s['victim_uid'])
        k_role = get_role_name(s.get('killer_role', ''), lang)
        v_role = get_role_name(s.get('victim_role', ''), lang)
        method_icon = {'night': '🌙', 'vote': '⚖️', 'kamikaze': '💣'}.get(s.get('method', ''), '💀')
        if lang == 'ru':
            lines.append(f"{method_icon} Раунд {s['round']}: <b>{kname}</b> ({k_role}) → <b>{vname}</b> ({v_role})")
        else:
            lines.append(f"{method_icon} Raund {s['round']}: <b>{kname}</b> ({k_role}) → <b>{vname}</b> ({v_role})")

    text = ("📊 <b>Статистика убийств:</b>\n\n" if lang == 'ru' else "📊 <b>O'ldirish statistikasi:</b>\n\n")
    text += "\n".join(lines)
    await message.answer(text, parse_mode="HTML")


# ── CALLBACK: покупка премиум роли из меню мафии (ЛС) ────────
@router.callback_query(F.data == "mafia_premium_info")
async def mafia_premium_info_cb(callback: CallbackQuery):
    uid  = callback.from_user.id
    lang = db.get_lang(uid)
    fmt_p = f"{MAFIA_PREMIUM_FEE:,}".replace(",", " ")

    # Найти активный турнир где этот игрок участвует
    player_row = db.db_query(
        """SELECT mp.tournament_id FROM mafia_players mp
           JOIN mafia_tournament mt ON mt.id=mp.tournament_id
           WHERE mp.user_id=%s AND mt.status='waiting'
           ORDER BY mp.tournament_id DESC LIMIT 1""",
        (uid,), fetchone=True
    )

    if not player_row:
        await callback.answer(
            "❌ Вы не в активном наборе!" if lang == 'ru' else "❌ Siz faol ro'yxatda emassiz!",
            show_alert=True
        )
        return

    tid = player_row['tournament_id']
    b   = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(
        text=f"✨ Купить за {fmt_p} сум" if lang == 'ru' else f"✨ {fmt_p} so'm uchun sotib olish",
        callback_data=f"mafia_buy_premium:{tid}"
    ))
    b.row(InlineKeyboardButton(
        text="⬅️ Назад" if lang == 'ru' else "⬅️ Orqaga",
        callback_data="mafia_menu"
    ))

    text = (
        f"⚡ <b>Premium status — {fmt_p} сум</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"Вы получите <b>усиленную роль</b> с расширенными возможностями.\n\n"
        f"🎲 Роль назначается случайно из закрытого списка.\n"
        f"🔒 Список ролей не раскрывается.\n"
        f"✅ Действует только в текущей партии."
        if lang == 'ru' else
        f"⚡ <b>Premium status — {fmt_p} so'm</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"Siz <b>kuchaytirilgan rol</b> olasiz — kengaytirilgan imkoniyatlar bilan.\n\n"
        f"🎲 Rol yopiq ro'yxatdan tasodifiy belgilanadi.\n"
        f"🔒 Rollar ro'yxati oshkor etilmaydi.\n"
        f"✅ Faqat joriy partiyada amal qiladi."
    )
    try:
        await callback.message.edit_text(text, reply_markup=b.as_markup(), parse_mode="HTML")
    except:
        await callback.message.answer(text, reply_markup=b.as_markup(), parse_mode="HTML")
    await callback.answer()

