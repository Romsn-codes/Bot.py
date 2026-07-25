import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
import json
import os
import requests
import re
import time
import urllib.parse
from datetime import datetime

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
if not TOKEN:
    raise RuntimeError("TELEGRAM_BOT_TOKEN environment variable is not set")

CHANNEL_ID = "@Zhirick_script"
ADMIN_ID   = 6382264272
BOT_START  = time.time()

import logging
logging.getLogger("TeleBot").setLevel(logging.CRITICAL)  # глушим ERROR-логи telebot

bot = telebot.TeleBot(TOKEN)
BOT_USERNAME = bot.get_me().username  # кэшируем при старте

PHOTOS = {
    "welcome":        "photos/welcome.jpg",
    "loading":        "photos/loading.jpg",
    "bypass_success": "photos/bypass_success.jpg",
    "script_got":     "photos/script_got.jpg",
}

def send_photo(chat_id, photo_key, caption=None, reply_markup=None, parse_mode=None):
    path = PHOTOS.get(photo_key, "")
    sent = False
    if path and os.path.exists(path):
        try:
            with open(path, "rb") as f:
                bot.send_photo(chat_id, f, caption=caption,
                               reply_markup=reply_markup, parse_mode=parse_mode)
            sent = True
        except Exception:
            pass
    if not sent:
        # Фото не загрузилось — отправляем текст
        safe_msg(chat_id, caption or "...",
                 reply_markup=reply_markup, parse_mode=parse_mode)

# ── Безопасная отправка (молча игнорирует 403/blocked) ───────────────────────
def safe_msg(chat_id, text, **kwargs):
    try:
        return bot.send_message(chat_id, text, **kwargs)
    except Exception:
        pass

# ── Файлы хранилищ ────────────────────────────────────────────────────────────
SCRIPTS_FILE      = "scripts.json"
ADMINS_FILE       = "admins.json"
MODERATORS_FILE   = "moderators.json"
MUTED_FILE        = "muted.json"
SUGGESTIONS_FILE  = "suggestions.json"
USERS_FILE        = "users.json"         # {uid: {"name": ..., "joined": timestamp}}
SCRIPT_STATS_FILE = "script_stats.json"  # {key: count}
LINK_VER_FILE     = "link_verified.json" # [uid, ...]   — прошли по ссылке

def _load(path, default):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    data = default() if callable(default) else default
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    return data

def _save(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)

SCRIPTS       = _load(SCRIPTS_FILE,      dict)
ADMINS        = _load(ADMINS_FILE,       lambda: [ADMIN_ID])
MODERATORS    = _load(MODERATORS_FILE,   list)
MUTED         = _load(MUTED_FILE,        list)
SUGGESTIONS   = _load(SUGGESTIONS_FILE,  dict)
USERS         = _load(USERS_FILE,        dict)   # str(uid) → info
SCRIPT_STATS  = _load(SCRIPT_STATS_FILE, dict)
LINK_VERIFIED = _load(LINK_VER_FILE,     list)   # uid (int) прошедших по ссылке

def save_scripts():       _save(SCRIPTS_FILE,      SCRIPTS)
def save_admins():        _save(ADMINS_FILE,        ADMINS)
def save_moderators():    _save(MODERATORS_FILE,    MODERATORS)
def save_muted():         _save(MUTED_FILE,         MUTED)
def save_suggestions():   _save(SUGGESTIONS_FILE,   SUGGESTIONS)
def save_users():         _save(USERS_FILE,          USERS)
def save_script_stats():  _save(SCRIPT_STATS_FILE,  SCRIPT_STATS)
def save_link_verified(): _save(LINK_VER_FILE,      LINK_VERIFIED)

def register_user(user):
    key = str(user.id)
    if key not in USERS:
        name = (user.first_name or "") + (" " + user.last_name if user.last_name else "")
        USERS[key] = {
            "name":   name.strip(),
            "uname":  user.username or "",
            "joined": int(time.time()),
        }
        save_users()

def inc_script_stat(key):
    SCRIPT_STATS[key] = SCRIPT_STATS.get(key, 0) + 1
    save_script_stats()

# ── Тех. перерыв ─────────────────────────────────────────────────────────────
MAINTENANCE = {"active": False, "reason": "", "until": 0}

def maintenance_active() -> bool:
    if not MAINTENANCE["active"]:
        return False
    if MAINTENANCE["until"] and time.time() > MAINTENANCE["until"]:
        MAINTENANCE["active"] = False
        return False
    return True

def maintenance_text() -> str:
    lines = [
        "┌──────────────────────┐",
        "│  🔧  ТЕХ. ПЕРЕРЫВ  🔧  │",
        "└──────────────────────┘",
        "",
    ]
    if MAINTENANCE["reason"]:
        lines.append(st("📌 Причина: ") + MAINTENANCE["reason"])
    if MAINTENANCE["until"]:
        mins_left = max(0, int((MAINTENANCE["until"] - time.time()) / 60))
        lines.append(st(f"⏱ Осталось: ~ {mins_left} мин."))
    else:
        lines.append(st("⏳ Время окончания не указано"))
    lines += ["", st("🙏 Возвращайся чуть позже!")]
    return "\n".join(lines)

# ── Роли ──────────────────────────────────────────────────────────────────────
def is_admin(uid):     return uid in ADMINS
def is_moderator(uid): return uid in MODERATORS or uid in ADMINS
def is_muted(uid):     return uid in MUTED

def is_subscribed(uid):
    if is_admin(uid):
        return True
    try:
        m = bot.get_chat_member(CHANNEL_ID, uid)
        return m.status in ["member", "administrator", "creator"]
    except:
        return False

REQUIRED_LINK = "https://t.me/easy_roblox_bot?start=8353477872"

def check_required_link(uid):
    """True если пользователь подтвердил переход по ссылке."""
    return is_admin(uid) or uid in LINK_VERIFIED

# ── Unicode-стиль ─────────────────────────────────────────────────────────────
_STYLE_MAP = {
    'а':'ᴀ','б':'ʙ','в':'ᴠ','е':'ᴇ','к':'ᴋ','л':'ᴧ','м':'ᴍ','о':'ᴏ',
    'п':'ᴨ','р':'ᴩ','с':'ᴄ','т':'ᴛ','у':'ᴜ','х':'х',
    'А':'ᴀ','Б':'ʙ','В':'ᴠ','Е':'ᴇ','К':'ᴋ','Л':'ᴧ','М':'ᴍ','О':'ᴏ',
    'П':'ᴨ','Р':'ᴩ','С':'ᴄ','Т':'ᴛ','У':'ᴜ',
    'a':'ᴀ','b':'ʙ','c':'ᴄ','d':'ᴅ','e':'ᴇ','f':'ꜰ','g':'ɢ','h':'ʜ',
    'i':'ɪ','j':'ᴊ','k':'ᴋ','l':'ʟ','m':'ᴍ','n':'ɴ','o':'ᴏ','p':'ᴘ',
    'r':'ʀ','s':'s','t':'ᴛ','u':'ᴜ','v':'ᴠ','w':'ᴡ','y':'ʏ','z':'ᴢ',
    'A':'ᴀ','B':'ʙ','C':'ᴄ','D':'ᴅ','E':'ᴇ','F':'ꜰ','G':'ɢ','H':'ʜ',
    'I':'ɪ','J':'ᴊ','K':'ᴋ','L':'ʟ','M':'ᴍ','N':'ɴ','O':'ᴏ','P':'ᴘ',
    'R':'ʀ','T':'ᴛ','U':'ᴜ','V':'ᴠ','W':'ᴡ','Y':'ʏ','Z':'ᴢ',
}
def st(text: str) -> str:
    return ''.join(_STYLE_MAP.get(ch, ch) for ch in text)

SEP = "▰▱▰▱▰▱▰▱▰▱▰▱▰▱▰"

# ── Состояния ─────────────────────────────────────────────────────────────────
user_state   = {}
_sug_counter = [len(SUGGESTIONS)]

def next_sug_id() -> str:
    _sug_counter[0] += 1
    return str(_sug_counter[0])

# ── Вспомогательные функции ───────────────────────────────────────────────────
def uptime_str() -> str:
    secs  = int(time.time() - BOT_START)
    h, r  = divmod(secs, 3600)
    m, s  = divmod(r, 60)
    return f"{h}ч {m}м {s}с"

# ── Панели ────────────────────────────────────────────────────────────────────
def show_admin_panel(chat_id):
    maint_btn = (
        InlineKeyboardButton("✅ Снять перерыв", callback_data="maint_off")
        if maintenance_active()
        else InlineKeyboardButton("🔧 Тех. перерыв", callback_data="maint_on")
    )
    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("➕ Добавить скрипт",  callback_data="add_script"),
        InlineKeyboardButton("🗑 Удалить скрипт",   callback_data="delete_script"),
        InlineKeyboardButton("📋 Список скриптов",  callback_data="list_scripts"),
        InlineKeyboardButton("👥 Админы",           callback_data="manage_admins"),
        InlineKeyboardButton("🛡 Модераторы",        callback_data="manage_mods"),
        InlineKeyboardButton("📤 Получить ссылку",  callback_data="get_link"),
        InlineKeyboardButton("📊 Статистика",        callback_data="stats"),
        maint_btn,
        InlineKeyboardButton("❌ Закрыть",          callback_data="close_panel"),
    )
    text = (
        f"╔══════════════════╗\n"
        f"║  🔐  {st('ПАНЕЛЬ УПРАВЛЕНИЯ')}  ║\n"
        f"╚══════════════════╝\n"
        f"{SEP}\n"
        f"🗂 {st('Скриптов')}: {len(SCRIPTS)}  •  "
        f"👥 {st('Адм.')}: {len(ADMINS)}  •  "
        f"🛡 {st('Мод.')}: {len(MODERATORS)}\n"
        f"👤 {st('Всего юзеров')}: {len(USERS)}\n"
        f"{SEP}"
    )
    safe_msg(chat_id, text, reply_markup=markup)

def show_stats(chat_id):
    # Считаем топ скриптов
    top = sorted(SCRIPT_STATS.items(), key=lambda x: x[1], reverse=True)[:5]
    top_text = "\n".join(f"  🔹 `{k}` — {v} раз" for k, v in top) if top else f"  {st('Пока нет данных')}"
    # Дата запуска
    started = datetime.fromtimestamp(BOT_START).strftime("%d.%m.%Y %H:%M")
    text = (
        f"📊 {st('Статистика бота')}\n"
        f"{SEP}\n"
        f"👤 {st('Уникальных пользователей')}: *{len(USERS)}*\n"
        f"🔇 {st('Замучено')}: *{len(MUTED)}*\n"
        f"📬 {st('Предложений получено')}: *{len(SUGGESTIONS)}*\n"
        f"{SEP}\n"
        f"🗂 {st('Скриптов в базе')}: *{len(SCRIPTS)}*\n"
        f"📈 {st('Топ скриптов по выдачам')}:\n{top_text}\n"
        f"{SEP}\n"
        f"⏱ {st('Аптайм')}: *{uptime_str()}*\n"
        f"🚀 {st('Запущен')}: {started}"
    )
    markup = InlineKeyboardMarkup()
    markup.add(InlineKeyboardButton("🔙 Назад", callback_data="back_to_admin"))
    safe_msg(chat_id, text, reply_markup=markup, parse_mode="Markdown")

def moderator_buttons(sug_id: str, user_id: int) -> InlineKeyboardMarkup:
    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("🗑 Удалить",  callback_data=f"sug_del_{sug_id}"),
        InlineKeyboardButton("🔇 Мутить",  callback_data=f"sug_mute_{sug_id}_{user_id}"),
    )
    return markup

# ── /start ────────────────────────────────────────────────────────────────────
@bot.message_handler(commands=['start'])
def start_cmd(message):
    uid = message.from_user.id
    register_user(message.from_user)

    if maintenance_active() and not is_admin(uid):
        safe_msg(message.chat.id, maintenance_text())
        return

    args = message.text.split()
    if len(args) > 1:
        key = args[1]
        if key in SCRIPTS:
            subscribed = is_subscribed(uid)
            link_ok    = check_required_link(uid)

            if subscribed and link_ok:
                # ✅ Оба условия выполнены — выдаём скрипт
                inc_script_stat(key)
                caption = (
                    f"🎉 {st('Скрипт получен!')}\n"
                    f"{SEP}\n"
                    f"```lua\n{SCRIPTS[key]}\n```"
                )
                send_photo(message.chat.id, "script_got",
                           caption=caption, parse_mode="Markdown")

            elif not subscribed and not link_ok:
                # ❌ Оба условия не выполнены
                markup = InlineKeyboardMarkup(row_width=1)
                markup.add(
                    InlineKeyboardButton("📢 Подписаться на канал", url="https://t.me/Zhirick_script"),
                    InlineKeyboardButton("🔗 Перейти по ссылке",   url=REQUIRED_LINK),
                    InlineKeyboardButton("✅ Я всё сделал!",        callback_data=f"link_done_{key}"),
                )
                send_photo(message.chat.id, "welcome",
                           caption=(
                               f"🚫 {st('Выполни оба условия:')}\n"
                               f"{SEP}\n"
                               f"1️⃣ 📢 {st('Подпишись на')} @Zhirick_script\n"
                               f"2️⃣ 🔗 {st('Перейди по ссылке ниже')}\n"
                               f"{SEP}\n"
                               f"💡 {st('После этого нажми')} ✅ {st('Я всё сделал!')}"
                           ),
                           reply_markup=markup)

            elif not subscribed:
                # ❌ Только не подписан
                markup = InlineKeyboardMarkup(row_width=1)
                markup.add(
                    InlineKeyboardButton("📢 Подписаться на канал", url="https://t.me/Zhirick_script"),
                    InlineKeyboardButton("✅ Я подписался!",         callback_data=f"link_done_{key}"),
                )
                send_photo(message.chat.id, "welcome",
                           caption=(
                               f"🚫 {st('Доступ закрыт!')}\n"
                               f"{SEP}\n"
                               f"📢 {st('Подпишись на канал')} @Zhirick_script\n"
                               f"💡 {st('Затем нажми')} ✅ {st('Я подписался!')}"
                           ),
                           reply_markup=markup)

            else:
                # ❌ Только ссылку не нажал
                markup = InlineKeyboardMarkup(row_width=1)
                markup.add(
                    InlineKeyboardButton("🔗 Перейти по ссылке", url=REQUIRED_LINK),
                    InlineKeyboardButton("✅ Я перешёл!",         callback_data=f"link_done_{key}"),
                )
                send_photo(message.chat.id, "welcome",
                           caption=(
                               f"⚠️ {st('Почти готово!')}\n"
                               f"{SEP}\n"
                               f"🔗 {st('Перейди по ссылке ниже')}\n"
                               f"💡 {st('Затем нажми')} ✅ {st('Я перешёл!')}"
                           ),
                           reply_markup=markup)
        else:
            safe_msg(message.chat.id,
                f"❌ {st('Скрипт не найден!')}\n"
                f"{SEP}\n"
                f"🔎 {st('Проверь правильность ключа.')}")
    else:
        markup = InlineKeyboardMarkup(row_width=2)
        markup.add(
            InlineKeyboardButton("⚡ Bypass",       callback_data="bypass"),
            InlineKeyboardButton("📬 Предложка",    callback_data="predloshka"),
            InlineKeyboardButton("❓ Помощь",        callback_data="help"),
            InlineKeyboardButton("🔑 Панель",        callback_data="admin_panel"),
        )
        caption = (
            f"👋 {st('Привет')}, {message.from_user.first_name}!\n"
            f"{SEP}\n"
            f"🤖 {st('Добро пожаловать в бот!')}\n"
            f"📌 {st('Выбери действие ниже:')}\n"
            f"{SEP}"
        )
        send_photo(message.chat.id, "welcome", caption=caption, reply_markup=markup)

# ── /help ─────────────────────────────────────────────────────────────────────
@bot.message_handler(commands=['help'])
def help_cmd(message):
    register_user(message.from_user)
    send_help(message.chat.id)

def send_help(chat_id):
    text = (
        f"❓ {st('КАК ПОЛУЧИТЬ СКРИПТ')}\n"
        f"{SEP}\n\n"
        f"1️⃣  📢 {st('Подпишись на канал:')}\n"
        f"       👉 @Zhirick_script\n\n"
        f"2️⃣  🔗 {st('Перейди по обязательной ссылке:')}\n"
        f"       👉 easy_roblox_bot\n\n"
        f"3️⃣  📌 {st('Найди пост с нужным скриптом в канале и нажми кнопку-ссылку в нём.')}\n\n"
        f"4️⃣  ✅ {st('Нажми')} «{st('Я всё сделал!')}» — {st('скрипт придёт автоматически!')}\n\n"
        f"{SEP}\n"
        f"⚡ {st('Bypass')} — {st('обход ссылок-защит (linkvertise и др.)')}\n"
        f"📬 {st('Предложка')} — {st('написать пожелание модераторам')}\n"
        f"{SEP}\n"
        f"❗ {st('Оба условия обязательны для получения скрипта!')}"
    )
    markup = InlineKeyboardMarkup(row_width=1)
    markup.add(
        InlineKeyboardButton("📢 Канал @Zhirick_script", url="https://t.me/Zhirick_script"),
        InlineKeyboardButton("🔗 Обязательная ссылка",  url=REQUIRED_LINK),
    )
    safe_msg(chat_id, text, reply_markup=markup)

# ── /predloshka ───────────────────────────────────────────────────────────────
@bot.message_handler(commands=['predloshka'])
def predloshka_cmd(message):
    uid = message.from_user.id
    register_user(message.from_user)
    if maintenance_active() and not is_admin(uid):
        safe_msg(message.chat.id, maintenance_text())
        return
    if is_muted(uid):
        safe_msg(message.chat.id,
            f"🔇 {st('Ты замучен!')}\n"
            f"{SEP}\n"
            f"😶 {st('Ты не можешь отправлять предложения.')}")
        return
    user_state[message.chat.id] = "predloshka"
    safe_msg(message.chat.id,
        f"📬 {st('Предложка')}\n"
        f"{SEP}\n"
        f"✏️ {st('Напиши своё предложение.')}\n"
        f"👁 {st('Его увидят только модераторы.')}\n"
        f"{SEP}")

# ── /bypass ───────────────────────────────────────────────────────────────────
@bot.message_handler(commands=['bypass'])
def bypass_cmd(message):
    uid = message.from_user.id
    register_user(message.from_user)
    if maintenance_active() and not is_admin(uid):
        safe_msg(message.chat.id, maintenance_text())
        return
    user_state[message.chat.id] = "awaiting_bypass_link"
    safe_msg(message.chat.id,
        f"⚡ {st('Bypass')}\n"
        f"{SEP}\n"
        f"🔗 {st('Вставь ссылку для обхода:')}")

# ── /admins ───────────────────────────────────────────────────────────────────
@bot.message_handler(commands=['admins'])
def admin_cmd(message):
    register_user(message.from_user)
    if not is_admin(message.from_user.id):
        safe_msg(message.chat.id,
            f"🚫 {st('Нет прав!')}\n"
            f"{SEP}\n"
            f"🔐 {st('Эта команда только для администраторов.')}")
        return
    show_admin_panel(message.chat.id)

# ── Bypass-логика ─────────────────────────────────────────────────────────────
_BYPASS_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)
_BYPASS_HEADERS = {
    "User-Agent": _BYPASS_UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
    "Connection": "keep-alive",
}

def _session() -> requests.Session:
    s = requests.Session()
    s.headers.update(_BYPASS_HEADERS)
    return s

def _is_valid_result(result: str, original_link: str) -> bool:
    """
    Проверяет что результат bypass — это реально обойдённая ссылка,
    а не мусор из HTML/JS. Правила:
      - если это URL: должен отличаться от оригинала и не быть JS-защитой
      - если не URL: минимум 8 символов, не содержит JS-мусор
    """
    if not result or len(result) < 5:
        return False
    # Список доменов, которые НЕ являются результатом обхода
    bad_domains = (
        "linkvertise.com", "loot.link", "work.ink", "cloudflare.com",
        "google.com/recaptcha", "hcaptcha.com", "cdn.jsdelivr.net",
        "ajax.googleapis.com", "fonts.googleapis.com",
    )
    if result.startswith("http"):
        # URL-результат: не должен указывать на ту же защиту
        if any(d in result for d in bad_domains):
            return False
        if result.rstrip("/") == original_link.rstrip("/"):
            return False
        return True
    # Не-URL результат (ключ): должен быть читаемым, не JS-кодом
    js_garbage = (
        "function", "return", "window", "document", "undefined",
        "innerHTML", "createElement", "cloudflare", "bootstrap",
        "jquery", "webpack", "module", "exports", "require",
    )
    if any(g in result.lower() for g in js_garbage):
        return False
    # Ключ должен состоять только из печатаемых символов без пробелов
    if re.search(r'\s', result):
        return False
    return True

def _detect_type(link: str) -> str:
    ll = link.lower()
    if any(d in ll for d in ["linkvertise.com", "link-to.net", "linkvertis.com",
                              "up-to-down.net"]):
        return "linkvertise"
    if "loot.link" in ll:
        return "loot_link"
    if "work.ink" in ll:
        return "work_ink"
    if "flux.li" in ll or "fluxteam.net" in ll:
        return "fluxus"
    if "delta.nexus" in ll or "deltanexus" in ll or "getdelta" in ll:
        return "delta"
    if "xenoexecutor" in ll or "xeno-executor" in ll:
        return "xeno"
    if "hydrogen" in ll:
        return "hydrogen"
    if "wave-executor" in ll or "waveexecutor" in ll:
        return "wave"
    if "solara" in ll:
        return "solara"
    if "codex" in ll and "getkey" in ll:
        return "codex"
    if "arceus" in ll:
        return "arceus"
    if "mediafire.com" in ll:
        return "mediafire"
    if "pastebin.com" in ll:
        return "pastebin"
    return "generic"

def _label_for_type(link_type: str) -> str:
    names = {
        "linkvertise": "Linkvertise",
        "loot_link":   "loot.link (Delta)",
        "work_ink":    "work.ink",
        "fluxus":      "Fluxus",
        "delta":       "Delta Executor",
        "xeno":        "Xeno Executor",
        "hydrogen":    "Hydrogen",
        "wave":        "Wave Executor",
        "solara":      "Solara",
        "codex":       "Codex",
        "arceus":      "Arceus X",
        "mediafire":   "MediaFire",
        "pastebin":    "Pastebin",
        "generic":     "Ссылка",
    }
    return names.get(link_type, "Ссылка")

# ── Bypass через публичные API ────────────────────────────────────────────────
# Каждый API возвращает реальный результат — обойдённый URL или ключ.
# Мы НЕ делаем скрейпинг HTML (там только JS-мусор).

_BYPASS_APIS = [
    # формат: (url_template, json_key_list)
    ("https://bypass.bot.nu/bypass?url={}", ["result", "bypassed_link", "destination"]),
    ("https://api.bypass.vip/bypass?url={}", ["result", "destination", "key"]),
    ("https://bypass-bots.vercel.app/bypass?url={}", ["result", "url", "destination"]),
    ("https://itzprecious.repl.co/bypass?link={}", ["link", "result"]),
]

def _try_apis(link: str, extra_check=None) -> str | None:
    """Перебирает все публичные bypass-API, возвращает первый валидный результат."""
    encoded = urllib.parse.quote(link, safe="")
    for template, json_keys in _BYPASS_APIS:
        url = template.format(encoded)
        try:
            r = requests.get(url, timeout=18, headers=_BYPASS_HEADERS)
            if r.status_code != 200:
                continue
            # Пробуем JSON
            try:
                data = r.json()
                # Провал если статус явно не успех
                status = data.get("status", "success")
                if status not in ("success", "ok", "200", True, 1):
                    continue
                for key in json_keys:
                    val = data.get(key)
                    if val and isinstance(val, str):
                        val = val.strip()
                        if _is_valid_result(val, link):
                            if extra_check is None or extra_check(val):
                                return val
            except Exception:
                pass
            # Если тело — просто URL (некоторые API возвращают plain text)
            text = r.text.strip()
            if text.startswith("http") and _is_valid_result(text, link):
                if extra_check is None or extra_check(text):
                    return text
        except Exception:
            continue
    return None

# ── Специальные обходчики ─────────────────────────────────────────────────────

def _bypass_mediafire(link: str) -> str | None:
    """MediaFire — прямая ссылка на скачивание без JS."""
    try:
        r = _session().get(link, timeout=15, allow_redirects=True)
        m = re.search(r'href="(https://download\d*\.mediafire\.com/[^"]+)"', r.text)
        if m:
            return m.group(1)
        # Запасной вариант через API MediaFire
        file_id = re.search(r'mediafire\.com/file/([^/]+)', link)
        if file_id:
            api = f"https://www.mediafire.com/api/1.5/file/get_links.php?quick_key={file_id.group(1)}&response_format=json"
            api_r = requests.get(api, timeout=10)
            data = api_r.json()
            links = data.get("response", {}).get("links", [{}])
            direct = links[0].get("normal_download") if links else None
            if direct:
                return direct
    except Exception:
        pass
    return None

def _bypass_pastebin(link: str) -> str | None:
    """Pastebin → raw-содержимое."""
    try:
        raw = re.sub(r'pastebin\.com/(?!raw)', 'pastebin.com/raw/', link)
        r = requests.get(raw, timeout=10, headers=_BYPASS_HEADERS)
        if r.status_code == 200 and r.text.strip():
            return r.text.strip()[:600]
    except Exception:
        pass
    return None

def _bypass_fluxus(link: str) -> str | None:
    """Fluxus checkpoint — ищем ?key= в цепочке редиректов."""
    try:
        s = _session()
        r = s.get(link, timeout=15, allow_redirects=True)
        # Ключ в финальном URL
        m = re.search(r'[?&]key=([A-Za-z0-9_\-]{8,})', r.url)
        if m:
            return m.group(1)
        # Checkpoint-ссылки внутри страницы
        checkpoints = re.findall(r'https?://flux\.li/[^\s"\'<>]+', r.text)
        for cp in checkpoints:
            try:
                r2 = s.get(cp, timeout=10, allow_redirects=True)
                m2 = re.search(r'[?&]key=([A-Za-z0-9_\-]{8,})', r2.url)
                if m2:
                    return m2.group(1)
            except Exception:
                continue
    except Exception:
        pass
    return _try_apis(link)

def _bypass_lootlink(link: str) -> str | None:
    """loot.link используется Delta; пробуем редирект-цепочку."""
    try:
        s = _session()
        # loot.link редиректит через несколько шагов
        r = s.get(link, timeout=15, allow_redirects=True)
        # Ключ в финальном URL
        m = re.search(r'[?&]key=([A-Za-z0-9_\-]{8,})', r.url)
        if m:
            return m.group(1)
        # loot.link иногда кладёт ключ в JSON на странице
        m2 = re.search(r'"key"\s*:\s*"([A-Za-z0-9_\-]{8,})"', r.text)
        if m2:
            return m2.group(1)
    except Exception:
        pass
    return _try_apis(link)

def _bypass_generic_redirect(link: str) -> str | None:
    """Для executor'ов с прямой redirect-цепочкой без JS-защиты."""
    try:
        s = _session()
        r = s.get(link, timeout=15, allow_redirects=True)
        # Ключ в финальном URL
        m = re.search(r'[?&]key=([A-Za-z0-9_\-]{8,})', r.url)
        if m:
            return m.group(1)
        # JSON-ответ с ключом
        try:
            data = r.json()
            for field in ("key", "result", "token"):
                v = data.get(field)
                if v and isinstance(v, str) and _is_valid_result(v, link):
                    return v
        except Exception:
            pass
    except Exception:
        pass
    return _try_apis(link)

# ── Главная функция ───────────────────────────────────────────────────────────
def bypass_link(link: str) -> tuple[str | None, str]:
    """
    Возвращает (результат, тип_ссылки).
    результат = None если обойти не удалось.
    """
    link_type = _detect_type(link)
    label = _label_for_type(link_type)

    if link_type == "mediafire":
        return _bypass_mediafire(link), label
    if link_type == "pastebin":
        return _bypass_pastebin(link), label
    if link_type == "fluxus":
        return _bypass_fluxus(link), label
    if link_type == "loot_link":
        return _bypass_lootlink(link), label
    if link_type in ("delta", "xeno", "hydrogen", "wave", "solara", "codex", "arceus"):
        # Executor'ы используют redirect-цепочки + linkvertise/loot.link
        result = _bypass_generic_redirect(link)
        if not result:
            result = _try_apis(link)
        return result, label
    # Linkvertise, work.ink, generic — только через API (scraping там бесполезен)
    result = _try_apis(link)
    return result, label

# ── Callback-хэндлеры ─────────────────────────────────────────────────────────
@bot.callback_query_handler(func=lambda call: call.data.startswith("copy_"))
def copy_key(call):
    key = call.data.replace("copy_", "")
    bot.answer_callback_query(call.id, st(f"Ключ: {key}"), show_alert=False)

@bot.callback_query_handler(func=lambda call: True)
def handle(call):
    chat_id = call.message.chat.id
    uid     = call.from_user.id
    data    = call.data

    register_user(call.from_user)

    # ── Подтверждение выполнения условий → выдача скрипта ────────────────────
    if data.startswith("link_done_"):
        key = data[len("link_done_"):]

        # Помечаем пользователя как прошедшего по ссылке
        if uid not in LINK_VERIFIED:
            LINK_VERIFIED.append(uid)
            save_link_verified()

        # Повторно проверяем подписку на канал
        if not is_subscribed(uid):
            markup = InlineKeyboardMarkup(row_width=1)
            markup.add(
                InlineKeyboardButton("📢 Подписаться на канал", url="https://t.me/Zhirick_script"),
                InlineKeyboardButton("✅ Я подписался!",         callback_data=f"link_done_{key}"),
            )
            bot.answer_callback_query(call.id, "❌ Ты ещё не подписан на канал!", show_alert=True)
            return

        # Оба условия выполнены
        if key in SCRIPTS:
            inc_script_stat(key)
            caption = (
                f"🎉 {st('Скрипт получен!')}\n"
                f"{SEP}\n"
                f"```lua\n{SCRIPTS[key]}\n```"
            )
            try:
                bot.delete_message(chat_id, call.message.message_id)
            except:
                pass
            send_photo(chat_id, "script_got", caption=caption, parse_mode="Markdown")
        else:
            bot.answer_callback_query(call.id, "❌ Скрипт не найден", show_alert=True)
        return

    # ── Предложка: удалить ────────────────────────────────────────────────────
    if data.startswith("sug_del_"):
        if not is_moderator(uid):
            bot.answer_callback_query(call.id, "🚫 Нет прав", show_alert=True)
            return
        sug_id = data[len("sug_del_"):]
        sug = SUGGESTIONS.get(sug_id)
        if sug:
            for mod_cid, msg_id in sug.get("deliveries", []):
                try:
                    bot.delete_message(mod_cid, msg_id)
                except:
                    pass
            del SUGGESTIONS[sug_id]
            save_suggestions()
        else:
            bot.answer_callback_query(call.id, "⚠️ Уже удалено")
        bot.answer_callback_query(call.id, "🗑 Предложение удалено")
        return

    # ── Предложка: мутить ─────────────────────────────────────────────────────
    if data.startswith("sug_mute_"):
        if not is_moderator(uid):
            bot.answer_callback_query(call.id, "🚫 Нет прав", show_alert=True)
            return
        # формат: sug_mute_<sug_id>_<user_id>
        # sug_id может быть числом, user_id — тоже число; берём последний кусок
        parts    = data.split("_")  # ['sug','mute','<id>','<uid>']
        mute_uid = int(parts[-1])
        sug_id   = parts[-2]
        if mute_uid not in MUTED:
            MUTED.append(mute_uid)
            save_muted()
        new_markup = InlineKeyboardMarkup()
        new_markup.add(
            InlineKeyboardButton("🗑 Удалить",  callback_data=f"sug_del_{sug_id}"),
            InlineKeyboardButton("✅ Замучен",  callback_data="noop"),
        )
        try:
            bot.edit_message_reply_markup(chat_id, call.message.message_id,
                                          reply_markup=new_markup)
        except:
            pass
        bot.answer_callback_query(call.id, f"🔇 Пользователь замучен", show_alert=True)
        return

    if data == "noop":
        bot.answer_callback_query(call.id)
        return

    # ── Помощь ────────────────────────────────────────────────────────────────
    if data == "help":
        send_help(chat_id)
        return

    # ── Предложка (кнопка /start) ─────────────────────────────────────────────
    if data == "predloshka":
        if maintenance_active() and not is_admin(uid):
            bot.answer_callback_query(call.id, "🔧 Тех. перерыв!", show_alert=True)
            return
        if is_muted(uid):
            bot.answer_callback_query(call.id, "🔇 Ты замучен!", show_alert=True)
            return
        user_state[chat_id] = "predloshka"
        safe_msg(chat_id,
            f"📬 {st('Предложка')}\n"
            f"{SEP}\n"
            f"✏️ {st('Напиши своё предложение.')}\n"
            f"👁 {st('Его увидят только модераторы.')}\n"
            f"{SEP}")
        return

    # ── Bypass ────────────────────────────────────────────────────────────────
    if data == "bypass":
        if maintenance_active() and not is_admin(uid):
            bot.answer_callback_query(call.id, "🔧 Тех. перерыв!", show_alert=True)
            return
        user_state[chat_id] = "awaiting_bypass_link"
        safe_msg(chat_id,
            f"⚡ {st('Bypass')}\n"
            f"{SEP}\n"
            f"🔗 {st('Вставь ссылку для обхода:')}")
        return

    # ── Панель (кнопка /start) ────────────────────────────────────────────────
    if data == "admin_panel":
        if not is_admin(uid):
            bot.answer_callback_query(call.id, "🚫 Нет прав!", show_alert=True)
            return
        show_admin_panel(chat_id)
        return

    # ── Всё остальное — только для админов ───────────────────────────────────
    if not is_admin(uid):
        bot.answer_callback_query(call.id, "🚫 Нет прав!")
        return

    # ── Статистика ────────────────────────────────────────────────────────────
    if data == "stats":
        show_stats(chat_id)
        return

    # ── Тех. перерыв ──────────────────────────────────────────────────────────
    if data == "maint_on":
        user_state[chat_id] = "maint_time"
        safe_msg(chat_id,
            f"🔧 {st('Тех. перерыв')}\n"
            f"{SEP}\n"
            f"⏱ {st('Введи время в минутах')}\n"
            f"💡 {st('(0 = без ограничения):')}")
        return

    if data == "maint_off":
        MAINTENANCE.update(active=False, reason="", until=0)
        bot.answer_callback_query(call.id, "✅ Тех. перерыв снят!")
        show_admin_panel(chat_id)
        return

    if data == "close_panel":
        try:
            bot.delete_message(chat_id, call.message.message_id)
        except:
            pass
        return

    # ── Скрипты ───────────────────────────────────────────────────────────────
    if data == "add_script":
        user_state[chat_id] = "add_script"
        safe_msg(chat_id,
            f"➕ {st('Добавить скрипт')}\n"
            f"{SEP}\n"
            f"📝 {st('Введи ключ и скрипт через запятую:')}\n"
            f"`ключ, loadstring(...)`",
            parse_mode="Markdown")

    elif data == "delete_script":
        user_state[chat_id] = "delete_script"
        safe_msg(chat_id,
            f"🗑 {st('Удалить скрипт')}\n"
            f"{SEP}\n"
            f"🔑 {st('Введи ключ скрипта:')}")

    elif data == "list_scripts":
        if not SCRIPTS:
            safe_msg(chat_id,
                f"📋 {st('Список скриптов')}\n"
                f"{SEP}\n"
                f"🗂 {st('Скриптов пока нет.')}")
        else:
            items = "\n".join(
                f"  🔹 `{k}` — {st('выдан')} {SCRIPT_STATS.get(k, 0)} {st('раз')}"
                for k in SCRIPTS
            )
            safe_msg(chat_id,
                f"📋 {st('Список скриптов')}\n"
                f"{SEP}\n{items}\n{SEP}\n"
                f"🗂 {st('Всего')}: {len(SCRIPTS)}",
                parse_mode="Markdown")

    elif data == "get_link":
        user_state[chat_id] = "get_link"
        keys_hint = (
            "\n".join(f"  • `{k}`" for k in SCRIPTS)
            if SCRIPTS else f"  {st('(скриптов нет)')}"
        )
        safe_msg(chat_id,
            f"📤 {st('Получить ссылку')}\n"
            f"{SEP}\n"
            f"📋 {st('Доступные ключи:')}\n{keys_hint}\n"
            f"{SEP}\n"
            f"🔑 {st('Введи ключ скрипта:')}",
            parse_mode="Markdown")

    # ── Управление админами ───────────────────────────────────────────────────
    elif data == "manage_admins":
        markup = InlineKeyboardMarkup(row_width=2)
        markup.add(
            InlineKeyboardButton("➕ Добавить", callback_data="add_admin"),
            InlineKeyboardButton("➖ Удалить",  callback_data="remove_admin"),
            InlineKeyboardButton("📋 Список",   callback_data="list_admins"),
            InlineKeyboardButton("🔙 Назад",    callback_data="back_to_admin"),
        )
        safe_msg(chat_id,
            f"👥 {st('Управление админами')}\n"
            f"{SEP}\n"
            f"👑 {st('Сейчас админов')}: {len(ADMINS)}",
            reply_markup=markup)

    elif data == "add_admin":
        user_state[chat_id] = "add_admin"
        safe_msg(chat_id,
            f"➕ {st('Добавить админа')}\n"
            f"{SEP}\n"
            f"🆔 {st('Введи Telegram ID пользователя:')}")

    elif data == "remove_admin":
        user_state[chat_id] = "remove_admin"
        safe_msg(chat_id,
            f"➖ {st('Удалить админа')}\n"
            f"{SEP}\n"
            f"🆔 {st('Введи ID для удаления:')}")

    elif data == "list_admins":
        items = "\n".join(f"  👑 `{a}`" for a in ADMINS)
        safe_msg(chat_id,
            f"👥 {st('Список админов')}\n"
            f"{SEP}\n{items}\n{SEP}\n"
            f"📊 {st('Всего')}: {len(ADMINS)}",
            parse_mode="Markdown")

    # ── Управление модераторами ───────────────────────────────────────────────
    elif data == "manage_mods":
        markup = InlineKeyboardMarkup(row_width=2)
        markup.add(
            InlineKeyboardButton("➕ Добавить", callback_data="add_mod"),
            InlineKeyboardButton("➖ Удалить",  callback_data="remove_mod"),
            InlineKeyboardButton("📋 Список",   callback_data="list_mods"),
            InlineKeyboardButton("🔙 Назад",    callback_data="back_to_admin"),
        )
        safe_msg(chat_id,
            f"🛡 {st('Управление модераторами')}\n"
            f"{SEP}\n"
            f"🛡 {st('Сейчас модераторов')}: {len(MODERATORS)}",
            reply_markup=markup)

    elif data == "add_mod":
        user_state[chat_id] = "add_mod"
        safe_msg(chat_id,
            f"➕ {st('Добавить модератора')}\n"
            f"{SEP}\n"
            f"🆔 {st('Введи Telegram ID пользователя:')}")

    elif data == "remove_mod":
        user_state[chat_id] = "remove_mod"
        safe_msg(chat_id,
            f"➖ {st('Удалить модератора')}\n"
            f"{SEP}\n"
            f"🆔 {st('Введи ID для удаления:')}")

    elif data == "list_mods":
        if not MODERATORS:
            safe_msg(chat_id,
                f"🛡 {st('Список модераторов')}\n"
                f"{SEP}\n"
                f"👀 {st('Модераторов пока нет.')}")
        else:
            items = "\n".join(f"  🛡 `{m}`" for m in MODERATORS)
            safe_msg(chat_id,
                f"🛡 {st('Список модераторов')}\n"
                f"{SEP}\n{items}\n{SEP}\n"
                f"📊 {st('Всего')}: {len(MODERATORS)}",
                parse_mode="Markdown")

    elif data == "back_to_admin":
        show_admin_panel(chat_id)

# ── Текстовые сообщения ───────────────────────────────────────────────────────
@bot.message_handler(func=lambda message: True)
def handle_text(message):
    chat_id = message.chat.id
    uid     = message.from_user.id
    state   = user_state.get(chat_id)

    register_user(message.from_user)

    if maintenance_active() and not is_admin(uid) and state != "awaiting_bypass_link":
        safe_msg(chat_id, maintenance_text())
        return

    # ── Тех. перерыв: ввод времени ───────────────────────────────────────────
    if state == "maint_time":
        try:
            mins = int(message.text.strip())
            if mins < 0:
                raise ValueError
        except ValueError:
            safe_msg(chat_id,
                f"❌ {st('Ошибка!')}\n"
                f"{SEP}\n"
                f"🔢 {st('Введи целое число минут (0 или больше).')}")
            return
        user_state[chat_id] = {"state": "maint_reason", "mins": mins}
        safe_msg(chat_id,
            f"📝 {st('Тех. перерыв')}\n"
            f"{SEP}\n"
            f"💬 {st('Введи причину перерыва:')}")
        return

    if isinstance(state, dict) and state.get("state") == "maint_reason":
        reason = message.text.strip()
        mins   = state["mins"]
        MAINTENANCE["active"] = True
        MAINTENANCE["reason"] = reason
        MAINTENANCE["until"]  = int(time.time()) + mins * 60 if mins > 0 else 0
        user_state[chat_id] = None
        dur = f"{mins} мин." if mins > 0 else "без ограничения"
        safe_msg(chat_id,
            f"🔧 {st('Тех. перерыв включён!')}\n"
            f"{SEP}\n"
            f"⏱ {st('Время')}: {dur}\n"
            f"📌 {st('Причина')}: {reason}\n"
            f"{SEP}\n"
            f"✅ {st('Готово!')}")
        show_admin_panel(chat_id)
        return

    # ── Предложка ─────────────────────────────────────────────────────────────
    if state == "predloshka":
        if is_muted(uid):
            safe_msg(chat_id,
                f"🔇 {st('Ты замучен!')}\n"
                f"{SEP}\n"
                f"😶 {st('Ты не можешь отправлять предложения.')}")
            user_state[chat_id] = None
            return

        text      = message.text.strip()
        sug_id    = next_sug_id()
        user_info = message.from_user
        name      = (user_info.first_name or "") + (" " + user_info.last_name if user_info.last_name else "")
        uname     = f"@{user_info.username}" if user_info.username else f"id:{uid}"

        deliveries = []
        for mod_id in list(set(ADMINS + MODERATORS)):
            try:
                sent = safe_msg(
                    mod_id,
                    f"📬 {st('Новое предложение!')}\n"
                    f"{SEP}\n"
                    f"👤 {st('От')}: {name} ({uname})\n"
                    f"🆔 {st('ID')}: `{uid}`\n"
                    f"{SEP}\n"
                    f"💬 {text}\n"
                    f"{SEP}",
                    reply_markup=moderator_buttons(sug_id, uid),
                    parse_mode="Markdown"
                )
                deliveries.append([mod_id, sent.message_id])
            except:
                pass

        SUGGESTIONS[sug_id] = {"user_id": uid, "text": text, "deliveries": deliveries}
        save_suggestions()

        safe_msg(chat_id,
            f"✅ {st('Предложение отправлено!')}\n"
            f"{SEP}\n"
            f"👁 {st('Модераторы скоро его рассмотрят.')}\n"
            f"🙏 {st('Спасибо за участие!')}")
        user_state[chat_id] = None
        return

    # ── Bypass ────────────────────────────────────────────────────────────────
    if state == "awaiting_bypass_link":
        if maintenance_active() and not is_admin(uid):
            safe_msg(chat_id, maintenance_text())
            user_state[chat_id] = None
            return
        link = message.text.strip()
        if not link.startswith("http"):
            safe_msg(chat_id,
                f"❌ {st('Это не ссылка!')}\n"
                f"{SEP}\n"
                f"🔗 {st('Вставь корректную http-ссылку.')}")
            return
        send_photo(chat_id, "loading",
                   caption=f"⚡ {st('Bypass запущен...')}\n{SEP}\n⏳ {st('Обрабатываю ссылку...')}")
        result, label = bypass_link(link)
        if result:
            # Определяем, URL это или ключ — чтобы показать правильный заголовок
            if result.startswith("http"):
                result_label = st("Обойдённая ссылка")
                result_line  = result
            else:
                result_label = st("Ключ")
                result_line  = f"`{result}`"
            send_photo(chat_id, "bypass_success",
                       caption=(
                           f"✅ {st('Bypass успешен!')}  •  {label}\n"
                           f"{SEP}\n"
                           f"🔓 {result_label}:\n"
                           f"{result_line}\n"
                           f"{SEP}"
                       ),
                       parse_mode="Markdown")
        else:
            safe_msg(chat_id,
                f"😔 {st('Не удалось обойти ссылку.')}\n"
                f"{SEP}\n"
                f"🔎 {st('Тип')}: {label}\n"
                f"💡 {st('Возможные причины:')}\n"
                f"  • {st('Ссылка уже истекла или недействительна')}\n"
                f"  • {st('Сервис временно недоступен')}\n"
                f"  • {st('Попробуй чуть позже или другую ссылку')}")
        user_state[chat_id] = None
        return

    # ── Скрипты ───────────────────────────────────────────────────────────────
    elif state == "add_script":
        try:
            key, script = message.text.split(",", 1)
            key = key.strip()
            if not key:
                raise ValueError("empty key")
            SCRIPTS[key] = script.strip()
            save_scripts()
            safe_msg(chat_id,
                f"✅ {st('Скрипт добавлен!')}\n"
                f"{SEP}\n"
                f"🔑 {st('Ключ')}: `{key}`",
                parse_mode="Markdown")
        except:
            safe_msg(chat_id,
                f"❌ {st('Ошибка!')}\n"
                f"{SEP}\n"
                f"📝 {st('Формат')}: `ключ, loadstring(...)`",
                parse_mode="Markdown")
        user_state[chat_id] = None
        show_admin_panel(chat_id)

    elif state == "delete_script":
        key = message.text.strip()
        if key in SCRIPTS:
            del SCRIPTS[key]
            SCRIPT_STATS.pop(key, None)
            save_scripts()
            save_script_stats()
            safe_msg(chat_id,
                f"🗑 {st('Скрипт удалён!')}\n"
                f"{SEP}\n"
                f"🔑 {st('Ключ')}: `{key}`",
                parse_mode="Markdown")
        else:
            safe_msg(chat_id,
                f"❌ {st('Скрипт не найден!')}\n"
                f"{SEP}\n"
                f"🔎 {st('Проверь правильность ключа.')}")
        user_state[chat_id] = None
        show_admin_panel(chat_id)

    elif state == "get_link":
        key = message.text.strip()
        if key in SCRIPTS:
            try:
                link = f"https://t.me/{BOT_USERNAME}?start={key}"
                safe_msg(chat_id,
                    f"📤 {st('Ссылка на скрипт')}\n"
                    f"{SEP}\n"
                    f"🔑 {st('Ключ')}: <code>{key}</code>\n"
                    f"🔗 {link}\n"
                    f"{SEP}",
                    parse_mode="HTML")
            except Exception as e:
                safe_msg(chat_id, f"❌ Ошибка при генерации ссылки: {e}")
        else:
            available = ", ".join(f"`{k}`" for k in SCRIPTS) or "нет скриптов"
            safe_msg(chat_id,
                f"❌ {st('Скрипт не найден!')}\n"
                f"{SEP}\n"
                f"🔎 {st('Проверь правильность ключа.')}\n"
                f"📋 Доступные: {available}",
                parse_mode="Markdown")
        user_state[chat_id] = None
        show_admin_panel(chat_id)

    # ── Управление админами ───────────────────────────────────────────────────
    elif state == "add_admin":
        try:
            new_uid = int(message.text.strip())
            if new_uid in ADMINS:
                safe_msg(chat_id, f"⚠️ {st('Этот пользователь уже админ!')}")
            else:
                ADMINS.append(new_uid)
                save_admins()
                safe_msg(chat_id,
                    f"✅ {st('Администратор добавлен!')}\n"
                    f"{SEP}\n"
                    f"👑 {st('ID')}: `{new_uid}`",
                    parse_mode="Markdown")
        except:
            safe_msg(chat_id, f"❌ {st('Ошибка!')} {st('Введи корректный ID.')}")
        user_state[chat_id] = None
        show_admin_panel(chat_id)

    elif state == "remove_admin":
        try:
            rem_uid = int(message.text.strip())
            if rem_uid == ADMIN_ID:
                safe_msg(chat_id, f"🚫 {st('Нельзя удалить главного администратора!')}")
            elif rem_uid in ADMINS:
                ADMINS.remove(rem_uid)
                save_admins()
                safe_msg(chat_id,
                    f"🗑 {st('Администратор удалён!')}\n"
                    f"{SEP}\n"
                    f"🆔 {st('ID')}: `{rem_uid}`",
                    parse_mode="Markdown")
            else:
                safe_msg(chat_id, f"❌ {st('Администратор не найден. Проверь ID.')}")
        except:
            safe_msg(chat_id, f"❌ {st('Ошибка!')} {st('Введи корректный ID.')}")
        user_state[chat_id] = None
        show_admin_panel(chat_id)

    # ── Управление модераторами ───────────────────────────────────────────────
    elif state == "add_mod":
        try:
            new_uid = int(message.text.strip())
            if new_uid in MODERATORS:
                safe_msg(chat_id, f"⚠️ {st('Этот пользователь уже модератор!')}")
            else:
                MODERATORS.append(new_uid)
                save_moderators()
                safe_msg(chat_id,
                    f"✅ {st('Модератор добавлен!')}\n"
                    f"{SEP}\n"
                    f"🛡 {st('ID')}: `{new_uid}`",
                    parse_mode="Markdown")
        except:
            safe_msg(chat_id, f"❌ {st('Ошибка!')} {st('Введи корректный ID.')}")
        user_state[chat_id] = None
        show_admin_panel(chat_id)

    elif state == "remove_mod":
        try:
            rem_uid = int(message.text.strip())
            if rem_uid in MODERATORS:
                MODERATORS.remove(rem_uid)
                save_moderators()
                safe_msg(chat_id,
                    f"🗑 {st('Модератор удалён!')}\n"
                    f"{SEP}\n"
                    f"🆔 {st('ID')}: `{rem_uid}`",
                    parse_mode="Markdown")
            else:
                safe_msg(chat_id, f"❌ {st('Модератор не найден. Проверь ID.')}")
        except:
            safe_msg(chat_id, f"❌ {st('Ошибка!')} {st('Введи корректный ID.')}")
        user_state[chat_id] = None
        show_admin_panel(chat_id)

# ── Запуск polling с авто-перезапуском ───────────────────────────────────────
print("✅ Бот запущен!")
bot.remove_webhook()
while True:
    try:
        bot.polling(non_stop=True, interval=3, timeout=30)
    except Exception as e:
        print(f"[polling error] {
