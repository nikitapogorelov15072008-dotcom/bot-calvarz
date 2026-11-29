import asyncio
import logging
import os
import sqlite3
from datetime import datetime, timezone

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    Message, CallbackQuery, ReplyKeyboardMarkup, KeyboardButton,
    InlineKeyboardMarkup, InlineKeyboardButton
)

# Настройки задаются в панели хостинга (Environment Variables).
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
REWARD_AMOUNT = os.getenv("REWARD_AMOUNT", "10")
REWARD_CURRENCY = os.getenv("REWARD_CURRENCY", "игровой валюты Arizona RP")
BOT_TITLE = os.getenv("BOT_TITLE", "Calvarz")
DB_PATH = os.getenv("DB_PATH", "calvarz.sqlite3")

if not BOT_TOKEN:
    raise RuntimeError("Не задана переменная BOT_TOKEN в настройках хостинга.")
if ADMIN_ID <= 0:
    raise RuntimeError("Не задана переменная ADMIN_ID: укажите числовой Telegram ID администратора.")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s"
)
log = logging.getLogger("calvarz")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()


class ApplicationForm(StatesGroup):
    waiting_for_screenshot = State()
    waiting_for_nickname = State()


def connect_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with connect_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS applications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                username TEXT,
                first_name TEXT,
                nickname TEXT NOT NULL,
                photo_id TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                reviewed_at TEXT
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_applications_user_status
            ON applications(user_id, status)
        """)


def main_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="🎁 Получить")]],
        resize_keyboard=True
    )


def review_keyboard(app_id: int):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Одобрить", callback_data=f"app:approve:{app_id}"),
        InlineKeyboardButton(text="❌ Отклонить", callback_data=f"app:reject:{app_id}")
    ]])


async def send_welcome(message: Message):
    await message.answer(
        f"Привет! Этот бот создан для упрощения выдачи реферального бонуса от {BOT_TITLE} 🤍\n\n"
        "Нажми «🎁 Получить», чтобы подать заявку.",
        reply_markup=main_keyboard()
    )


@dp.message(CommandStart())
async def start_handler(message: Message, state: FSMContext):
    await state.clear()
    await send_welcome(message)


@dp.message(Command("cancel"))
async def cancel_handler(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Заявка отменена. Если захочешь начать заново, нажми «🎁 Получить».",
                         reply_markup=main_keyboard())


@dp.message(Command("admin"))
async def admin_handler(message: Message):
    if message.from_user.id != ADMIN_ID:
        await message.answer("Эта команда доступна только администратору.")
        return
    with connect_db() as conn:
        pending = conn.execute(
            "SELECT COUNT(*) AS n FROM applications WHERE status='pending'"
        ).fetchone()["n"]
        approved = conn.execute(
            "SELECT COUNT(*) AS n FROM applications WHERE status='approved'"
        ).fetchone()["n"]
        rejected = conn.execute(
            "SELECT COUNT(*) AS n FROM applications WHERE status='rejected'"
        ).fetchone()["n"]
        latest = conn.execute(
            "SELECT id, nickname, user_id, created_at FROM applications "
            "WHERE status='pending' ORDER BY id DESC LIMIT 10"
        ).fetchall()

    await message.answer(
        f"🛠 Панель администратора\n\n"
        f"⏳ Ожидают: {pending}\n✅ Одобрено: {approved}\n❌ Отклонено: {rejected}"
    )
    if not latest:
        await message.answer("Новых заявок нет.")
        return
    for row in latest:
        await message.answer(
            f"Заявка #{row['id']}\n"
            f"Игровой ник: {row['nickname']}\n"
            f"Telegram ID: {row['user_id']}\n"
            f"Дата: {row['created_at']}"
        )


@dp.message(F.text == "🎁 Получить")
async def begin_application(message: Message, state: FSMContext):
    user_id = message.from_user.id
    with connect_db() as conn:
        existing = conn.execute(
            "SELECT id FROM applications WHERE user_id=? AND status='pending' LIMIT 1",
            (user_id,)
        ).fetchone()
    if existing:
        await message.answer(
            f"У тебя уже есть заявка №{existing['id']} на проверке. Дождись ответа администратора."
        )
        return

    await state.clear()
    await state.set_state(ApplicationForm.waiting_for_screenshot)
    await message.answer(
        "⚙️ Отправь скриншот или фото, где видно, что введён промокод:\n"
        "/settings → Система промокодов → Активация.\n\n"
        "На скриншоте должно быть видно успешное введение промокода. "
        "Сначала отправь скриншот, затем я попрошу игровой ник."
    )


@dp.message(ApplicationForm.waiting_for_screenshot, F.photo)
async def receive_screenshot(message: Message, state: FSMContext):
    photo_id = message.photo[-1].file_id
    await state.update_data(photo_id=photo_id)
    await state.set_state(ApplicationForm.waiting_for_nickname)
    await message.answer(
        "📸 Скриншот получен!\n\nТеперь отправь свой игровой ник Arizona RP одним текстовым сообщением."
    )


@dp.message(ApplicationForm.waiting_for_screenshot)
async def screenshot_required(message: Message):
    await message.answer("Пожалуйста, отправь скриншот именно как фотографию. Для отмены напиши /cancel.")


@dp.message(ApplicationForm.waiting_for_nickname)
async def receive_nickname(message: Message, state: FSMContext):
    nickname = (message.text or "").strip()
    if not nickname or nickname.startswith("/"):
        await message.answer("Отправь игровой ник обычным текстом. Для отмены напиши /cancel.")
        return
    if len(nickname) > 64:
        await message.answer("Ник слишком длинный. Отправь игровой ник ещё раз (до 64 символов).")
        return

    data = await state.get_data()
    user = message.from_user
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    with connect_db() as conn:
        cur = conn.execute(
            """INSERT INTO applications
            (user_id, username, first_name, nickname, photo_id, status, created_at)
            VALUES (?, ?, ?, ?, ?, 'pending', ?)""",
            (user.id, user.username, user.first_name, nickname, data["photo_id"], created_at)
        )
        app_id = cur.lastrowid

    username_text = f"@{user.username}" if user.username else "не указан"
    admin_caption = (
        f"🆕 Заявка №{app_id}\n\n"
        f"🎮 Игровой ник: {nickname}\n"
        f"👤 Telegram: {username_text}\n"
        f"🆔 Telegram ID: {user.id}\n"
        f"🕒 Дата: {created_at}\n"
        "Статус: ⏳ ожидает проверки"
    )
    try:
        await bot.send_photo(
            chat_id=ADMIN_ID,
            photo=data["photo_id"],
            caption=admin_caption,
            reply_markup=review_keyboard(app_id)
        )
    except Exception:
        log.exception("Не удалось отправить заявку администратору")
        await message.answer(
            "Заявка сохранена, но не удалось уведомить администратора. "
            "Попробуй позже или свяжись с ним напрямую."
        )
        await state.clear()
        return

    await state.clear()
    await message.answer(
        f"✅ Заявка №{app_id} отправлена администратору!\n"
        "Когда её проверят, я сообщу тебе результат.",
        reply_markup=main_keyboard()
    )


@dp.callback_query(F.data.startswith("app:"))
async def review_application(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Только администратор может проверять заявки.", show_alert=True)
        return

    try:
        _, action, app_id_text = callback.data.split(":")
        app_id = int(app_id_text)
    except (ValueError, AttributeError):
        await callback.answer("Некорректная заявка.", show_alert=True)
        return

    if action not in ("approve", "reject"):
        await callback.answer("Неизвестное действие.", show_alert=True)
        return

    new_status = "approved" if action == "approve" else "rejected"
    with connect_db() as conn:
        row = conn.execute(
            "SELECT * FROM applications WHERE id=?", (app_id,)
        ).fetchone()
        if row is None:
            await callback.answer("Заявка не найдена.", show_alert=True)
            return
        if row["status"] != "pending":
            await callback.answer("Эта заявка уже обработана.", show_alert=True)
            return
        conn.execute(
            "UPDATE applications SET status=?, reviewed_at=? WHERE id=?",
            (new_status, datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"), app_id)
        )

    if action == "approve":
        user_text = (
            f"🎉 Твоя заявка №{app_id} одобрена!\n"
            f"Награда: {REWARD_AMOUNT} {REWARD_CURRENCY}.\n\n"
            "Фактическое начисление награды выполняется администратором в игре."
        )
        admin_text = f"✅ Заявка №{app_id} одобрена."
    else:
        user_text = (
            f"❌ Твоя заявка №{app_id} отклонена.\n"
            "Проверь, что на скриншоте видно успешную активацию промокода, "
            "и что игровой ник указан верно. При необходимости подай новую заявку."
        )
        admin_text = f"❌ Заявка №{app_id} отклонена."

    try:
        await bot.send_message(row["user_id"], user_text)
    except Exception:
        log.exception("Не удалось уведомить пользователя по заявке %s", app_id)

    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer(admin_text)
    await callback.answer("Готово")


@dp.message()
async def fallback_handler(message: Message):
    await message.answer("Нажми «🎁 Получить», чтобы подать заявку, или /start для начала.",
                         reply_markup=main_keyboard())


async def main():
    init_db()
    me = await bot.get_me()
    log.info("Бот @%s запущен", me.username)
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    asyncio.run(main())
