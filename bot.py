cat > /opt/runic-bot/bot.py <<'EOF'
import asyncio
import logging
import os
import sqlite3
from datetime import datetime, timedelta, date
from typing import Optional

from aiogram import Bot, Dispatcher, F, Router
from aiogram.enums import ChatMemberStatus, ParseMode
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove
from aiogram.utils.markdown import hbold, hitalic
from dotenv import load_dotenv

# ---------------------- CONFIG ----------------------
load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
CHANNEL_USERNAME = os.getenv("CHANNEL_USERNAME", "").strip().lstrip("@")
COOLDOWN_DAYS = int(os.getenv("COOLDOWN_DAYS", "21"))
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

if not BOT_TOKEN or not CHANNEL_USERNAME:
    raise RuntimeError("Заполни BOT_TOKEN и CHANNEL_USERNAME (без @) в .env")

def channel_ref_for_api() -> str:
    return f"@{CHANNEL_USERNAME}"

def channel_link_for_user() -> str:
    return f"https://t.me/{CHANNEL_USERNAME}"

# ---------------------- LOGGING & BOT ----------------------
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
bot = Bot(BOT_TOKEN, parse_mode=ParseMode.HTML)
dp = Dispatcher()
router = Router()
dp.include_router(router)

# ---------------------- DB ----------------------
DB_PATH = "users.db"

def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            name TEXT,
            dob TEXT,            -- ISO 'YYYY-MM-DD'
            last_issue_ts TEXT   -- ISO datetime UTC
        )
    """)
    conn.commit()
    conn.close()

def get_user(user_id: int) -> Optional[dict]:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT user_id, name, dob, last_issue_ts FROM users WHERE user_id=?", (user_id,))
    row = cur.fetchone()
    conn.close()
    if row:
        return {"user_id": row[0], "name": row[1], "dob": row[2], "last_issue_ts": row[3]}
    return None

def upsert_user(user_id: int, name: Optional[str] = None, dob: Optional[str] = None, last_issue_ts: Optional[str] = None):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    exists = get_user(user_id)
    if exists:
        if name is not None:
            cur.execute("UPDATE users SET name=? WHERE user_id=?", (name, user_id))
        if dob is not None:
            cur.execute("UPDATE users SET dob=? WHERE user_id=?", (dob, user_id))
        if last_issue_ts is not None:
            cur.execute("UPDATE users SET last_issue_ts=? WHERE user_id=?", (last_issue_ts, user_id))
    else:
        cur.execute("INSERT INTO users (user_id, name, dob, last_issue_ts) VALUES (?,?,?,?)",
                    (user_id, name or "", dob or "", last_issue_ts or ""))
    conn.commit()
    conn.close()

def set_last_issue_now(user_id: int):
    upsert_user(user_id, last_issue_ts=datetime.utcnow().isoformat())

def get_last_issue_dt(user_id: int) -> Optional[datetime]:
    u = get_user(user_id)
    if not u or not u.get("last_issue_ts"):
        return None
    try:
        return datetime.fromisoformat(u["last_issue_ts"])
    except Exception:
        return None

# ---------------------- FSM ----------------------
class Register(StatesGroup):
    waiting_name = State()
    waiting_dob = State()

# ---------------------- RUNES DATA (1..24) ----------------------
RUNES = [
    None,
    {"glyph": "?", "en": "Fehu",    "ru": "Феху",     "kw": ["ресурс", "деньги", "прибыль", "материальный поток"]},   # 1
    {"glyph": "?", "en": "Uruz",    "ru": "Уруз",     "kw": ["сила", "здоровье", "выносливость", "прорыв"]},           # 2
    {"glyph": "?", "en": "Thurisaz","ru": "Турисаз",  "kw": ["разрушение преград", "защита", "воля", "катализ"]},     # 3
    {"glyph": "?", "en": "Ansuz",   "ru": "Ансуз",    "kw": ["слово", "знаки", "коммуникация", "инсайт"]},              # 4
    {"glyph": "?", "en": "Raidho",  "ru": "Райдо",    "kw": ["движение", "дорога", "логистика", "поток клиентов"]},   # 5
    {"glyph": "?", "en": "Kenaz",   "ru": "Кеназ",    "kw": ["ясность", "талант", "огонь", "раскрытие потенциала"]},   # 6
    {"glyph": "?", "en": "Gebo",    "ru": "Гебо",     "kw": ["обмен", "подарок", "партнёрство", "взаимность"]},       # 7
    {"glyph": "?", "en": "Wunjo",   "ru": "Вуньо",    "kw": ["радость", "успех", "гармония", "удовлетворение"]},      # 8
    {"glyph": "?", "en": "Hagalaz", "ru": "Хагалаз",  "kw": ["перелом", "шторм", "очистка", "перезагрузка"]},         # 9
    {"glyph": "?", "en": "Nauthiz", "ru": "Наутиз",   "kw": ["необходимость", "дисциплина", "собранность", "пауза"]}, # 10
    {"glyph": "?", "en": "Isa",     "ru": "Иса",      "kw": ["стабилизация", "заморозка", "фокус", "сохранение"]},    # 11
    {"glyph": "?", "en": "Jera",    "ru": "Йера",     "kw": ["урожай", "результат", "цикл", "сроки"]},                 # 12
    {"glyph": "?", "en": "Eihwaz",  "ru": "Эйваз",    "kw": ["ядро", "стойкость", "перепутье", "трансформация"]},     # 13
    {"glyph": "?", "en": "Perthro", "ru": "Перт",     "kw": ["шанс", "тайна", "поворот", "интуиция"]},                 # 14
    {"glyph": "?", "en": "Algiz",   "ru": "Альгиз",   "kw": ["защита", "наставничество", "поток свыше", "безопасность"]},# 15
    {"glyph": "?", "en": "Sowilo",  "ru": "Соуло",    "kw": ["успех", "солнце", "победа", "энергия"]},                 # 16
    {"glyph": "?", "en": "Tiwaz",   "ru": "Тейваз",   "kw": ["честь", "цель", "воля", "справедливость"]},              # 17
    {"glyph": "?", "en": "Berkano", "ru": "Беркана",  "kw": ["рост", "забота", "новое", "укоренение"]},                # 18
    {"glyph": "?", "en": "Ehwaz",   "ru": "Эваз",     "kw": ["движение вперёд", "команда", "проводник", "синхрон"]},  # 19
    {"glyph": "?", "en": "Mannaz",  "ru": "Манназ",   "kw": ["я-личность", "люди", "сообщество", "разум"]},           # 20
    {"glyph": "?", "en": "Laguz",   "ru": "Лагуз",    "kw": ["поток", "интуиция", "эмоции", "творчество"]},           # 21
    {"glyph": "?", "en": "Ingwaz",  "ru": "Ингуз",    "kw": ["семя", "созревание", "резерв", "завершение цикла"]},    # 22
    {"glyph": "?", "en": "Dagaz",   "ru": "Дагаз",    "kw": ["прорыв", "рассвет", "переход", "инсайт"]},              # 23
    {"glyph": "?", "en": "Othala",  "ru": "Отал",     "kw": ["наследие", "дом", "капитал", "границы"]},                # 24
]

# ---------------------- UTILS ----------------------
async def is_subscribed(user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(chat_id=channel_ref_for_api(), user_id=user_id)
        return member.status in {ChatMemberStatus.MEMBER, ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR}
    except Exception as e:
        logging.warning(f"get_chat_member failed: {e}")
        return False

def digit_sum(n: int) -> int:
    return sum(int(c) for c in str(abs(n)))

def reduce_to_1_24(n: int) -> int:
    while n > 24:
        n = digit_sum(n)
    if n == 0:
        n = 24
    return n

def map_component_to_index(n: int) -> int:
    # Для дня и месяца: если <=24 — берём как есть, иначе — сумма цифр (25>7, 31>4)
    return n if n <= 24 else digit_sum(n)

def parse_dob_any(text: str) -> Optional[date]:
    for fmt in ("%d.%m.%Y", "%d.%m.%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    digits = "".join(c for c in text if c.isdigit())
    if len(digits) == 8:
        try:
            return datetime.strptime(digits, "%d%m%Y").date()
        except ValueError:
            pass
    return None

def build_ogovor4(r1: dict, r2: dict, r3: dict, r4: dict) -> str:
    kws = [r1["kw"][0], r2["kw"][0], r3["kw"][0], r4["kw"][0]]
    kws_text = ", ".join(kws)
    return (
        f"Силой рунической формулы {r1['ru']}–{r2['ru']}–{r3['ru']}–{r4['ru']} "
        f"({r1['glyph']} {r2['glyph']} {r3['glyph']} {r4['glyph']}) активирую и усиливаю: {kws_text}. "
        "Формула действует мягко, безопасно и своевременно, без вреда для меня и других, "
        "во благо и в соответствии с наилучшим исходом. Да будет так."
    )

def compose_formula4_for_user(today_day: int, dob_iso_or_raw: str) -> str:
    """
    4 руны:
      1) по сегодняшнему дню месяца,
      2) по ДНЮ рождения,
      3) по МЕСЯЦУ рождения,
      4) по ГОДУ рождения (сведённому к 1..24).
    """
    i1 = map_component_to_index(today_day)

    dob_obj = parse_dob_any(dob_iso_or_raw)
    if not dob_obj:
        dob_obj = date(2000, 1, 1)

    birth_day = dob_obj.day
    birth_month = dob_obj.month
    birth_year = dob_obj.year

    i2 = map_component_to_index(birth_day)
    i3 = map_component_to_index(birth_month)
    i4 = reduce_to_1_24(birth_year if birth_year <= 24 else digit_sum(birth_year))

    r1, r2, r3, r4 = RUNES[i1], RUNES[i2], RUNES[i3], RUNES[i4]

    title = f"{r1['glyph']} {r2['glyph']} {r3['glyph']} {r4['glyph']} — {r1['ru']}–{r2['ru']}–{r3['ru']}–{r4['ru']}"
    logic = (
        f"Логика: {r1['ru']} задаёт тон текущего дня; "
        f"{r2['ru']} — твой врождённый ритм (день рождения); "
        f"{r3['ru']} — сезонный код (месяц рождения); "
        f"{r4['ru']} — поколенческий вектор (год рождения)."
    )
    ogovor = build_ogovor4(r1, r2, r3, r4)

    return f"{title}\n{logic}\n\nОговор:\n{ogovor}"

def fmt_cooldown_msg(last_dt: datetime, cooldown_days: int) -> str:
    next_time = last_dt + timedelta(days=cooldown_days)
    remaining = next_time - datetime.utcnow()
    days = remaining.days
    hours = remaining.seconds // 3600
    parts = []
    if days > 0: parts.append(f"{days} дн.")
    if hours > 0: parts.append(f"{hours} ч.")
    left = " ".join(parts) if parts else "совсем чуть-чуть"
    return f"До следующей формулы осталось: {left}. Приходи позже ?"

def sub_button_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="? Я подписался/подписалась")],
            [KeyboardButton(text="?? Перейти в канал")]
        ],
        resize_keyboard=True
    )

MAIN_KB = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="?? Получить формулу")],
        [KeyboardButton(text="?? Помощь")]
    ],
    resize_keyboard=True
)

# ---------------------- HANDLERS ----------------------
@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    init_db()
    user = get_user(message.from_user.id)

    if not user:
        await state.set_state(Register.waiting_name)
        await message.answer(
            "Привет! Дам формулу из 4 рун, но сначала познакомимся.\nКак тебя зовут?",
            reply_markup=ReplyKeyboardRemove()
        )
        return

    if not await is_subscribed(message.from_user.id):
        await message.answer(
            f"{hbold('Шаг 1: Подписка')}\nЧтобы получить формулу, подпишись на канал.\nПосле подписки нажми «? Я подписался/подписалась».",
            reply_markup=sub_button_kb()
        )
        await message.answer(f"?? Ссылка на канал: {channel_link_for_user()}")
        return

    await message.answer("Готово! Нажми «?? Получить формулу» или команду /formula", reply_markup=MAIN_KB)

@router.message(Register.waiting_name)
async def get_name(message: Message, state: FSMContext):
    name = message.text.strip()
    if len(name) < 2:
        await message.answer("Имя слишком короткое. Введи, пожалуйста, нормальное имя ??")
        return
    await state.update_data(name=name)
    await state.set_state(Register.waiting_dob)
    await message.answer("Отлично. Теперь напиши дату рождения в формате ДД.ММ.ГГГГ (например, 25.12.1993)")

@router.message(Register.waiting_dob)
async def get_dob(message: Message, state: FSMContext):
    dob_obj = parse_dob_any(message.text.strip())
    if not dob_obj:
        await message.answer("Не распознала дату. Укажи, пожалуйста, в формате ДД.ММ.ГГГГ")
        return

    data = await state.get_data()
    upsert_user(message.from_user.id, name=data["name"], dob=str(dob_obj))  # ISO 'YYYY-MM-DD'
    await state.clear()

    if not await is_subscribed(message.from_user.id):
        await message.answer(
            f"{hbold('Шаг 1: Подписка')}\nЧтобы получить формулу, подпишись на канал.\nПосле подписки нажми «? Я подписался/подписалась».",
            reply_markup=sub_button_kb()
        )
        await message.answer(f"?? Ссылка на канал: {channel_link_for_user()}")
        return

    await message.answer(f"{hitalic('Данные сохранены!')} Теперь можно запросить формулу.", reply_markup=MAIN_KB)

@router.message(F.text == "?? Перейти в канал")
async def go_channel(message: Message):
    await message.answer(f"?? Вот ссылка на канал: {channel_link_for_user()}")

@router.message(F.text == "? Я подписался/подписалась")
async def confirm_sub(message: Message):
    if await is_subscribed(message.from_user.id):
        await message.answer("Спасибо! Подписка подтверждена. Жми «?? Получить формулу».", reply_markup=MAIN_KB)
    else:
        await message.answer("Похоже, подписки нет. Проверь ещё раз и нажми кнопку повторно.")

@router.message(Command("formula"))
@router.message(F.text == "?? Получить формулу")
async def get_formula(message: Message):
    # 1) подписка
    if not await is_subscribed(message.from_user.id):
        await message.answer(
            "Чтобы получить формулу, сначала подпишись на канал.\nПосле подписки вернись и нажми «? Я подписался/подписалась».",
            reply_markup=sub_button_kb()
        )
        await message.answer(f"?? Ссылка на канал: {channel_link_for_user()}")
        return

    # 2) регистрация (нужна дата рождения)
    user = get_user(message.from_user.id)
    if not user or not user.get("dob"):
        await message.answer("Нужна дата рождения, чтобы собрать формулу из 4 рун. Напиши своё имя:")
        state = dp.fsm.get_context(bot=bot, user_id=message.from_user.id, chat_id=message.chat.id)
        await state.set_state(Register.waiting_name)
        return

    # 3) кулдаун
    last_dt = get_last_issue_dt(message.from_user.id)
    if last_dt and datetime.utcnow() < last_dt + timedelta(days=COOLDOWN_DAYS):
        await message.answer(fmt_cooldown_msg(last_dt, COOLDOWN_DAYS))
        return

    # 4) выдача формулы
    today_day = message.date.day
    formula_text = compose_formula4_for_user(today_day, user["dob"])

    await message.answer(
        f"{hbold('Твоя формула из 4 рун:')}\n\n{formula_text}\n\n"
        f"Следующую можно получить через {COOLDOWN_DAYS} дней.",
        reply_markup=MAIN_KB
    )
    set_last_issue_now(message.from_user.id)

    if ADMIN_ID:
        try:
            await bot.send_message(ADMIN_ID, f"Выдана 4-рунная формула пользователю {message.from_user.id}")
        except Exception:
            pass

@router.message(Command("help"))
@router.message(F.text == "?? Помощь")
async def cmd_help(message: Message):
    await message.answer(
        "Бот выдаёт формулу из 4 рун:\n"
        "1) по сегодняшнему дню месяца,\n"
        "2) по дню рождения,\n"
        "3) по месяцу рождения,\n"
        "4) по году рождения (сведённому к 1..24).\n\n"
        f"Новая выдача — не чаще 1 раза в {COOLDOWN_DAYS} дней.\n"
        "Команды: /start, /formula, /help"
    )

@router.message(Command("debug"))
async def cmd_debug(message: Message):
    try:
        member = await bot.get_chat_member(chat_id=channel_ref_for_api(), user_id=message.from_user.id)
        await message.answer(f"Статус в канале: <b>{member.status}</b>\nКанал: {channel_ref_for_api()}")
    except Exception as e:
        await message.answer(f"Ошибка get_chat_member: {hitalic(str(e))}\nКанал: {channel_ref_for_api()}")

# ---------------------- RUN ----------------------
async def main():
    init_db()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
EOF
chmod 700 /opt/runic-bot
