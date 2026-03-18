# handlers/broadcast.py — Рассылка (без изменений логики)

import asyncio
from aiogram import Router, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from db import db_query
from config import ADMIN_ID

router = Router()


class BroadcastState(StatesGroup):
    waiting_for_text = State()


@router.message(Command("allchat"))
async def start_broadcast(message: types.Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return
    await state.set_state(BroadcastState.waiting_for_text)
    await message.answer("✍️ <b>Напишите сообщение для рассылки всем пользователям.</b>", parse_mode="HTML")


@router.message(BroadcastState.waiting_for_text)
async def process_broadcast(message: types.Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return

    text = message.text
    users = db_query("SELECT id FROM users", fetchone=False)

    if not users:
        await message.answer("❌ База пользователей пуста.")
        await state.clear()
        return

    sent = 0
    failed = 0
    status_msg = await message.answer(f"🚀 Рассылка начата для {len(users)} пользователей...")

    for u in users:
        uid = u['id'] if isinstance(u, dict) else u[0]
        try:
            await message.bot.send_message(uid, text, parse_mode="HTML")
            sent += 1
            await asyncio.sleep(0.05)
        except Exception:
            failed += 1

    await status_msg.edit_text(
        f"✅ <b>Рассылка завершена!</b>\n\n"
        f"👤 Всего: {len(users)}\n"
        f"✔️ Доставлено: {sent}\n"
        f"✖️ Не удалось: {failed}",
        parse_mode="HTML"
    )
    await state.clear()
