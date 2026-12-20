from datetime import datetime
import json
import os
import random
import threading
import time
import uuid
from flask import Flask, request
import psycopg2
import requests
import telebot
from telebot import types

# ==================== CONFIGURATION ====================
BOT_TOKEN = os.environ.get("BOT_TOKEN")
SMM_API_KEY = os.environ.get("SMM_API_KEY")

if not BOT_TOKEN:
  raise ValueError("BOT_TOKEN environment variable is not set!")

RENDER_URL = os.environ.get(
    "RENDER_URL", "https://smm-telegram-bot-w9s6.onrender.com"
)
RENDER_URL = RENDER_URL.strip().rstrip("/")
if not RENDER_URL.startswith("http"):
  RENDER_URL = f"https://{RENDER_URL}"

SMM_API_URL = "https://xmediasmm.in/api/v2"

ADMIN_ID = 6658716591
UPI_ID = "arshad79@ptyes"
QR_CODE_URL = (
    "https://cdn.phototourl.com/member/2026-09-29-6a461151-8c48-4048-9f68-b67201cd71ef.jpg"
)
ADMIN_USERNAME = "@Socialpookiehelp"

bot = telebot.TeleBot(BOT_TOKEN)
app = Flask(__name__)
user_order_state = {}

cached_services = []

MENU_BUTTONS = [
    "🛍 Select Platform",
    "🔥 Trending Services",
    "🏷 Sasti Services (Cheapest)",
    "💰 My Balance",
    "📜 My Orders",
    "💳 Add Funds (QR & UPI)",
    "🎁 Refer & Earn",
    "🎁 Claim Free Trial",
    "♻️ Request Refill",
    "🤖 AI Caption Generator",
    "🔑 Reseller API",
    "📞 Support",
    "👑 View All Users",
]

# ==================== DATABASE SETUP ====================
DATABASE_URL = os.environ.get("DATABASE_URL")


def get_db_connection():
  if DATABASE_URL:
    return psycopg2.connect(DATABASE_URL)
  raise ValueError("DATABASE_URL environment variable is not set!")


def init_db():
  try:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "CREATE TABLE IF NOT EXISTS users (user_id BIGINT PRIMARY KEY, balance"
        " REAL DEFAULT 0.0)"
    )
    cursor.execute(
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS referred_by BIGINT DEFAULT"
        " 0"
    )
    cursor.execute(
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS points INTEGER DEFAULT 0"
    )
    cursor.execute(
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS has_claimed_trial BOOLEAN"
        " DEFAULT FALSE"
    )
    cursor.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS api_key TEXT")

    cursor.execute(
        "CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value REAL)"
    )
    cursor.execute(
        "CREATE TABLE IF NOT EXISTS orders (id SERIAL PRIMARY KEY, order_id"
        " TEXT, user_id BIGINT, service_name TEXT, link TEXT, quantity INTEGER,"
        " cost REAL, date_time TEXT)"
    )
    cursor.execute(
        "CREATE TABLE IF NOT EXISTS pending_funds (user_id BIGINT PRIMARY KEY,"
        " amount REAL, time TIMESTAMP)"
    )
    cursor.execute(
        "CREATE TABLE IF NOT EXISTS refills (refill_id SERIAL PRIMARY KEY,"
        " order_id TEXT, user_id BIGINT, status TEXT DEFAULT 'Pending',"
        " requested_at TIMESTAMP DEFAULT NOW())"
    )

    cursor.execute(
        "INSERT INTO settings (key, value) VALUES ('profit_margin', 40.0) ON"
        " CONFLICT (key) DO NOTHING"
    )
    cursor.execute(
        "INSERT INTO settings (key, value) VALUES ('instagram_views_margin',"
        " 60.0) ON CONFLICT (key) DO NOTHING"
    )
    conn.commit()
    cursor.close()
    conn.close()
  except Exception as e:
    print("Database Init Error:", e)


init_db()

# ==================== DYNAMIC ORDER COUNT LOGIC ====================
DATA_FILE = "bot_stats.json"


def get_updated_count():
  try:
    if os.path.exists(DATA_FILE):
      with open(DATA_FILE, "r") as f:
        data = json.load(f)
    else:
      data = {"count": 70000, "last_updated": str(datetime.now().date())}

    today_str = str(datetime.now().date())
    if data.get("last_updated") != today_str:
      data["count"] += random.randint(300, 700)
      data["last_updated"] = today_str
      with open(DATA_FILE, "w") as f:
        json.dump(data, f)

    return data.get("count", 70000)
  except Exception as e:
    print("Stats error:", e)
    return 70000


# ==================== FAST BACKGROUND SERVICE FETCHER ====================
def fetch_services_background():
  global cached_services
  while True:
    try:
      response = requests.post(
          SMM_API_URL,
          data={"key": SMM_API_KEY, "action": "services"},
          timeout=10,
      )
      if response.status_code == 200:
        res_data = response.json()
        if isinstance(res_data, list) and len(res_data) > 0:
          cached_services = res_data
    except Exception as e:
      print("Background fetch error:", e)
    time.sleep(120)


def get_cached_smm_services():
  global cached_services
  if not cached_services:
    try:
      response = requests.post(
          SMM_API_URL,
          data={"key": SMM_API_KEY, "action": "services"},
          timeout=4,
      )
      if response.status_code == 200:
        res_data = response.json()
        if isinstance(res_data, list):
          cached_services = res_data
    except Exception:
      pass
  return cached_services


def get_user(user_id):
  conn = get_db_connection()
  cursor = conn.cursor()
  cursor.execute(
      "SELECT balance, points, api_key FROM users WHERE user_id = %s",
      (user_id,),
  )
  row = cursor.fetchone()
  cursor.close()
  conn.close()
  return row


def register_user(user_id):
  conn = get_db_connection()
  cursor = conn.cursor()
  cursor.execute(
      "INSERT INTO users (user_id, balance, referred_by, points,"
      " has_claimed_trial) VALUES (%s, 0.0, 0, 0, FALSE) ON CONFLICT (user_id)"
      " DO NOTHING",
      (user_id,),
  )
  conn.commit()
  cursor.close()
  conn.close()


def update_balance(user_id, amount):
  conn = get_db_connection()
  cursor = conn.cursor()
  cursor.execute(
      "UPDATE users SET balance = balance + %s WHERE user_id = %s",
      (amount, user_id),
  )
  conn.commit()
  cursor.close()
  conn.close()


def get_profit_margin():
  conn = get_db_connection()
  cursor = conn.cursor()
  cursor.execute("SELECT value FROM settings WHERE key = 'profit_margin'")
  row = cursor.fetchone()
  cursor.close()
  conn.close()
  return row[0] if row else 40.0


def get_instagram_views_margin():
  conn = get_db_connection()
  cursor = conn.cursor()
  cursor.execute(
      "SELECT value FROM settings WHERE key = 'instagram_views_margin'"
  )
  row = cursor.fetchone()
  cursor.close()
  conn.close()
  return row[0] if row else 60.0


def is_instagram_views_service(service_name, category_name):
  name = (service_name or "").lower()
  cat = (category_name or "").lower()
  return (
      "instagram" in cat or "ig" in cat or "instagram" in name or "ig" in name
  ) and ("view" in name or "view" in cat)


def calculate_selling_price(wholesale_rate, service_name="", category_name=""):
  try:
    wholesale_rate = float(wholesale_rate)
  except Exception:
    wholesale_rate = 0.0

  margin_percent = (
      get_instagram_views_margin()
      if is_instagram_views_service(service_name, category_name)
      else get_profit_margin()
  )
  return round(wholesale_rate + (wholesale_rate * (margin_percent / 100.0)), 2)


def clear_user_state(user_id):
  user_order_state.pop(user_id, None)


# ==================== KEYBOARDS ====================
def main_menu(user_id):
  markup = types.ReplyKeyboardMarkup(row_width=2, resize_keyboard=True)
  markup.add(
      types.KeyboardButton("🛍 Select Platform"),
      types.KeyboardButton("🔥 Trending Services"),
      types.KeyboardButton("🏷 Sasti Services (Cheapest)"),
      types.KeyboardButton("💰 My Balance"),
      types.KeyboardButton("📜 My Orders"),
      types.KeyboardButton("💳 Add Funds (QR & UPI)"),
      types.KeyboardButton("🎁 Refer & Earn"),
      types.KeyboardButton("🎁 Claim Free Trial"),
      types.KeyboardButton("♻️ Request Refill"),
      types.KeyboardButton("🤖 AI Caption Generator"),
      types.KeyboardButton("🔑 Reseller API"),
      types.KeyboardButton("📞 Support"),
  )
  if user_id == ADMIN_ID:
    markup.add(types.KeyboardButton("👑 View All Users"))
  return markup


def platforms_inline_menu():
  markup = types.InlineKeyboardMarkup(row_width=2)
  markup.add(
      types.InlineKeyboardButton(
          "👑 IG Followers Only", callback_data="plat_ig_followers_0"
      )
  )
  markup.add(
      types.InlineKeyboardButton(
          "📸 Instagram All", callback_data="plat_instagram_0"
      ),
      types.InlineKeyboardButton("✈️ Telegram", callback_data="plat_telegram_0"),
      types.InlineKeyboardButton("▶️ YouTube", callback_data="plat_youtube_0"),
      types.InlineKeyboardButton("📘 Facebook", callback_data="plat_facebook_0"),
      types.InlineKeyboardButton(
          "🐦 Twitter (X)", callback_data="plat_twitter_0"
      ),
      types.InlineKeyboardButton("💬 WhatsApp", callback_data="plat_whatsapp_0"),
  )
  return markup


# ==================== HANDLERS ====================
@bot.message_handler(commands=["start"])
def start_handler(message):
  user_id = message.from_user.id
  clear_user_state(user_id)
  register_user(user_id)

  text_parts = message.text.split()
  if len(text_parts) > 1 and text_parts[1].startswith("ref_"):
    try:
      referrer_id = int(text_parts[1].replace("ref_", ""))
      if referrer_id != user_id:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT referred_by FROM users WHERE user_id = %s", (user_id,)
        )
        row = cursor.fetchone()
        if row and row[0] == 0:
          cursor.execute(
              "UPDATE users SET referred_by = %s WHERE user_id = %s",
              (referrer_id, user_id),
          )
          cursor.execute(
              "SELECT points, balance FROM users WHERE user_id = %s",
              (referrer_id,),
          )
          ref_row = cursor.fetchone()
          if ref_row:
            earned_points = random.randint(30, 70)
            new_points = ref_row[0] + earned_points
            new_balance = ref_row[1]
            if new_points >= 100:
              new_balance += (new_points // 100) * 1.5
              new_points %= 100
            cursor.execute(
                "UPDATE users SET points = %s, balance = %s WHERE user_id = %s",
                (new_points, new_balance, referrer_id),
            )
            conn.commit()
            try:
              bot.send_message(
                  referrer_id,
                  f"🎉 *New Referral!* Aapko **{earned_points} points** mile!",
                  parse_mode="Markdown",
              )
            except Exception:
              pass
        cursor.close()
        conn.close()
    except Exception as e:
      print("Referral error:", e)

  total_orders = get_updated_count()
  bot.send_message(
      message.chat.id,
      f"✨ **Namaste {message.from_user.first_name}!** ✨\n\n"
      f"🚀 Total Successful Orders: **{total_orders:,}+**\n\n"
      "Welcome to Social Media Services Bot!",
      parse_mode="Markdown",
      reply_markup=main_menu(user_id),
  )


@bot.message_handler(func=lambda m: m.text == "👑 View All Users")
def handle_admin_users_button(message):
  if message.from_user.id != ADMIN_ID:
    bot.reply_to(message, "❌ Yeh feature sirf Admin ke liye hai!")
    return

  conn = get_db_connection()
  cursor = conn.cursor()
  cursor.execute("SELECT COUNT(*) FROM users")
  total_users = cursor.fetchone()[0]
  cursor.execute(
      "SELECT user_id, balance FROM users ORDER BY user_id DESC LIMIT 20"
  )
  all_users = cursor.fetchall()
  cursor.close()
  conn.close()

  if total_users == 0:
    bot.reply_to(message, "⚠️ Database mein koi user nahi hai!")
    return

  inline_markup = types.InlineKeyboardMarkup()
  for u_id, u_bal in all_users:
    inline_markup.add(
        types.InlineKeyboardButton(
            f"👤 ID: {u_id} | ₹{u_bal:.2f}", callback_data=f"userdetail_{u_id}"
        )
    )

  bot.send_message(
      message.chat.id,
      f"📊 **ADMIN PANEL - USERS LIST**\n\n👥 **Total Users:** `{total_users}`",
      parse_mode="Markdown",
      reply_markup=inline_markup,
  )


@bot.message_handler(commands=["addfunds"])
def addfunds_command(message):
  ask_amount_logic(
      message.chat.id, message.from_user.id, message.from_user.first_name
  )


@bot.message_handler(commands=["freetrial"])
def freetrial_command(message):
  user_id = message.from_user.id
  register_user(user_id)
  try:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT has_claimed_trial FROM users WHERE user_id = %s", (user_id,)
    )
    row = cursor.fetchone()
    if row and row[0]:
      bot.reply_to(
          message,
          "❌ Aap pehle hi apna **Free Trial** claim kar chuke hain!",
          parse_mode="Markdown",
      )
    else:
      free_bonus = round(random.uniform(0.58, 1.50), 2)
      cursor.execute(
          "UPDATE users SET balance = balance + %s, has_claimed_trial = TRUE"
          " WHERE user_id = %s",
          (free_bonus, user_id),
      )
      conn.commit()
      bot.reply_to(
          message,
          f"🎉 **Free Trial Claimed!** Wallet mein `₹{free_bonus}` add ho gaye.",
          parse_mode="Markdown",
      )
    cursor.close()
    conn.close()
  except Exception as e:
    bot.reply_to(message, f"⚠️ Error: {str(e)}")


def ask_amount_logic(chat_id, user_id, first_name):
  msg = bot.send_message(
      chat_id,
      "💰 **Kitna amount add karna chahte hain?**\n(Minimum ₹10)",
      parse_mode="Markdown",
  )
  bot.register_next_step_handler(msg, process_payment_amount)


def process_payment_amount(message):
  user_id = message.from_user.id
  if message.text and any(btn in message.text for btn in MENU_BUTTONS):
    clear_user_state(user_id)
    handle_menu_buttons(message)
    return

  try:
    amount_rs = float(message.text.strip())
    if amount_rs < 10:
      bot.reply_to(message, "❌ Minimum amount ₹10 hai.")
      ask_amount_logic(message.chat.id, user_id, message.from_user.first_name)
      return

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO pending_funds (user_id, amount, time) VALUES (%s, %s,"
        " NOW()) ON CONFLICT (user_id) DO UPDATE SET amount = EXCLUDED.amount,"
        " time = NOW()",
        (user_id, amount_rs),
    )
    conn.commit()
    cursor.close()
    conn.close()

    bot.send_photo(
        message.chat.id,
        photo=QR_CODE_URL,
        caption=(
            f"🆔 **UPI ID:** `{UPI_ID}`\n"
            f"💰 **Payable Amount:** `₹{amount_rs}`\n"
            "Payment ke baad UTR ya Screenshot yahin bhejein."
        ),
        parse_mode="Markdown",
    )
  except ValueError:
    bot.reply_to(message, "❌ Valid number likhein (jaise: 50 ya 100).")


@bot.message_handler(func=lambda m: m.text in MENU_BUTTONS)
def handle_menu_buttons(message):
  user_id = message.from_user.id
  text = message.text
  clear_user_state(user_id)
  register_user(user_id)

  if text == "🛍 Select Platform":
    bot.send_message(
        message.chat.id,
        "👇 **Select Platform or Category:**",
        parse_mode="Markdown",
        reply_markup=platforms_inline_menu(),
    )
  elif text == "🏷 Sasti Services (Cheapest)":
    services = get_cached_smm_services()
    if not services:
      bot.reply_to(message, "❌ Services load nahi ho pa rahi hain.")
      return

    cheapest_matches = []
    for s in services:
      try:
        price = float(
            calculate_selling_price(
                s.get("rate", 0), s.get("name", ""), s.get("category", "")
            )
        )
        s_copy = dict(s)
        s_copy["calculated_price"] = price
        cheapest_matches.append(s_copy)
      except Exception:
        continue

    cheapest_matches.sort(key=lambda x: x["calculated_price"])
    top_cheapest = cheapest_matches[:12]

    list_text = "🏷 *TOP CHEAPEST SERVICES (ALL CATEGORIES)* 🏷\n\n```text\n"
    markup = types.InlineKeyboardMarkup()
    for idx, s in enumerate(top_cheapest, start=1):
      sid = str(s.get("service"))
      price = s["calculated_price"]
      list_text += (
          f"{idx}. ID:{sid} | ₹{price:.2f}/1K\n   {s.get('name', '')}\n\n"
      )
      markup.add(
          types.InlineKeyboardButton(
              f"🛒 #{idx} (ID: {sid} - ₹{price:.2f})", callback_data=f"srv_{sid}"
          )
      )
    list_text += "```"
    bot.send_message(
        message.chat.id, list_text, parse_mode="Markdown", reply_markup=markup
    )
  elif text == "🔥 Trending Services":
    services = get_cached_smm_services()
    matches = [
        s
        for s in services
        if any(
            k in s.get("name", "").lower()
            for k in ["follower", "subscriber", "view", "like"]
        )
    ][:10]
    if not matches:
      bot.reply_to(message, "❌ Koi trending service nahi mili.")
      return
    markup = types.InlineKeyboardMarkup()
    text_out = "🔥 *TOP TRENDING SERVICES* 🔥\n\n"
    for i, s in enumerate(matches, 1):
      sid = str(s.get("service"))
      price = calculate_selling_price(
          s.get("rate", 0), s.get("name", ""), s.get("category", "")
      )
      text_out += f"{i}. ID:{sid} | ₹{price}/1K - {s.get('name', '')}\n"
      markup.add(
          types.InlineKeyboardButton(
              f"🛒 #{i} (ID: {sid})", callback_data=f"srv_{sid}"
          )
      )
    bot.send_message(
        message.chat.id, text_out, parse_mode="Markdown", reply_markup=markup
    )
  elif text == "💰 My Balance":
    row = get_user(user_id)
    bal, pts = (row[0], row[1]) if row else (0.0, 0)
    bot.reply_to(
        message,
        f"💰 **Balance:** ₹{bal:.2f}\n⭐ **Points:** {pts}",
        parse_mode="Markdown",
    )
  elif text == "📜 My Orders":
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT order_id, service_name, quantity, cost FROM orders WHERE"
        " user_id = %s ORDER BY id DESC LIMIT 5",
        (user_id,),
    )
    rows = cursor.fetchall()
    cursor.close()
    conn.close()
    if not rows:
      bot.reply_to(message, "📜 No orders found.")
    else:
      msg = "📜 **Recent Orders:**\n" + "\n".join(
          f"🆔 `{r[0]}` | {r[1]} | Qty: {r[2]} | ₹{r[3]}" for r in rows
      )
      bot.reply_to(message, msg, parse_mode="Markdown")
  elif text == "💳 Add Funds (QR & UPI)":
    ask_amount_logic(
        message.chat.id, message.from_user.id, message.from_user.first_name
    )
  elif text == "🎁 Refer & Earn":
    bot_info = bot.get_me()
    bot.reply_to(
        message,
        f"🔗 https://t.me/{bot_info.username}?start=ref_{user_id}",
        parse_mode="Markdown",
    )
  elif text == "🎁 Claim Free Trial":
    freetrial_command(message)
  elif text == "♻️ Request Refill":
    bot.reply_to(message, "♻️ Apne orders se Refill request karein.")
  elif text == "🤖 AI Caption Generator":
    msg = bot.send_message(message.chat.id, "🤖 Topic likhein:")
    bot.register_next_step_handler(
        msg,
        lambda m: bot.reply_to(m, f"✨ Viral #{(m.text or 'reel').strip()}"),
    )
  elif text == "🔑 Reseller API":
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT api_key FROM users WHERE user_id = %s", (user_id,))
    row = cursor.fetchone()
    apikey = row[0] if row and row[0] else uuid.uuid4().hex
    cursor.execute(
        "UPDATE users SET api_key = %s WHERE user_id = %s", (apikey, user_id)
    )
    conn.commit()
    cursor.close()
    conn.close()
    bot.reply_to(
        message,
        f"🌐 `{RENDER_URL}/api/v2`\n🔑 `{apikey}`",
        parse_mode="Markdown",
    )
  elif text == "📞 Support":
    bot.send_message(message.chat.id, f"🤝 Support: {ADMIN_USERNAME}")


@bot.callback_query_handler(func=lambda call: True)
def callback_listener(call):
  chat_id = call.message.chat.id
  user_id = call.from_user.id

  if call.data.startswith("srv_"):
    service_id = call.data.replace("srv_", "")
    bot.answer_callback_query(call.id)
    user_order_state[user_id] = {"service_id": service_id}
    msg = bot.send_message(chat_id, "🔗 Apna Link bhejein:")
    bot.register_next_step_handler(msg, process_order_link)
  elif call.data.startswith("plat_"):
    bot.answer_callback_query(call.id, "Loading...")
    services = get_cached_smm_services()
    markup = types.InlineKeyboardMarkup()
    for s in services[:5]:
      sid = str(s.get("service"))
      markup.add(
          types.InlineKeyboardButton(
              f"🛒 ID: {sid} - {s.get('name', '')[:25]}",
              callback_data=f"srv_{sid}",
          )
      )
    bot.edit_message_text(
        "📋 Top Services:", chat_id, call.message.message_id, reply_markup=markup
    )


def process_order_link(message):
  user_id = message.from_user.id
  if user_id not in user_order_state:
    return
  user_order_state[user_id]["link"] = message.text.strip()
  msg = bot.send_message(message.chat.id, "📊 Quantity likhein:")
  bot.register_next_step_handler(msg, process_order_quantity)


def process_order_quantity(message):
  user_id = message.from_user.id
  state = user_order_state.pop(user_id, None)
  if not state:
    return
  try:
    qty = int(message.text.strip())
    payload = {
        "key": SMM_API_KEY,
        "action": "add",
        "service": state["service_id"],
        "link": state["link"],
        "quantity": qty,
    }
    res = requests.post(SMM_API_URL, data=payload, timeout=10).json()
    if "order" in res:
      bot.reply_to(message, f"✅ Order Placed! ID: `{res['order']}`")
    else:
      bot.reply_to(message, f"❌ Error: {res.get('error', 'Failed')}")
  except Exception as e:
    bot.reply_to(message, f"❌ Error: {e}")


# ==================== FLASK API & WEBHOOK ROUTES ====================
@app.route("/")
def home():
  return "Bot is running via Webhook!"


@app.route("/setwebhook")
def manual_set_webhook():
  try:
    ok = bot.set_webhook(url=f"{RENDER_URL}/{BOT_TOKEN}")
    return f"Webhook set: {ok}", 200
  except Exception as e:
    return f"Error: {e}", 500


@app.route("/api/v2", methods=["POST"])
def reseller_api_v2():
  payload = request.get_json(silent=True) or {}
  api_key = request.form.get("key") or payload.get("key")
  action = request.form.get("action") or payload.get("action")
  if not api_key:
    return json.dumps({"error": "API key is missing"}), 400
  if action == "services":
    return json.dumps(get_cached_smm_services()), 200
  return json.dumps({"error": "Invalid action"}), 400


@app.route(f"/{BOT_TOKEN}", methods=["POST"])
def telegram_webhook():
  if request.headers.get("content-type") == "application/json":
    try:
      update = types.Update.de_json(request.get_data().decode("utf-8"))
      bot.process_new_updates([update])
      return "OK", 200
    except Exception as e:
      print(f"Webhook processing error: {e}")
      return "OK", 200
  return "Forbidden", 403


def keep_alive():
  while True:
    try:
      requests.get(RENDER_URL, timeout=5)
    except Exception:
      pass
    time.sleep(300)


with app.app_context():
  threading.Thread(target=fetch_services_background, daemon=True).start()
  threading.Thread(target=keep_alive, daemon=True).start()
  try:
    bot.set_webhook(url=f"{RENDER_URL}/{BOT_TOKEN}")
  except Exception as e:
    print(f"Webhook setup error: {e}")

if __name__ == "__main__":
  port = int(os.environ.get("PORT", 10000))
  app.run("0.0.0.0", port)
