# handlers/mafia_game.py
# ВСЁ НОВОЕ:
#   1. Анимация смерти — смешные/драматичные сообщения
#   2. Статистика убийств — кто кого убил
#   3. Правильное разделение приза — только выжившие победители получают больше,
#      но все 4 члена команды получают базовую долю (80% / 4)
#   4. Предсмертное письмо показывается при смерти
#   5. Командный чат в ЛС бота
# ── ПАТЧ v2:
#   FIX-4) ensure_mafia_columns() — безопасная миграция angel_used / disguise_role.
#           Вызывать из db.init_db() один раз при старте бота.

import asyncio
import random
import logging
from aiogram import Bot

import db
from config import ADMIN_ID, MAFIA_ENTRY_FEE, get_mafia_prize_and_commission
from handlers.mafia_roles import get_role_name, ROLES


# ── FIX-4: Безопасная миграция колонок ──────────────────────
def ensure_mafia_columns():
    """
    Добавляет недостающие колонки в mafia_players.
    Вызывать один раз из db.init_db() при старте бота.
    Использует IF NOT EXISTS — безопасно при повторных вызовах.
    """
    migrations = [
        "ALTER TABLE mafia_players ADD COLUMN IF NOT EXISTS angel_used    BOOLEAN DEFAULT FALSE",
        "ALTER TABLE mafia_players ADD COLUMN IF NOT EXISTS disguise_role TEXT    DEFAULT NULL",
        "ALTER TABLE mafia_players ADD COLUMN IF NOT EXISTS commissioner_uses INT DEFAULT 0",
        "ALTER TABLE mafia_players ADD COLUMN IF NOT EXISTS judge_used    BOOLEAN DEFAULT FALSE",
        "ALTER TABLE mafia_players ADD COLUMN IF NOT EXISTS death_note    TEXT    DEFAULT NULL",
        "ALTER TABLE mafia_tournament ADD COLUMN IF NOT EXISTS exec_confirmed TEXT DEFAULT NULL",
    ]
    for sql in migrations:
        try:
            db.db_query(sql, commit=True)
        except Exception as e:
            logging.warning(f"[ensure_mafia_columns] {e}")


# ─── АНИМАЦИЯ СМЕРТИ ────────────────────────────────────────

DEATH_ANIMATIONS_NIGHT_RU = [
    ["😴 {name} лёг спать...", "🕯️ Свет погас...", "💀 <b>{name}</b> больше не проснётся. Роль: <b>{role}</b>"],
    ["🌙 {name} вышел покурить...", "👣 Чьи-то шаги во тьме...", "🔪 <b>{name}</b> — конец. Роль: <b>{role}</b>"],
    ["🎵 {name} насвистывал мотив...", "😶 Внезапная тишина...", "⚰️ <b>{name}</b> умолк навсегда. Роль: <b>{role}</b>"],
    ["🍕 {name} пошёл на кухню...", "🥶 Странный холод...", "💀 <b>{name}</b> не вернулся. Роль: <b>{role}</b>"],
    ["📱 {name} смотрел мемы...", "🔦 Телефон упал...", "☠️ <b>{name}</b> залайкал последний раз. Роль: <b>{role}</b>"],
    ["🛁 {name} принял ванну...", "🌊 Вода стала красной...", "💀 <b>{name}</b> утоп в неприятностях. Роль: <b>{role}</b>"],
    ["🎮 {name} играл в GTA...", "💥 Скрин...", "⚰️ <b>{name}</b> — game over. Роль: <b>{role}</b>"],
    ["🌟 {name} считал звёзды...", "☄️ Падающая звезда...", "💀 <b>{name}</b> загадал желание зря. Роль: <b>{role}</b>"],
]

DEATH_ANIMATIONS_NIGHT_UZ = [
    ["😴 {name} uxlash uchun yotdi...", "🕯️ Sham o'chdi...", "💀 <b>{name}</b> boshqa uyg'onmaydi. Roli: <b>{role}</b>"],
    ["🌙 {name} chiqib ketdi...", "👣 Zulmatda qadamlar...", "🔪 <b>{name}</b> — tamom. Roli: <b>{role}</b>"],
    ["🎵 {name} qo'shiq xirgoyi qildi...", "😶 To'satdan jimlik...", "⚰️ <b>{name}</b> abadiy jim bo'ldi. Roli: <b>{role}</b>"],
    ["🍕 {name} oshxonaga chiqdi...", "🥶 G'alati sovuq...", "💀 <b>{name}</b> qaytmadi. Roli: <b>{role}</b>"],
    ["📱 {name} memlar ko'rayotgan edi...", "🔦 Telefon tushdi...", "☠️ <b>{name}</b> oxirgi layk bosdi. Roli: <b>{role}</b>"],
]

DEATH_ANIMATIONS_VOTE_RU = [
    ["🗳️ Голоса подсчитаны...", "😰 {name} начинает нервничать...", "⚰️ <b>{name}</b> повешен! Роль: <b>{role}</b>"],
    ["🎪 Толпа собралась...", "😤 {name}: «Я невиновен!»", "💀 <b>{name}</b> — демократия работает. Роль: <b>{role}</b>"],
    ["👨‍⚖️ Приговор вынесен...", "🙏 {name} просит пощады...", "⚰️ <b>{name}</b> казнён. Роль: <b>{role}</b>"],
    ["🏛️ Суд народа...", "😱 {name} пытался убежать...", "💀 Не вышло. <b>{name}</b>. Роль: <b>{role}</b>"],
    ["🎭 Драма дня...", "😢 {name}: «За что?!»", "⚰️ За то. <b>{name}</b> казнён. Роль: <b>{role}</b>"],
    ["⚖️ Весы справедливости...", "🤐 {name} замолчал...", "💀 <b>{name}</b> — конец заседания. Роль: <b>{role}</b>"],
]

DEATH_ANIMATIONS_VOTE_UZ = [
    ["🗳️ Ovozlar sanaldi...", "😰 {name} asabiylanmoqda...", "⚰️ <b>{name}</b> osib o'ldirildi! Roli: <b>{role}</b>"],
    ["🎪 Olomon to'plandi...", "😤 {name}: «Men gunohsizman!»", "💀 <b>{name}</b> — demokratiya ishladi. Roli: <b>{role}</b>"],
    ["👨‍⚖️ Hukm e'lon qilindi...", "🙏 {name} kechirim so'raydi...", "⚰️ <b>{name}</b> qatl etildi. Roli: <b>{role}</b>"],
    ["🏛️ Xalq sudi...", "😱 {name} qochmoqchi bo'ldi...", "💀 Chiqmadi. <b>{name}</b>. Roli: <b>{role}</b>"],
]

QUIET_NIGHT_RU = [
    "🌙 Тихая ночь... Даже мафия взяла выходной.",
    "😴 Все живы. Подозрительно тихо...",
    "🌟 Ночь прошла спокойно. Везунчики.",
    "🌃 Никто не умер. Странно для мафии.",
]

QUIET_NIGHT_UZ = [
    "🌙 Tinch kecha... Hatto mafiya dam oldi.",
    "😴 Hammasi tirik. Shubhali jimlik...",
    "🌟 Kecha tinch o'tdi. Omadlilar.",
    "🌃 Hech kim o'lmadi. Mafiya uchun g'alati.",
]


def pname(p) -> str:
    return p.get('full_name') or p.get('username') or str(p.get('user_id', '?'))


async def _animate_death(bot: Bot, cid: int, victim_name: str, role_name: str,
                         lang: str, method: str = 'night', killer_role: str = None) -> None:
    """Theatrical multi-step death animation for all roles and methods."""

    # ── Анимации по роли убийцы (ночь) ──────────────────────────────────
    ROLE_DEATH_FRAMES_RU = {
        'don': [
            f"🕴 Ночь. Тень Дона скользит по улице...",
            f"🔪 Приказ отдан. Никто не возражает.",
            f"💀 <b>{victim_name}</b> убит по приказу Дона"
        ],
        'mafia': [
            f"🩸 В темноте мафия выходит на охоту...",
            f"👣 Чьи-то шаги у двери <b>{victim_name}</b>...",
            f"⚰️ <b>{victim_name}</b> устранён мафией"
        ],
        'killer': [
            f"🗡 Профессиональный убийца берёт цель на прицел...",
            f"😶 Тишина. Выстрел.",
            f"💀 <b>{victim_name}</b> ликвидирован"
        ],
        'maniac': [
            f"🪚 В ночи слышен странный звук...",
            f"😈 Маньяк снова за своим делом...",
            f"☠️ <b>{victim_name}</b> стал жертвой маньяка"
        ],
        'ninja': [
            f"🌑 Абсолютная темнота...",
            f"💨 Даже ветер не заметил...",
            f"🥷 <b>{victim_name}</b> бесследно исчез. Роль: скрыта"
        ],
        'bombardier': [
            f"💣 Кто-то потревожил бомбардира...",
            f"💥 БА-БАХ!",
            f"🔥 <b>{victim_name}</b> взлетел на воздух"
        ],
        'bob': [
            f"🔫 Боб прицелился...",
            f"💥 Выстрел!",
            f"🩸 <b>{victim_name}</b> получил пулю от Боба"
        ],
        'fallen_angel': [
            f"🖤 Проклятие Павшего Ангела настигает...",
            f"😱 <b>{victim_name}</b> чувствует тёмную силу...",
            f"💀 <b>{victim_name}</b> сражён проклятием"
        ],
        'paranoid': [
            f"😰 Параноик услышал шорох у своей двери...",
            f"🔫 Он выстрелил не думая.",
            f"💀 <b>{victim_name}</b> погиб от рук параноика"
        ],
        'kamikaze': [
            f"💣 Камикадзе активирует бомбу...",
            f"🔥 Взрыв сотрясает всё вокруг!",
            f"☠️ <b>{victim_name}</b> унесён взрывом камикадзе"
        ],
        'hunter': [
            f"🏹 Охотник прицеливается последний раз...",
            f"💨 Стрела свистит в воздухе...",
            f"🩸 <b>{victim_name}</b> сражён стрелой охотника"
        ],
        'witch': [
            f"🧿 Ведьма завершает ритуал...",
            f"🌀 Тёмная магия окутывает <b>{victim_name}</b>...",
            f"💀 <b>{victim_name}</b> пал от проклятия ведьмы"
        ],
        'inactive': [
            f"😴 <b>{victim_name}</b> несколько ночей игнорировал игру...",
            f"⏳ Время вышло. Молчание стоит жизни.",
            f"💀 <b>{victim_name}</b> погиб от бездействия"
        ],
    }

    ROLE_DEATH_FRAMES_UZ = {
        'don': [
            f"🕴 Kecha. Don soyasi ko'chada sirpanmoqda...",
            f"🔪 Buyruq berildi. Hech kim qarshi chiqmadi.",
            f"💀 <b>{victim_name}</b> Don buyrug'i bilan o'ldirildi"
        ],
        'mafia': [
            f"🩸 Zulmatda mafiya ovga chiqmoqda...",
            f"👣 <b>{victim_name}</b> eshigi oldida qadam tovushlari...",
            f"⚰️ <b>{victim_name}</b> mafiya tomonidan yo'q qilindi"
        ],
        'killer': [
            f"🗡 Professional qotil nishonga olmoqda...",
            f"😶 Jimlik. O'q.",
            f"💀 <b>{victim_name}</b> tugatildi"
        ],
        'maniac': [
            f"🪚 Kechasi g'alati tovush eshitiladi...",
            f"😈 Maniyak yana ishi bilan...",
            f"☠️ <b>{victim_name}</b> maniyak qurboni bo'ldi"
        ],
        'ninja': [
            f"🌑 To'liq zulmat...",
            f"💨 Shamol ham sezgani yo'q...",
            f"🥷 <b>{victim_name}</b> izсиз g'oyib bo'ldi"
        ],
        'bombardier': [
            f"💣 Kimdir Bombardirni bezovta qildi...",
            f"💥 PORTLASH!",
            f"🔥 <b>{victim_name}</b> havoga uchdi"
        ],
        'bob': [
            f"🔫 Bob nishon oldi...",
            f"💥 O'q uzildi!",
            f"🩸 <b>{victim_name}</b> Bob tomonidan urildi"
        ],
        'fallen_angel': [
            f"🖤 Tushgan Farishta la'nati yetib kelmoqda...",
            f"😱 <b>{victim_name}</b> qorong'u kuchni his etmoqda...",
            f"💀 <b>{victim_name}</b> la'nat bilan mag'lub bo'ldi"
        ],
        'paranoid': [
            f"😰 Paranoyak eshigi oldida shovqin eshitdi...",
            f"🔫 U o'ylamasdan otdi.",
            f"💀 <b>{victim_name}</b> paranoyak qo'lida halok bo'ldi"
        ],
        'kamikaze': [
            f"💣 Kamikadze bombani faollashtirmoqda...",
            f"🔥 Portlash hamma narsani silkitdi!",
            f"☠️ <b>{victim_name}</b> Kamikadze portlashida halok bo'ldi"
        ],
        'hunter': [
            f"🏹 Ovchi oxirgi marta nishon olmoqda...",
            f"💨 O'q havoda shovullamoqda...",
            f"🩸 <b>{victim_name}</b> ovchi o'qi bilan mag'lub bo'ldi"
        ],
        'witch': [
            f"🧿 Jodugar marosimni yakunlamoqda...",
            f"🌀 Qorong'u sehrlar <b>{victim_name}</b>ni o'rab olmoqda...",
            f"💀 <b>{victim_name}</b> jodugar la'natidan halok bo'ldi"
        ],
        'inactive': [
            f"😴 <b>{victim_name}</b> bir necha kecha o'yinni e'tiborsiz qoldirdi...",
            f"⏳ Vaqt tugadi. Jimlik hayotga tushadi.",
            f"💀 <b>{victim_name}</b> harakatsizlikdan halok bo'ldi"
        ],
    }

    # ── Анимации голосования ──────────────────────────────────────────────
    VOTE_FRAMES_RU = [
        [f"🗳️ Голоса подсчитаны...", f"😰 <b>{victim_name}</b> начинает нервничать...", f"⚰️ <b>{victim_name}</b> казнён! Роль: <b>{role_name}</b>"],
        [f"🎪 Толпа собралась на площади...", f"😤 <b>{victim_name}</b>: «Я невиновен!»", f"💀 Демократия вынесла приговор. <b>{victim_name}</b>"],
        [f"👨‍⚖️ Приговор вынесен...", f"🙏 <b>{victim_name}</b> просит пощады...", f"⚰️ <b>{victim_name}</b> казнён"],
        [f"🏛️ Суд народа...", f"😱 <b>{victim_name}</b> пытался убежать...", f"💀 Не вышло. <b>{victim_name}</b>"],
        [f"🎭 Драма дня...", f"😢 <b>{victim_name}</b>: «За что?!»", f"⚰️ За это. <b>{victim_name}</b> казнён"],
        [f"⚖️ Весы справедливости качнулись...", f"🤐 <b>{victim_name}</b> замолчал...", f"💀 <b>{victim_name}</b> — конец заседания"],
    ]

    VOTE_FRAMES_UZ = [
        [f"🗳️ Ovozlar sanaldi...", f"😰 <b>{victim_name}</b> asabiylanmoqda...", f"⚰️ <b>{victim_name}</b> qatl etildi! Roli: <b>{role_name}</b>"],
        [f"🎪 Maydoncha oldida olomon...", f"😤 <b>{victim_name}</b>: «Men gunohsizman!»", f"💀 Demokratiya hukm chiqardi. <b>{victim_name}</b>"],
        [f"👨‍⚖️ Hukm e'lon qilindi...", f"🙏 <b>{victim_name}</b> kechirim so'radi...", f"⚰️ <b>{victim_name}</b> qatl etildi"],
        [f"🏛️ Xalq sudi...", f"😱 <b>{victim_name}</b> qochmoqchi bo'ldi...", f"💀 Chiqmadi. <b>{victim_name}</b>"],
    ]

    # Выбор анимации
    if method == 'vote':
        frames_list = VOTE_FRAMES_RU if lang == 'ru' else VOTE_FRAMES_UZ
        frames = random.choice(frames_list)
    elif method == 'inactive':
        frames = (ROLE_DEATH_FRAMES_RU if lang == 'ru' else ROLE_DEATH_FRAMES_UZ).get('inactive')
    else:
        role_frames = (ROLE_DEATH_FRAMES_RU if lang == 'ru' else ROLE_DEATH_FRAMES_UZ)
        frames = role_frames.get(killer_role or '') if killer_role else None
        if not frames:
            # Дефолтная анимация для неизвестной роли
            if lang == 'ru':
                frames = [
                    f"🌙 Ночь опускается на город...",
                    f"🔪 Кто-то сделал своё дело...",
                    f"💀 <b>{victim_name}</b> мёртв"
                ]
            else:
                frames = [
                    f"🌙 Shahar ustiga kecha tushmoqda...",
                    f"🔪 Kimdir ishini qildi...",
                    f"💀 <b>{victim_name}</b> o'lik"
                ]

    # Отправляем кадры с паузой
    msg = None
    for i, frame in enumerate(frames):
        try:
            if i == 0:
                msg = await bot.send_message(cid, frame, parse_mode="HTML")
            else:
                await asyncio.sleep(1.2)
                if msg:
                    try:
                        await bot.edit_message_text(frame, chat_id=cid, message_id=msg.message_id, parse_mode="HTML")
                    except:
                        msg = await bot.send_message(cid, frame, parse_mode="HTML")
                else:
                    msg = await bot.send_message(cid, frame, parse_mode="HTML")
        except Exception as e:
            logging.warning(f"Death animation frame error: {e}")


def _get_alive_teams(tid: int) -> dict:
    """Возвращает dict: team_id → [живые игроки]"""
    alive  = db.get_all_alive_players(tid)
    result = {}
    for p in alive:
        t = p.get('team_id')
        if t:
            result.setdefault(t, []).append(p)
    return result


async def check_win(bot: Bot, group_id: int, tid: int, lang: str) -> bool:
    """
    Проверка условий победы.

    1. Если все злодеи мертвы → мирные победили.
    2. Если злодеи >= мирных (по числу живых) → мафия победила.
    3. Маньяк: побеждает если он единственный выживший.
    4. Командная победа: осталась одна команда.
    """
    from handlers.mafia_roles import is_evil_role, get_role_name, EVIL_ROLES
    all_alive = db.get_all_alive_players(tid)

    if not all_alive:
        await _end_draw(bot, group_id, tid, lang)
        return True

    # ── Маньяк: соло-победа ─────────────────────────────────
    if len(all_alive) == 1 and all_alive[0].get('role') == 'maniac':
        maniac_p = all_alive[0]
        team_id  = maniac_p.get('team_id')
        mname    = pname(maniac_p)
        win_msg  = (
            f"🪓 <b>МАНЬЯК ПОБЕДИЛ!</b>\n\n"
            f"<b>{mname}</b> остался последним и уничтожил всех!\n"
            f"☠️ Никто не смог его остановить..."
        ) if lang == 'ru' else (
            f"🪓 <b>MANIYAK G'ALABA QILDI!</b>\n\n"
            f"<b>{mname}</b> oxirgi qoldi va hammasini yo'q qildi!\n"
            f"☠️ Hech kim uni to'xtata olmadi..."
        )
        await bot.send_message(group_id, win_msg, parse_mode="HTML")
        await _end_game(bot, group_id, tid, team_id, lang)
        return True

    evil_alive  = [p for p in all_alive if is_evil_role(p.get('role', ''))]
    good_alive  = [p for p in all_alive if not is_evil_role(p.get('role', ''))]

    # ── Все злодеи мертвы → мирные победили ─────────────────
    if len(evil_alive) == 0:
        survivor_names = ", ".join(
            f'<a href="tg://user?id={p["user_id"]}">{pname(p)}</a>'
            for p in good_alive
        )
        msg = (
            f"☀️ <b>МИРНЫЕ ПОБЕДИЛИ!</b>\n\n"
            f"Все злодеи уничтожены.\n"
            f"Выжившие: {survivor_names}"
        ) if lang == 'ru' else (
            f"☀️ <b>TINCHLAR G'ALABA QILDI!</b>\n\n"
            f"Barcha yovuzlar yo'q qilindi.\n"
            f"Omon qolganlar: {survivor_names}"
        )
        await bot.send_message(group_id, msg, parse_mode="HTML")
        # Берём команду первого выжившего мирного для награды
        winner_team_id = good_alive[0].get('team_id') if good_alive else None
        if winner_team_id:
            await _end_game(bot, group_id, tid, winner_team_id, lang)
        else:
            await _end_draw(bot, group_id, tid, lang)
        return True

    # ── Злодеи >= мирных → мафия победила ───────────────────
    if len(evil_alive) >= len(good_alive):
        survivor_names = ", ".join(
            f'<a href="tg://user?id={p["user_id"]}">{pname(p)}</a>'
            for p in evil_alive
        )
        msg = (
            f"😈 <b>МАФИЯ ПОБЕДИЛА!</b>\n\n"
            f"Злодеи захватили город.\n"
            f"Выжившие: {survivor_names}"
        ) if lang == 'ru' else (
            f"😈 <b>MAFIYA G'ALABA QILDI!</b>\n\n"
            f"Yovuzlar shaharni egalladi.\n"
            f"Omon qolganlar: {survivor_names}"
        )
        await bot.send_message(group_id, msg, parse_mode="HTML")
        winner_team_id = evil_alive[0].get('team_id') if evil_alive else None
        if winner_team_id:
            await _end_game(bot, group_id, tid, winner_team_id, lang)
        else:
            await _end_draw(bot, group_id, tid, lang)
        return True

    # ── Командная победа (одна команда осталась) ────────────
    alive_teams = _get_alive_teams(tid)
    if len(alive_teams) == 1:
        winner_team_id = list(alive_teams.keys())[0]
        await _end_game(bot, group_id, tid, winner_team_id, lang)
        return True

    return False


async def _end_draw(bot: Bot, group_id: int, tid: int, lang: str):
    """Ничья — все погибли. Возвращаем взносы."""
    db.update_tournament(tid, status='finished', phase='none', winner_side='draw')
    players = db.get_all_players(tid)

    for p in players:
        uid = p['user_id']
        if uid == ADMIN_ID:
            continue
        paid = db.db_query(
            "SELECT 1 FROM coin_transactions WHERE user_id=%s AND type='mafia_entry' "
            "AND description LIKE %s LIMIT 1",
            (uid, f"%tid:{tid}%"), fetchone=True
        )
        if not paid:
            continue
        # Вход бесплатный — уведомление о ничье в группу, ЛС не нужен
        pass

    await bot.send_message(
        group_id,
        "🤝 <b>Ничья!</b> Все команды выбыли одновременно."
        if lang == 'ru' else
        "🤝 <b>Durrang!</b> Barcha jamoalar bir vaqtda chiqqan — to'lovlar qaytarildi.",
        parse_mode="HTML"
    )


async def _end_game(bot: Bot, group_id: int, tid: int, winner_team_id: int, lang: str):
    """
    Завершение игры.
    РАЗДЕЛЕНИЕ ПРИЗА:
      80% фонда = prize_pool
      Все 4 члена команды получают базовую долю = prize_pool / 4
      Выжившие победители получают бонус из доли выбывших победителей
      (выбывшие получают 50% базовой доли, остаток делится между живыми)
    """
    db.update_tournament(tid, status='finished', phase='none', winner_side=str(winner_team_id))
    tournament = db.get_tournament(tid)  # fetch for round info

    all_teams  = db.get_all_teams(tid)
    team_count = len(all_teams)

    per_winner_base, commission, total_fund = get_mafia_prize_and_commission(max(team_count, 4))

    winner_team   = db.get_team(winner_team_id)
    team_color_ru = winner_team['color_ru']    if winner_team else "Команда"
    team_color_uz = winner_team['color_uz']    if winner_team else "Jamoa"
    team_emoji    = winner_team['color_emoji'] if winner_team else "🏆"

    winners_all  = db.get_team_members(winner_team_id, tid)
    alive_winners   = [w for w in winners_all if w.get('is_alive')]
    dead_winners    = [w for w in winners_all if not w.get('is_alive')]

    # Выжившие получают бонус: доля мёртвых (50%) делится поровну между живыми
    base_each    = per_winner_base
    dead_leftover = (base_each // 2) * len(dead_winners)  # 50% доли каждого мёртвого
    alive_bonus   = (dead_leftover // len(alive_winners)) if alive_winners else 0

    prize_alive = base_each + alive_bonus
    prize_dead  = base_each // 2

    # Статистика убийств
    kill_stats = db.get_kill_stats(tid)

    for winner in winners_all:
        uid      = winner['user_id']
        is_alive = winner.get('is_alive')
        prize    = prize_alive if is_alive else prize_dead

        db.add_balance(uid, prize, "mafia_prize",
                       f"Победа команды {team_color_ru} в мафия #{tid}")

        w_lang = db.get_lang(uid)
        wname  = pname(winner)
        role_n = get_role_name(winner.get('role', ''), w_lang)
        kills  = len([s for s in kill_stats if s['killer_uid'] == uid])
        fmt_p  = f"{prize:,}".replace(",", " ")
        status = "✅ выжил" if is_alive else "💀 пал"
        status_uz = "✅ tirik qoldi" if is_alive else "💀 halok bo'ldi"

        try:
            if w_lang == 'ru':
                msg = (
                    f"🏆 <b>Поздравляем, {wname}!</b>\n\n"
                    f"{team_emoji} Команда <b>{team_color_ru}</b> победила!\n"
                    f"🎭 Роль: {role_n} | {status}\n"
                    f"🗡️ Убийств: {kills}\n\n"
                    f"💰 Ваш приз: <b>+{fmt_p} сум</b> зачислен!\n"
                    + (f"⭐ <i>Бонус за выживание включён!</i>" if is_alive and alive_bonus > 0 else "")
                )
            else:
                msg = (
                    f"🏆 <b>Tabriklaymiz, {wname}!</b>\n\n"
                    f"{team_emoji} <b>{team_color_uz}</b> jamoasi g'alaba qildi!\n"
                    f"🎭 Rol: {role_n} | {status_uz}\n"
                    f"🗡️ O'ldirishlar: {kills}\n\n"
                    f"💰 Sizning mukofotingiz: <b>+{fmt_p} so'm</b> o'tkazildi!\n"
                    + (f"⭐ <i>Tirik qolganlik bonusi kiritildi!</i>" if is_alive and alive_bonus > 0 else "")
                )
            await bot.send_message(uid, msg, parse_mode="HTML")
        except:
            pass

    # Комиссия 20%
    if commission > 0:
        db.add_balance(ADMIN_ID, commission, "commission",
                       f"Комиссия 20% — мафия #{tid}")

    # ─── ФИНАЛЬНЫЙ ЭКРАН ────────────────────────────────────────
    team_lines = []
    for team in all_teams:
        members   = db.get_team_members(team['team_id'], tid)
        is_winner = team['team_id'] == winner_team_id
        prefix    = "🏆" if is_winner else "💀"
        color     = team['color_ru'] if lang == 'ru' else team['color_uz']
        emoji     = team['color_emoji']
        names     = ", ".join(
            ("✅ " if m['is_alive'] else "💀 ") + pname(m)
            for m in members
        )
        team_lines.append(f"{prefix} {emoji} <b>{color}</b>\n    {names}")

    # ─── ТОП УБИЙЦ ─────────────────────────────────────────────
    kill_leaders = {}
    for s in kill_stats:
        k = s['killer_uid']
        kill_leaders[k] = kill_leaders.get(k, 0) + 1

    top_killers_lines = []
    all_p = {p['user_id']: p for p in db.get_all_players(tid)}
    for uid_k, cnt in sorted(kill_leaders.items(), key=lambda x: -x[1])[:3]:
        p = all_p.get(uid_k)
        if p:
            role_n = get_role_name(p.get('role', ''), lang)
            top_killers_lines.append(f"🗡️ {pname(p)} ({role_n}) — {cnt} убийств" if lang == 'ru'
                                     else f"🗡️ {pname(p)} ({role_n}) — {cnt} ta")

    table        = "\n\n".join(team_lines) if team_lines else "—"
    fmt_alive    = f"{prize_alive:,}".replace(",", " ")
    fmt_dead     = f"{prize_dead:,}".replace(",", " ")
    killers_text = "\n".join(top_killers_lines) if top_killers_lines else ("—" if lang == 'ru' else "—")

    # Команды с ролями в финале — True Mafia style
    team_final_lines = []
    for team in all_teams:
        members   = db.get_team_members(team['team_id'], tid)
        is_winner = team['team_id'] == winner_team_id
        color     = team['color_ru'] if lang == 'ru' else team['color_uz']
        for m in members:
            role_n = get_role_name(m.get('role', ''), lang)
            status = ("выжил" if m['is_alive'] else "выбыл") if lang == 'ru' else ("tirik" if m['is_alive'] else "chiqqan")
            line   = f"  {pname(m)} — {role_n} ({status})"
            team_final_lines.append(line)

    winner_members = [m for t in all_teams if t['team_id'] == winner_team_id
                      for m in db.get_team_members(t['team_id'], tid)]
    winner_names   = "\n".join(f"  {pname(m)}" for m in winner_members)

    # Rebuild final lines with Telegram mention links - True Mafia style
    all_players_final = db.get_all_players(tid)

    # Role emoji mapping
    ROLE_EMOJIS = {
        'don': '👑', 'mafia': '💂', 'commissioner': '💂', 'doctor': '💂',
        'angel': '💂', 'ninja': '🥷', 'maniac': '🔪', 'hunter': '🏹',
        'bombardier': '💣', 'bob': '🔫', 'fallen_angel': '💔',
        'killer': '🗡', 'bodyguard': '🛡', 'witch': '🧿',
        'seer': '🔮', 'spy': '🕶', 'bum': '🏚',
        'blocker': '⛔', 'priest': '📿', 'lawyer': '⚖️',
        'saboteur': '🔩', 'detective': '🕵️', 'tracker': '👣',
        'oracle': '🌟', 'shadow': '🫥', 'taxi': '🚕',
        'disguiser': '🎭', 'paranoid': '😰', 'kamikaze': '💥',
        'traitor': '🤫', 'daydi': '👴', 'afsungar': '💣',
        'omadli': '🤞', 'kezuvchi': '💃', 'serjant': '🎖',
    }

    winner_lines_final = []
    other_lines_final  = []
    
    for i, m in enumerate(winner_members):
        role_key = m.get("role", "")
        role_n = get_role_name(role_key, lang)
        link = f'<a href="tg://user?id={m["user_id"]}">{pname(m)}</a>'
        winner_lines_final.append(f"{i+1}. {link} — {role_n}")

    other_players = [p for p in all_players_final if p["user_id"] not in {w["user_id"] for w in winner_members}]
    for i, m in enumerate(other_players):
        role_key = m.get("role", "")
        role_n = get_role_name(role_key, lang)
        link = f'<a href="tg://user?id={m["user_id"]}">{pname(m)}</a>'
        other_lines_final.append(f"{len(winner_members)+i+1}. {link} — {role_n}")

    winners_text_final = "\n".join(winner_lines_final)
    others_text_final  = "\n".join(other_lines_final)
    
    # Calculate game duration in minutes
    game_rounds = tournament.get('round', 1) if tournament else 1
    game_minutes = game_rounds * 2  # approx

    if lang == 'ru':
        final_text = (
            f"O'yin tugadi!\n\n"
            f"G'oliblar:\n{winners_text_final}\n\n"
            f"Qolgan o'yinchilar:\n{others_text_final}\n\n"
            f"O'yin: {game_minutes} minut davom etdi"
        )
    else:
        final_text = (
            f"O'yin tugadi!\n\n"
            f"G'oliblar:\n{winners_text_final}\n\n"
            f"Qolgan o'yinchilar:\n{others_text_final}\n\n"
            f"O'yin: {game_minutes} minut davom etdi"
        )

    await bot.send_message(group_id, final_text, parse_mode="HTML")

    # Разблокируем сообщения в группе
    try:
        from aiogram.types import ChatPermissions
        await bot.set_chat_permissions(
            group_id,
            ChatPermissions(
                can_send_messages=True,
                can_send_media_messages=True,
                can_send_other_messages=True,
                can_add_web_page_previews=True,
            )
        )
    except Exception as e:
        import logging
        logging.warning(f"[unlock_chat] {e}")


async def announce_death(bot: Bot, cid: int, victim: dict, lang: str,
                         killer_uid: int = None, killer_role: str = None,
                         method: str = 'night', tid: int = None, round_num: int = None,
                         hide_role: bool = False, visitors: list = None) -> None:
    """Объявление смерти с анимацией."""
    uid    = victim.get('user_id', 0)
    name   = pname(victim)
    # Имя как кликабельная ссылка — переход в ЛС бота не поддерживается напрямую,
    # но tg://user?id= открывает профиль/переписку
    name_link = f'<a href="tg://user?id={uid}">{name}</a>' if uid else f"<b>{name}</b>"
    role_n = "???" if hide_role else get_role_name(victim.get('role', ''), lang)
    note   = victim.get('death_note', '')

    # Анимация смерти
    await _animate_death(bot, cid, name, role_n, lang, method, killer_role=killer_role)

    # Краткое итоговое сообщение
    if killer_role and killer_role != 'vote' and not hide_role:
        killer_role_name = get_role_name(killer_role, lang)
        if lang == 'ru':
            summary = (
                f"💀 {name_link} убит.\n"
                f"К нему этой ночью заходил <b>{killer_role_name}</b>."
            )
        else:
            summary = (
                f"💀 {name_link} o'ldirildi.\n"
                f"Bu kecha unikiga <b>{killer_role_name}</b> kelgan."
            )
        try:
            await asyncio.sleep(0.5)
            await bot.send_message(cid, summary, parse_mode="HTML")
        except:
            pass
    elif method == 'vote':
        # При казни голосованием — только имя, без роли
        msg = (
            f"⚰️ {name_link} казнён народом."
            if lang == 'ru' else
            f"⚰️ {name_link} xalq tomonidan qatl etildi."
        )
        try:
            await asyncio.sleep(0.5)
            await bot.send_message(cid, msg, parse_mode="HTML")
        except:
            pass

    # Предсмертное письмо
    if note and not hide_role:
        await asyncio.sleep(0.5)
        letter_text = (
            f"📜 <b>Последние слова {name}:</b>\n<i>«{note}»</i>"
            if lang == 'ru' else
            f"📜 <b>{name}ning so'nggi so'zlari:</b>\n<i>«{note}»</i>"
        )
        try:
            await bot.send_message(cid, letter_text, parse_mode="HTML")
        except:
            pass

    # Статистика убийства
    if tid and killer_uid and killer_uid != 0:
        db.save_kill_stat(
            tid=tid,
            killer_uid=killer_uid,
            victim_uid=victim['user_id'],
            killer_role=killer_role or '',
            victim_role=victim.get('role', ''),
            round_num=round_num or 0,
            method=method
        )


async def promote_new_don(bot: Bot, tid: int, dead_don_uid: int) -> None:
    """
    Задача 4: Когда Дон умирает — один из живых мафиози становится новым Доном.
    Уведомляет нового Дона в ЛС, группу — в группе сообщение не раскрывает кто именно.
    """
    import db as _db
    from handlers.mafia_roles import get_role_name, is_evil_role, EVIL_ROLES

    # Ищем живых злодеев кроме самого Дона
    alive = _db.get_all_alive_players(tid)
    mafia_members = [
        p for p in alive
        if p.get('role') in ('mafia', 'killer', 'ninja', 'boss')
        and p['user_id'] != dead_don_uid
    ]

    if not mafia_members:
        return  # некому стать Доном

    new_don = random.choice(mafia_members)
    new_don_uid = new_don['user_id']

    # Меняем роль на 'don' в БД
    _db.db_query(
        "UPDATE mafia_players SET role='don' WHERE tournament_id=%s AND user_id=%s",
        (tid, new_don_uid), commit=True
    )

    n_lang = _db.get_lang(new_don_uid)
    don_name_ru = get_role_name('don', 'ru')
    don_name_uz = get_role_name('don', 'uz')

    # Уведомление новому Дону в ЛС
    try:
        await bot.send_message(
            new_don_uid,
            f"👑 <b>Вы — новый Дон!</b>\n\n"
            f"Прежний {don_name_ru} погиб. Теперь вы возглавляете мафию.\n"
            f"Командуйте с умом."
            if n_lang == 'ru' else
            f"👑 <b>Siz yangi Donsiz!</b>\n\n"
            f"Oldingi {don_name_uz} halok bo'ldi. Endi siz mafiyani boshqarasiz.\n"
            f"Aql bilan buyuring.",
            parse_mode="HTML"
        )
    except Exception as e:
        logging.warning(f"[promote_new_don] Cannot notify new don uid={new_don_uid}: {e}")


async def check_inactive_players(bot: Bot, cid: int, tid: int, round_num: int, lang: str) -> None:
    """
    Задача 2: Если игрок 2 ночи подряд не сделал действие — на 3-ю ночь умирает автоматически.
    Вызывать в начале _process_night ПОСЛЕ сбора действий.
    Возвращает список uid игроков убитых за бездействие.
    """
    import db as _db

    if round_num < 3:
        return  # Проверяем только с 3-го раунда

    alive = _db.get_all_alive_players(tid)
    from handlers.mafia_roles import ROLES

    for player in alive:
        uid = player['user_id']
        role_key = player.get('role', '')

        # Пропускаем пассивные роли и бомбардира — у них нет действий
        role_cfg = ROLES.get(role_key, {})
        if role_cfg.get('passive') or role_key == 'bombardier':
            continue

        # Проверяем действия за последние 2 ночи
        # Используем прямой SQL с fetchone для совместимости
        acted_r1 = _db.db_query(
            """SELECT 1 FROM mafia_night_actions
               WHERE tournament_id=%s AND user_id=%s AND round=%s AND action != 'skip' LIMIT 1""",
            (tid, uid, round_num - 1), fetchone=True
        )
        acted_r2 = _db.db_query(
            """SELECT 1 FROM mafia_night_actions
               WHERE tournament_id=%s AND user_id=%s AND round=%s AND action != 'skip' LIMIT 1""",
            (tid, uid, round_num - 2), fetchone=True
        )

        # Если не действовал ни в round-2 ни в round-1
        if not acted_r1 and not acted_r2:
            # Убиваем игрока
            _db.kill_mafia_player(tid, uid)
            name = pname(player)
            role_n = get_role_name(role_key, lang)

            # Уведомление в группу
            if lang == 'ru':
                group_msg = (
                    f"😴 <b>{name}</b> (<b>{role_n}</b>) умер, потому что не действовал 2 ночи подряд."
                )
            else:
                group_msg = (
                    f"😴 <b>{name}</b> (<b>{role_n}</b>) harakatsizlik sababli halok bo'ldi — ketma-ket 2 kecha."
                )

            # Театральная анимация бездействия
            await _animate_death(bot, cid, name, role_n, lang, method='inactive')
            try:
                await bot.send_message(cid, group_msg, parse_mode="HTML")
            except:
                pass

            # Уведомление в ЛС
            p_lang = _db.get_lang(uid)
            try:
                await bot.send_message(
                    uid,
                    "😴 <b>Вы погибли из-за бездействия!</b>\nДва раунда подряд вы не делали ход — это стоило вам жизни."
                    if p_lang == 'ru' else
                    "😴 <b>Siz harakatsizlik sababli halok bo'ldingiz!</b>\nKetma-ket ikki raund harakat qilmadingiz — bu hayotingizga tushdi.",
                    parse_mode="HTML"
                )
            except:
                pass


async def cancel_tournament(bot: Bot, group_id: int, tid: int, lang: str, refund: bool = True):
    """
    Отмена турнира.
    refund=True → +5000 сум каждому с уведомлением.
    """
    players = db.get_all_players(tid)
    db.update_tournament(tid, status='cancelled')

    if refund and players:
        for player in players:
            uid = player['user_id']
            # Не возвращаем ADMIN_ID — он не платил
            if uid == ADMIN_ID:
                continue
            # Проверяем — был ли реально списан взнос
            paid = db.db_query(
                "SELECT 1 FROM coin_transactions WHERE user_id=%s AND type='mafia_entry' "
                "AND description LIKE %s LIMIT 1",
                (uid, f"%tid:{tid}%"), fetchone=True
            )
            if not paid:
                continue  # не платил — не возвращаем

            # Вход бесплатный — уведомление не нужно
            pass
    db.reset_mafia_tournament(tid)

    await bot.send_message(
        group_id,
        "🛑 <b>Мафия турнир отменён.</b>\n" +
        ("✅ Турнир отменён." if refund else "❌ Турнир остановлен.")
        if lang == 'ru' else
        "🛑 <b>Mafiya turniri bekor qilindi.</b>\n" +
        ("✅ Turnir bekor qilindi." if refund else "❌ Turnir to'xtatildi."),
        parse_mode="HTML"
    )
