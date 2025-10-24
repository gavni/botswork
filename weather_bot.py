#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import json
import asyncio
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import httpx  # асинхронная замена requests
from telegram import (
    Update, ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove
)
from telegram.ext import (
    Application, CommandHandler, MessageHandler, ContextTypes, filters
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# --- Конфигурация ---
BOT_TOKEN = os.environ.get("BOT_TOKEN", "8121284557:AAGbNf3gx-01ky9eMvvDz1lBzeaVVSYy8YU")
WEATHER_API_KEY = os.environ.get("WEATHER_API_KEY", "1f05fee41cdd2b188dab20e93e39d633")
START_PHOTO_URL = "https://cdn-icons-png.flaticon.com/512/5538/5538410.png"
DEFAULT_TZ = "Europe/Samara"
SETTINGS_FILE = "settings.json"

user_settings = {}
user_tasks = {}

# -------------------- Работа с настройками --------------------
def load_settings():
    global user_settings
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            content = f.read().strip()
            user_settings = json.loads(content) if content else {}
        user_settings = {int(k): v for k, v in user_settings.items()}
    except (FileNotFoundError, json.JSONDecodeError):
        user_settings = {}

def save_settings():
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump({str(k): v for k, v in user_settings.items()}, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.exception("Error saving settings: %s", e)

# -------------------- Погода --------------------
async def get_weather_text(city: str) -> str:
    url = "http://api.openweathermap.org/data/2.5/weather"
    params = {"q": city, "appid": WEATHER_API_KEY, "units": "metric", "lang": "ru"}
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(url, params=params)
            data = r.json()
    except Exception:
        return "⚠️ Ошибка при запросе погоды."
    if data.get("cod") != 200:
        return f"⚠️ Не удалось получить погоду для '{city}'."
    temp = data["main"]["temp"]
    feels = data["main"]["feels_like"]
    desc = data["weather"][0]["description"].capitalize()
    humidity = data["main"]["humidity"]
    wind = data["wind"]["speed"]
    return (f"🌦 Погода в {city}:\n"
            f"Температура: {temp}°C (ощущается как {feels}°C)\n"
            f"Состояние: {desc}\n"
            f"Влажность: {humidity}%\n"
            f"Ветер: {wind} м/с")

# -------------------- Асинхронные задачи --------------------
async def auto_update_task(app, chat_id, user_id, times_list):
    tz = ZoneInfo(user_settings[user_id].get("timezone", DEFAULT_TZ))
    while True:
        now = datetime.now(tz)
        next_times = []
        for t in times_list:
            hh, mm = map(int, t.split(":"))
            dt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if dt <= now:
                dt += timedelta(days=1)
            next_times.append(dt)
        next_dt = min(next_times)
        await asyncio.sleep((next_dt - now).total_seconds())
        city = user_settings[user_id]["city"]
        text = await get_weather_text(city)
        await app.bot.send_message(chat_id=chat_id, text=f"🔁 Автообновление ({next_dt.strftime('%H:%M')}):\n{text}")

async def morning_task(app, chat_id, user_id):
    tz = ZoneInfo(user_settings[user_id].get("timezone", DEFAULT_TZ))
    while True:
        time_str = user_settings[user_id].get("morning_time", "07:30")
        hh, mm = map(int, time_str.split(":"))
        now = datetime.now(tz)
        dt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if dt <= now:
            dt += timedelta(days=1)
        await asyncio.sleep((dt - now).total_seconds())
        city = user_settings[user_id]["city"]
        text = await get_weather_text(city)
        await app.bot.send_message(chat_id=chat_id, text=f"🌅 Утренний прогноз ({time_str}):\n{text}")

def ensure_tasks(app, chat_id, user_id):
    tasks = user_tasks.setdefault(user_id, {"auto_task": None, "morning_task": None})
    s = user_settings.get(user_id)
    if not s:
        return
    # Автообновление
    if s.get("auto_times"):
        if not tasks["auto_task"] or tasks["auto_task"].done():
            tasks["auto_task"] = app.create_task(auto_update_task(app, chat_id, user_id, s["auto_times"]))
    else:
        t = tasks.get("auto_task")
        if t and not t.done():
            t.cancel()
            tasks["auto_task"] = None
    # Утренний прогноз
    if s.get("morning_enabled"):
        if not tasks["morning_task"] or tasks["morning_task"].done():
            tasks["morning_task"] = app.create_task(morning_task(app, chat_id, user_id))
    else:
        t = tasks.get("morning_task")
        if t and not t.done():
            t.cancel()
            tasks["morning_task"] = None

# -------------------- Хендлеры --------------------
async def start_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    chat_id = update.effective_chat.id
    if user_id not in user_settings:
        user_settings[user_id] = {
            "city": "Москва",
            "auto_times": [],
            "morning_enabled": False,
            "morning_time": "07:30",
            "timezone": DEFAULT_TZ
        }
        save_settings()
    kb = [[KeyboardButton("📡 Подключить погоду")]]
    reply = ReplyKeyboardMarkup(kb, resize_keyboard=True)
    await context.bot.send_photo(
        chat_id=chat_id,
        photo=START_PHOTO_URL,
        caption="👋 Привет!\nНажми кнопку ниже, чтобы подключить погоду",
        reply_markup=reply
    )

async def connect_weather(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    chat_id = update.effective_chat.id
    kb = [[KeyboardButton("🌤 Текущая погода"), KeyboardButton("⚙️ Настройки"), KeyboardButton("❌ Отключить погоду")]]
    reply = ReplyKeyboardMarkup(kb, resize_keyboard=True)
    await update.message.reply_text("🌤 Погода успешно подключена!", reply_markup=reply)
    ensure_tasks(context.application, chat_id, user_id)

async def current_weather(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    city = user_settings.get(user_id, {}).get("city", "Москва")
    await update.message.reply_text(await get_weather_text(city))

async def stop_weather(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    tasks = user_tasks.get(user_id, {})
    for t in tasks.values():
        if t and not t.done():
            t.cancel()
    kb = [[KeyboardButton("📡 Подключить погоду")]]
    reply = ReplyKeyboardMarkup(kb, resize_keyboard=True)
    await update.message.reply_text("❌ Погода отключена", reply_markup=reply)

# -------------------- Главное меню и настройки --------------------
async def settings_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    kb = [
        [KeyboardButton("Изменить город"), KeyboardButton("Автообновление")],
        [KeyboardButton("Утренний прогноз"), KeyboardButton("Часовой пояс")],
        [KeyboardButton("Назад")]
    ]
    reply = ReplyKeyboardMarkup(kb, resize_keyboard=True)
    await update.message.reply_text("⚙️ Настройки:", reply_markup=reply)

async def back_to_main_menu(update: Update, context: ContextTypes.DEFAULT_TYPE, message="↩️ Главное меню"):
    kb = [[KeyboardButton("🌤 Текущая погода"), KeyboardButton("⚙️ Настройки"), KeyboardButton("❌ Отключить погоду")]]
    reply = ReplyKeyboardMarkup(kb, resize_keyboard=True)
    await update.message.reply_text(message, reply_markup=reply)

async def back_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await back_to_main_menu(update, context)

# -------------------- Хендлеры для текстовых команд --------------------
async def text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    user_id = update.effective_user.id

    # Проверка состояния пользователя
    if context.user_data.get("waiting_for_city"):
        city = text
        user_settings[user_id]["city"] = city
        save_settings()
        context.user_data.pop("waiting_for_city")
        await back_to_main_menu(update, context, f"✅ Город изменён на: {city}")
        return

    if context.user_data.get("waiting_for_timezone"):
        text_tz = text
        try:
            ZoneInfo(text_tz)
        except Exception:
            await update.message.reply_text("⚠️ Неверный часовой пояс, попробуйте снова")
            return
        user_settings[user_id]["timezone"] = text_tz
        save_settings()
        context.user_data.pop("waiting_for_timezone")
        ensure_tasks(context.application, update.effective_chat.id, user_id)
        await back_to_main_menu(update, context, f"✅ Часовой пояс установлен: {text_tz}")
        return

    # Основные команды
    if text == "📡 Подключить погоду":
        await connect_weather(update, context)
    elif text == "🌤 Текущая погода":
        await current_weather(update, context)
    elif text == "⚙️ Настройки":
        await settings_handler(update, context)
    elif text == "❌ Отключить погоду":
        await stop_weather(update, context)
    elif text == "Назад":
        await back_handler(update, context)
    elif text == "Изменить город":
        await update.message.reply_text("🏙 Введите новый город:", reply_markup=ReplyKeyboardRemove())
        context.user_data["waiting_for_city"] = True
    elif text == "Часовой пояс":
        await update.message.reply_text("🌍 Введите ваш часовой пояс (например, Europe/Moscow):", reply_markup=ReplyKeyboardRemove())
        context.user_data["waiting_for_timezone"] = True
    elif text == "Автообновление":
        kb = [[KeyboardButton("Включить/Изменить время")], [KeyboardButton("Выключить")], [KeyboardButton("Назад")]]
        reply = ReplyKeyboardMarkup(kb, resize_keyboard=True)
        await update.message.reply_text("⏰ Настройки автообновления:", reply_markup=reply)
        context.user_data["waiting_for_auto"] = True
    elif text == "Утренний прогноз":
        kb = [[KeyboardButton("Включить/Изменить время")], [KeyboardButton("Выключить")], [KeyboardButton("Назад")]]
        reply = ReplyKeyboardMarkup(kb, resize_keyboard=True)
        await update.message.reply_text("🌅 Настройки утреннего прогноза:", reply_markup=reply)
        context.user_data["waiting_for_morning"] = True
    elif context.user_data.get("waiting_for_auto"):
        if text.lower() == "выключить":
            user_settings[user_id]["auto_times"] = []
            save_settings()
            context.user_data.pop("waiting_for_auto")
            ensure_tasks(context.application, update.effective_chat.id, user_id)
            await back_to_main_menu(update, context, "✅ Автообновление отключено")
        else:
            await update.message.reply_text("Введите время(в формате HH:MM) через запятую для автообновления:", reply_markup=ReplyKeyboardRemove())
            context.user_data["waiting_for_auto_time"] = True
            context.user_data.pop("waiting_for_auto")
    elif context.user_data.get("waiting_for_auto_time"):
        times = [t.strip() for t in text.split(",")]
        user_settings[user_id]["auto_times"] = times
        save_settings()
        context.user_data.pop("waiting_for_auto_time")
        ensure_tasks(context.application, update.effective_chat.id, user_id)
        await back_to_main_menu(update, context, f"✅ Автообновление установлено на: {', '.join(times)}")
    elif context.user_data.get("waiting_for_morning"):
        if text.lower() == "выключить":
            user_settings[user_id]["morning_enabled"] = False
            save_settings()
            context.user_data.pop("waiting_for_morning")
            ensure_tasks(context.application, update.effective_chat.id, user_id)
            await back_to_main_menu(update, context, "✅ Утренний прогноз отключен")
        else:
            await update.message.reply_text("Введите время утреннего прогноза (HH:MM):", reply_markup=ReplyKeyboardRemove())
            context.user_data["waiting_for_morning_time"] = True
            context.user_data.pop("waiting_for_morning")
    elif context.user_data.get("waiting_for_morning_time"):
        time_str = text.strip()
        user_settings[user_id]["morning_enabled"] = True
        user_settings[user_id]["morning_time"] = time_str
        save_settings()
        context.user_data.pop("waiting_for_morning_time")
        ensure_tasks(context.application, update.effective_chat.id, user_id)
        await back_to_main_menu(update, context, f"✅ Утренний прогноз установлен на: {time_str}")

# -------------------- Main --------------------
def main():
    load_settings()
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_handler))

    app.run_polling()

if __name__ == "__main__":
    main()