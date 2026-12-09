"""
Osteowell savdo va sovrinli qur'a Telegram boti
Python 3.10+
Kutubxona: python-telegram-bot==21.6

Ishga tushirish:
1) pip install -r requirements.txt
2) BOT_TOKEN va ADMIN_ID ni environment variable qilib kiriting.
3) python osteowell_bot.py

Linux/macOS:
export BOT_TOKEN="BotFather bergan token"
export ADMIN_ID="Telegram raqamli user ID"
python osteowell_bot.py

Windows PowerShell:
$env:BOT_TOKEN="BotFather bergan token"
$env:ADMIN_ID="Telegram raqamli user ID"
python osteowell_bot.py

Eslatma: BOT_TOKENni hech kimga yubormang.
"""

import os
import math
import random
import sqlite3
import logging
from datetime import datetime
from functools import wraps

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    KeyboardButton, ReplyKeyboardMarkup, ReplyKeyboardRemove
)
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    ConversationHandler, ContextTypes, filters
)

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID_RAW = os.getenv("ADMIN_ID", "").strip()
if not BOT_TOKEN or not ADMIN_ID_RAW:
    raise RuntimeError("BOT_TOKEN va ADMIN_ID environment variablelarini kiriting.")
ADMIN_ID = int(ADMIN_ID_RAW)

DB_PATH = os.getenv("DB_PATH", "osteowell.sqlite3")
ASK_NAME, ASK_PHONE, ASK_PACKS = range(3)

PRIZES = {
    30: "Aqlli smart soat",
    50: "Planshet",
    100: "Smartfon",
    200: "Televizor",
    300: "Qo‘shimcha sovg‘alar (termos, qozon nabor, blender yoki pul mukofoti)",
    500: "Bosh sovrinlar: 3 kunlik O‘zbekiston bo‘ylab sayohat va qimmatbaho sovg‘alar",
}

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO
)
log = logging.getLogger("osteowell")


def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                full_name TEXT NOT NULL,
                phone TEXT NOT NULL,
                joined_at TEXT NOT NULL
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS sales (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                packs INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                reviewed_at TEXT,
                reviewed_by INTEGER
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS draws (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                threshold INTEGER NOT NULL,
                prize TEXT NOT NULL,
                winner_user_id INTEGER NOT NULL,
                tickets INTEGER NOT NULL,
                created_at TEXT NOT NULL
            )
        """)


def is_admin(user_id: int) -> bool:
    return user_id == ADMIN_ID


def get_user(user_id):
    with db() as con:
        return con.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()


def total_approved(user_id):
    with db() as con:
        row = con.execute(
            "SELECT COALESCE(SUM(packs),0) AS n FROM sales WHERE user_id=? AND status='approved'",
            (user_id,)
        ).fetchone()
        return int(row["n"])


def ticket_counts(user_id):
    total = total_approved(user_id)
    return {threshold: total // threshold for threshold in PRIZES}


def main_menu(admin=False):
    rows = [
        [KeyboardButton("📦 Sotuv kiritish"), KeyboardButton("📊 Mening natijam")],
        [KeyboardButton("🎁 Sovrinlar"), KeyboardButton("ℹ️ Yordam")],
    ]
    if admin:
        rows.append([KeyboardButton("🛠 Admin panel")])
    return ReplyKeyboardMarkup(rows, resize_keyboard=True)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    existing = get_user(user.id)
    if existing:
        await update.message.reply_text(
            f"Assalomu alaykum, {existing['full_name']}!\n"
            "Osteowell savdo botiga xush kelibsiz.",
            reply_markup=main_menu(is_admin(user.id))
        )
        return ConversationHandler.END
    await update.message.reply_text(
        "Osteowell savdo botiga xush kelibsiz!\n\n"
        "Ro‘yxatdan o‘tish uchun ism-familiyangizni yozing:"
    )
    return ASK_NAME


async def ask_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = update.message.text.strip()
    if len(name) < 3:
        await update.message.reply_text("Iltimos, ism-familiyangizni to‘liq kiriting.")
        return ASK_NAME
    context.user_data["full_name"] = name
    button = KeyboardButton("📱 Telefon raqamni yuborish", request_contact=True)
    await update.message.reply_text(
        "Telefon raqamingizni tugma orqali yuboring:",
        reply_markup=ReplyKeyboardMarkup([[button]], resize_keyboard=True, one_time_keyboard=True)
    )
    return ASK_PHONE


async def ask_phone(update: Update, context: ContextTypes.DEFAULT_TYPE):
    contact = update.message.contact
    if not contact or contact.user_id != update.effective_user.id:
        await update.message.reply_text("Iltimos, o‘zingizning telefon raqamingizni tugma orqali yuboring.")
        return ASK_PHONE
    with db() as con:
        con.execute(
            "INSERT OR REPLACE INTO users(user_id,full_name,phone,joined_at) VALUES(?,?,?,?)",
            (update.effective_user.id, context.user_data["full_name"], contact.phone_number,
             datetime.now().isoformat(timespec="seconds"))
        )
    await update.message.reply_text(
        "Ro‘yxatdan o‘tish yakunlandi! Endi sotuvlaringizni kiritishingiz mumkin.",
        reply_markup=main_menu(is_admin(update.effective_user.id))
    )
    return ConversationHandler.END


async def sales_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not get_user(update.effective_user.id):
        await update.message.reply_text("Avval /start orqali ro‘yxatdan o‘ting.")
        return ConversationHandler.END
    await update.message.reply_text("Nechta pachka Osteowell sotdingiz? Faqat butun son kiriting:")
    return ASK_PACKS


async def sales_submit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    raw = update.message.text.strip()
    if not raw.isdigit() or int(raw) < 1 or int(raw) > 100000:
        await update.message.reply_text("1 dan 100000 gacha bo‘lgan butun son kiriting.")
        return ASK_PACKS
    packs = int(raw)
    uid = update.effective_user.id
    with db() as con:
        cur = con.execute(
            "INSERT INTO sales(user_id,packs,status,created_at) VALUES(?,?,?,?)",
            (uid, packs, "pending", datetime.now().isoformat(timespec="seconds"))
        )
        sale_id = cur.lastrowid
    user = get_user(uid)
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Tasdiqlash", callback_data=f"approve:{sale_id}"),
        InlineKeyboardButton("❌ Rad etish", callback_data=f"reject:{sale_id}")
    ]])
    try:
        await context.bot.send_message(
            ADMIN_ID,
            f"🆕 Yangi savdo so‘rovi\n\n"
            f"ID: {sale_id}\n"
            f"Sotuvchi: {user['full_name']}\n"
            f"Telefon: {user['phone']}\n"
            f"Telegram ID: {uid}\n"
            f"Miqdor: {packs} pachka",
            reply_markup=keyboard
        )
    except Exception:
        log.exception("Admin xabarini yuborib bo‘lmadi")
        await update.message.reply_text("So‘rov saqlandi, lekin adminga xabar yuborilmadi. Admin botni ochib /admin ni bosing.")
        return ConversationHandler.END
    await update.message.reply_text(
        f"✅ {packs} pachka bo‘yicha so‘rovingiz adminga yuborildi.\n"
        "Savdo admin tasdiqlagandan keyin hisobingizga qo‘shiladi.",
        reply_markup=main_menu(is_admin(uid))
    )
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Bekor qilindi.", reply_markup=main_menu(is_admin(update.effective_user.id)))
    return ConversationHandler.END


async def my_result(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not get_user(uid):
        await update.message.reply_text("Avval /start orqali ro‘yxatdan o‘ting.")
        return
    total = total_approved(uid)
    tickets = ticket_counts(uid)
    lines = [f"📊 Tasdiqlangan jami savdongiz: {total} pachka", "", "🎟 Qur’a imkoniyatlaringiz:"]
    for threshold, prize in PRIZES.items():
        lines.append(f"• {threshold} pachka — {prize}: {tickets[threshold]} ta imkoniyat")
    await update.message.reply_text("\n".join(lines), reply_markup=main_menu(is_admin(uid)))


async def prizes(update: Update, context: ContextTypes.DEFAULT_TYPE):
    lines = ["🎁 Osteowell sovrinli qur’a shartlari:", ""]
    for threshold, prize in PRIZES.items():
        lines.append(f"• {threshold} pachka: {prize}")
    lines += [
        "",
        "Har bir bosqichda har to‘liq belgilangan miqdor uchun bitta qur’a imkoniyati beriladi.",
        "Masalan, 60 pachka tasdiqlansa: 30 pachkalik qur’ada 2 ta imkoniyat bo‘ladi.",
        "Savdolar faqat admin tasdiqlagandan keyin hisoblanadi."
    ]
    await update.message.reply_text("\n".join(lines), reply_markup=main_menu(is_admin(update.effective_user.id)))


async def help_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📌 Botdan foydalanish:\n"
        "1. 📦 Sotuv kiritish tugmasini bosing.\n"
        "2. Sotilgan pachkalar sonini yozing.\n"
        "3. Admin tasdiqlashini kuting.\n"
        "4. 📊 Mening natijam orqali imkoniyatlaringizni ko‘ring.\n\n"
        "Savdo chekini yuborish talab qilinmaydi.",
        reply_markup=main_menu(is_admin(update.effective_user.id))
    )


async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("Bu bo‘lim faqat bosh admin uchun.")
        return
    with db() as con:
        pending = con.execute("SELECT COUNT(*) n FROM sales WHERE status='pending'").fetchone()["n"]
        users = con.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
        approved = con.execute("SELECT COALESCE(SUM(packs),0) n FROM sales WHERE status='approved'").fetchone()["n"]
    await update.message.reply_text(
        f"🛠 ADMIN PANEL\n\n"
        f"👥 Ro‘yxatdan o‘tgan sotuvchilar: {users}\n"
        f"⏳ Tasdiq kutayotgan so‘rovlar: {pending}\n"
        f"📦 Tasdiqlangan jami savdo: {approved} pachka\n\n"
        f"Buyruqlar:\n"
        f"/pending — kutilayotgan savdolar\n"
        f"/report — sotuvchilar hisoboti\n"
        f"/draw30, /draw50, /draw100, /draw200, /draw300, /draw500 — qur’a"
    )


async def pending_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    with db() as con:
        rows = con.execute("""
            SELECT s.id,s.user_id,s.packs,s.created_at,u.full_name,u.phone
            FROM sales s JOIN users u ON u.user_id=s.user_id
            WHERE s.status='pending' ORDER BY s.id
        """).fetchall()
    if not rows:
        await update.message.reply_text("Tasdiqlash kutilayotgan savdolar yo‘q.")
        return
    for r in rows[:50]:
        kb = InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Tasdiqlash", callback_data=f"approve:{r['id']}"),
            InlineKeyboardButton("❌ Rad etish", callback_data=f"reject:{r['id']}")
        ]])
        await update.message.reply_text(
            f"ID: {r['id']}\nSotuvchi: {r['full_name']}\nTelefon: {r['phone']}\n"
            f"Telegram ID: {r['user_id']}\nMiqdor: {r['packs']} pachka",
            reply_markup=kb
        )


async def review_sale(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not is_admin(query.from_user.id):
        await query.edit_message_text("Bu amal faqat bosh admin uchun.")
        return
    action, sale_id_raw = query.data.split(":")
    sale_id = int(sale_id_raw)
    status = "approved" if action == "approve" else "rejected"
    with db() as con:
        row = con.execute("SELECT * FROM sales WHERE id=?", (sale_id,)).fetchone()
        if not row or row["status"] != "pending":
            await query.edit_message_text("Bu so‘rov avval ko‘rib chiqilgan yoki topilmadi.")
            return
        con.execute(
            "UPDATE sales SET status=?,reviewed_at=?,reviewed_by=? WHERE id=?",
            (status, datetime.now().isoformat(timespec="seconds"), ADMIN_ID, sale_id)
        )
    user = get_user(row["user_id"])
    if status == "approved":
        total = total_approved(row["user_id"])
        await query.edit_message_text(
            f"✅ {sale_id}-so‘rov tasdiqlandi: {row['packs']} pachka.\n"
            f"Sotuvchining tasdiqlangan jami savdosi: {total} pachka."
        )
        try:
            await context.bot.send_message(
                row["user_id"],
                f"🎉 Savdoingiz tasdiqlandi!\n"
                f"Qo‘shilgan miqdor: {row['packs']} pachka.\n"
                f"Jami tasdiqlangan savdo: {total} pachka."
            )
        except Exception:
            pass
    else:
        await query.edit_message_text(f"❌ {sale_id}-so‘rov rad etildi.")
        try:
            await context.bot.send_message(
                row["user_id"],
                f"❌ {row['packs']} pachka bo‘yicha savdo so‘rovingiz admin tomonidan rad etildi."
            )
        except Exception:
            pass


async def report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    with db() as con:
        rows = con.execute("""
            SELECT u.user_id,u.full_name,u.phone,
                   COALESCE(SUM(CASE WHEN s.status='approved' THEN s.packs ELSE 0 END),0) total
            FROM users u LEFT JOIN sales s ON s.user_id=u.user_id
            GROUP BY u.user_id ORDER BY total DESC, u.full_name
        """).fetchall()
    if not rows:
        await update.message.reply_text("Hozircha sotuvchilar ro‘yxati bo‘sh.")
        return
    lines = ["📊 SOTUVCHILAR HISOBOTI", ""]
    for i, r in enumerate(rows, 1):
        lines.append(f"{i}. {r['full_name']} | {r['phone']} | {r['total']} pachka")
    # Telegram xabar uzunligi chegarasini hisobga olish
    msg = ""
    for line in lines:
        if len(msg) + len(line) + 1 > 3800:
            await update.message.reply_text(msg)
            msg = ""
        msg += line + "\n"
    if msg:
        await update.message.reply_text(msg)


async def draw(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    threshold = int(context.args[0]) if context.args else 0
    if threshold not in PRIZES:
        await update.message.reply_text("Foydalanish: /draw30, /draw50, /draw100, /draw200, /draw300 yoki /draw500")
        return
    # Har bir sotuvchiga floor(tasdiqlangan jami / chegara) ta chipta.
    with db() as con:
        users = con.execute("""
            SELECT u.user_id,u.full_name,
                   COALESCE(SUM(CASE WHEN s.status='approved' THEN s.packs ELSE 0 END),0) total
            FROM users u LEFT JOIN sales s ON s.user_id=u.user_id
            GROUP BY u.user_id
        """).fetchall()
    entrants = []
    for u in users:
        tickets = int(u["total"]) // threshold
        if tickets:
            entrants.extend([(u["user_id"], u["full_name"])] * tickets)
    if not entrants:
        await update.message.reply_text(f"{threshold} pachka bosqichi uchun hozircha ishtirokchi yo‘q.")
        return
    winner_id, winner_name = random.choice(entrants)
    winner_total = total_approved(winner_id)
    winner_tickets = winner_total // threshold
    with db() as con:
        con.execute(
            "INSERT INTO draws(threshold,prize,winner_user_id,tickets,created_at) VALUES(?,?,?,?,?)",
            (threshold, PRIZES[threshold], winner_id, winner_tickets,
             datetime.now().isoformat(timespec="seconds"))
        )
    await update.message.reply_text(
        f"🎉 QUR’A NATIJASI\n\n"
        f"🏆 Sovrin: {PRIZES[threshold]}\n"
        f"📦 Bosqich: {threshold} pachka\n"
        f"🥇 G‘olib: {winner_name}\n"
        f"🎟 G‘olibning imkoniyatlari: {winner_tickets}\n"
        f"Jami tasdiqlangan savdosi: {winner_total} pachka"
    )
    try:
        await context.bot.send_message(
            winner_id,
            f"🎉 Tabriklaymiz! Siz Osteowell {threshold} pachka sovrini qur’asida g‘olib bo‘ldingiz!\n"
            f"🏆 Sovrin: {PRIZES[threshold]}\nAdmin siz bilan bog‘lanadi."
        )
    except Exception:
        pass


def draw_handler(threshold):
    async def handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
        context.args = [str(threshold)]
        await draw(update, context)
    return handler


def main():
    init_db()
    app = Application.builder().token(BOT_TOKEN).build()

    registration = ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={
            ASK_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, ask_name)],
            ASK_PHONE: [MessageHandler(filters.CONTACT, ask_phone)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        allow_reentry=True,
    )
    sales_conv = ConversationHandler(
        entry_points=[MessageHandler(filters.Regex(r"^📦 Sotuv kiritish$"), sales_start)],
        states={ASK_PACKS: [MessageHandler(filters.TEXT & ~filters.COMMAND, sales_submit)]},
        fallbacks=[CommandHandler("cancel", cancel)],
        allow_reentry=True,
    )

    app.add_handler(registration)
    app.add_handler(sales_conv)
    app.add_handler(CommandHandler("admin", admin_panel))
    app.add_handler(CommandHandler("pending", pending_list))
    app.add_handler(CommandHandler("report", report))
    app.add_handler(CallbackQueryHandler(review_sale, pattern=r"^(approve|reject):\d+$"))
    for threshold in PRIZES:
        app.add_handler(CommandHandler(f"draw{threshold}", draw_handler(threshold)))
    app.add_handler(MessageHandler(filters.Regex(r"^📊 Mening natijam$"), my_result))
    app.add_handler(MessageHandler(filters.Regex(r"^🎁 Sovrinlar$"), prizes))
    app.add_handler(MessageHandler(filters.Regex(r"^ℹ️ Yordam$"), help_text))
    app.add_handler(MessageHandler(filters.Regex(r"^🛠 Admin panel$"), admin_panel))
    app.add_handler(CommandHandler("cancel", cancel))

    log.info("Osteowell bot ishga tushmoqda...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
