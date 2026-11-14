"""
Telegram Bot - Stiker Tanggal Produksi & Cetak Otomatis
Bot untuk generate dan mencetak stiker tanggal produksi langsung ke printer (Default / EPSON L360).

Fitur:
- /start - Menampilkan pesan selamat datang, status printer & stage aktif
- /help - Menampilkan panduan lengkap
- /cetak <jumlah> [tanggal] - Cetak langsung ke printer (kertas F4)
- /unduh <jumlah> [tanggal] - Unduh file PDF stiker langsung di chat
- /info - Informasi status printer, stage & tanggal aktif
- /settanggal <DD-MM-YYYY> - Hardcode tanggal sementara untuk sesi testing/debugging
- /resettanggal - Mengembalikan tanggal ke otomatis / config default
- Cukup kirim angka (misal: 5) untuk cetak langsung ke printer!
"""

import os
import re
import logging
from datetime import datetime, timezone, timedelta
from telegram import Update, BotCommand
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

from pdf_generator import generate_pdf, format_date, resolve_dates, STICKERS_PER_PAGE
from config import get_config, parse_date_str
from printer_service import print_pdf_f4, get_default_printer_name, get_printer_diagnostics

# Ambil config aktif saat startup
CFG = get_config()

# Setup logging sesuai environment
log_level = logging.DEBUG if CFG.get("DEBUG") else logging.INFO
logging.basicConfig(
    format="%(asctime)s - [%(levelname)s] - %(name)s - %(message)s",
    level=log_level,
)
logger = logging.getLogger("StickerBot")

# Timezone offset mapping
TZ_OFFSETS = {
    "Asia/Jakarta": timedelta(hours=7),      # WIB
    "Asia/Makassar": timedelta(hours=8),      # WITA
    "Asia/Jayapura": timedelta(hours=9),      # WIT
}

# Runtime override tanggal (berguna untuk testing via bot tanpa ubah file)
RUNTIME_OVERRIDE_DATE = None


def get_current_time() -> datetime:
    """Dapatkan waktu sekarang sesuai timezone di config."""
    cfg = get_config()
    offset = TZ_OFFSETS.get(cfg.get("TIMEZONE", "Asia/Makassar"), timedelta(hours=8))
    tz = timezone(offset)
    return datetime.now(tz)


def get_effective_dates(custom_date=None):
    """
    Mengambil tanggal produksi dan expired yang efektif berlaku.
    Urutan prioritas:
    1. custom_date (dari argumen /cetak) -> expired otomatis +1 thn
    2. RUNTIME_OVERRIDE_DATE (dari /settanggal)
    3. MANUAL_PRODUCTION_DATE (jika IsDateOverride True)
    4. Real-time saat ini
    """
    target = custom_date or RUNTIME_OVERRIDE_DATE
    p_date, e_date, is_config_hardcoded = resolve_dates(target)
    
    is_override = (custom_date is not None) or (RUNTIME_OVERRIDE_DATE is not None) or is_config_hardcoded
    if custom_date is not None:
        source_desc = "Kustom Perintah"
    elif RUNTIME_OVERRIDE_DATE is not None:
        source_desc = "Session Override (/settanggal)"
    elif is_config_hardcoded:
        source_desc = "Manual di config.py (IsDateOverride=True)"
    else:
        source_desc = "Otomatis Real-time (IsDateOverride=False)"

    return p_date, e_date, is_override, source_desc


def load_authorized_users() -> set:
    """
    Membaca daftar user ID yang diizinkan dari:
    1. authorized_users.md (atau credentials/authorized_users.md)
    2. AUTHORIZED_USER_IDS di credentials/.env
    """
    users = set()
    cfg = get_config()

    # 1. Dari config / credentials/.env
    env_users = cfg.get("AUTHORIZED_USER_IDS", "")
    if env_users:
        for uid in str(env_users).split(","):
            uid = uid.strip()
            if uid.isdigit():
                users.add(int(uid))

    # 2. Dari file markdown
    md_paths = [
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "credentials", "authorized_users.md"),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "authorized_users.md"),
    ]

    for md_path in md_paths:
        if os.path.isfile(md_path):
            try:
                with open(md_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        match = re.match(r"^-\s+(\d+)", line)
                        if match:
                            users.add(int(match.group(1)))
            except Exception as e:
                logger.error(f"Gagal membaca {md_path}: {e}")

    return users


def is_authorized(user_id: int) -> bool:
    """Cek otorisasi user (bisa di-bypass jika BYPASS_AUTH aktif di testing)."""
    cfg = get_config()
    if cfg.get("BYPASS_AUTH", False):
        return True
    authorized = load_authorized_users()
    return user_id in authorized


def auth_check(func):
    """Decorator untuk mengecek otorisasi user."""
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        user_id = update.effective_user.id
        if not is_authorized(user_id):
            await update.message.reply_text(
                "⛔ *Akses Ditolak*\n\n"
                f"User ID Anda: `{user_id}`\n\n"
                "Silakan minta admin menambahkan User ID ini ke file `authorized_users.md`.",
                parse_mode="Markdown",
            )
            logger.warning(f"Unauthorized access attempt by user {user_id}")
            return
        return await func(update, context)
    return wrapper


def stage_badge() -> str:
    """Badge status stage (Testing vs Production)."""
    cfg = get_config()
    if cfg.get("ENV") == "testing":
        return "🧪 *[STAGE: TESTING / DEBUGGING]*\n"
    return "🚀 *[STAGE: PRODUCTION]*\n"


# =====================
# COMMAND HANDLERS
# =====================

@auth_check
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler untuk /start"""
    user = update.effective_user
    cfg = get_config()
    p_date, _, is_override, source_desc = get_effective_dates()
    target_printer = cfg.get("PRINTER_NAME") or get_default_printer_name()

    tag_hardcode = " 🔒 (Hardcoded)" if is_override else ""

    await update.message.reply_text(
        f"{stage_badge()}\n"
        f"👋 Halo, *{user.first_name}*!\n\n"
        f"Selamat datang di *Bot Cetak Stiker Tanggal Produksi* 🏷️\n\n"
        f"🖨️ *Printer*: `{target_printer}`\n"
        f"📄 *Kertas*: `F4 (Folio 21,59 × 33,02 cm)`\n"
        f"📅 *Tanggal aktif*: *{format_date(p_date)}*{tag_hardcode}\n"
        f"ℹ️ *Mode*: _{source_desc}_\n\n"
        f"📌 *Cara Cetak Cepat:*\n"
        f"• Cukup ketik angka (misal: `5`) untuk langsung cetak 5 lembar\n"
        f"• Perintah cetak: `/cetak 5`\n"
        f"• Cetak tanggal kustom: `/cetak 5 12-12-2012`\n\n"
        f"📋 *Menu Lainnya:*\n"
        f"/info - Status printer & stage\n"
        f"/unduh <jml> - Unduh file PDF (tanpa cetak)\n"
        f"/settanggal - Kunci tanggal sementara\n"
        f"/resettanggal - Kembali ke otomatis\n"
        f"/help - Panduan lengkap",
        parse_mode="Markdown",
    )


@auth_check
async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler untuk /help"""
    cfg = get_config()
    target_printer = cfg.get("PRINTER_NAME") or get_default_printer_name()
    await update.message.reply_text(
        f"{stage_badge()}\n"
        "📖 *PANDUAN PENGGUNAAN BOT*\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        "🖨️ *Perintah Cetak Langsung:*\n"
        "• `5` *(ketik angka)* → Langsung mencetak 5 lembar ke printer\n"
        "• `/cetak 3` → Mencetak 3 lembar\n"
        "• `/cetak 5 12-12-2012` → Cetak 5 lembar dengan tanggal produksi 12 DEC 2012 (Expired: 12 DEC 2013)\n\n"
        "📥 *Unduh File PDF (Opsional):*\n"
        "• `/unduh 1` → Kirim file PDF ke chat telegram (tidak dicetak ke mesin printer)\n\n"
        "⚙️ *Fitur Debugging & Konfigurasi:*\n"
        "• `/info` → Periksa koneksi printer, kertas habis/tinta, dan tanggal\n"
        "• `/settanggal 20-11-2026` → Kunci tanggal produksi sementara\n"
        "• `/resettanggal` → Lepas kunci tanggal\n\n"
        "📌 *Spesifikasi Mesin:*\n"
        f"• Printer Tujuan: `{target_printer}`\n"
        f"• Ukuran Kertas: F4 / Folio (3 kolom × 24 baris = {STICKERS_PER_PAGE} stiker/lbr)\n"
        f"• Font: Arial Bold 12pt (area maksimal)\n",
        parse_mode="Markdown",
    )


@auth_check
async def info_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler untuk /info"""
    cfg = get_config()
    p_date, e_date, is_override, source_desc = get_effective_dates()
    now = get_current_time()

    target_printer = cfg.get("PRINTER_NAME") or get_default_printer_name()
    diag = get_printer_diagnostics(target_printer)
    
    if diag["is_ready"]:
        printer_status_str = "🟢 *ONLINE & SIAP MENCETAK*"
    else:
        printer_status_str = f"🔴 *PERINGATAN:* {'; '.join(diag['issues'])}"

    status_date = "🔒 *HARDCODED (MANUAL)*" if is_override else "🟢 *REAL-TIME (OTOMATIS)*"

    msg = (
        f"{stage_badge()}\n"
        "📊 *INFORMASI SISTEM, PRINTER & TANGGAL*\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"🖨️ *Printer*: `{target_printer}`\n"
        f"⚡ *Status Printer*: {printer_status_str}\n"
        f"📄 *Ukuran Kertas*: `F4 (Folio 21,59 × 33,02 cm)`\n"
        f"🏢 *Environment*: `{cfg.get('ENV').upper()}`\n\n"
        f"📌 *Status Penanggalan*: {status_date}\n"
        f"📅 *TGL PRODUKSI*: `{format_date(p_date)}`\n"
        f"📅 *EXPIRED DATE  *: `{format_date(e_date)}`\n"
        f"ℹ️ *Sumber*: {source_desc}\n\n"
        f"🕐 *Jam Server*: {now.strftime('%d-%m-%Y %H:%M:%S')} ({cfg.get('TIMEZONE')})\n"
        f"🏷️ *Kapasitas*: {STICKERS_PER_PAGE} stiker / lembar F4\n"
    )

    if diag.get("solutions"):
        msg += "\n💡 *Solusi Printer Terdeteksi:*\n"
        for sol in diag["solutions"]:
            msg += f"• {sol}\n"

    await update.message.reply_text(msg, parse_mode="Markdown")


@auth_check
async def set_tanggal_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler /settanggal <DD-MM-YYYY> untuk hardcode tanggal sementara saat debugging."""
    global RUNTIME_OVERRIDE_DATE

    if not context.args:
        await update.message.reply_text(
            "❓ Masukkan tanggal yang ingin di-hardcode.\n\n"
            "Format: `DD-MM-YYYY` atau `YYYY-MM-DD`\n"
            "Contoh: `/settanggal 12-12-2012`",
            parse_mode="Markdown",
        )
        return

    date_str = context.args[0]
    try:
        parsed = parse_date_str(date_str)
        RUNTIME_OVERRIDE_DATE = parsed
        p_date, e_date, _, _ = get_effective_dates()

        await update.message.reply_text(
            "🔒 *Tanggal Produksi Berhasil Dikunci!*\n"
            "━━━━━━━━━━━━━━━━━━━━━\n"
            f"📅 TGL PRODUKSI: *{format_date(p_date)}*\n"
            f"📅 EXPIRED DATE  : *{format_date(e_date)}*\n\n"
            "Semua cetakan berikutnya akan menggunakan tanggal ini.\n"
            "Gunakan `/resettanggal` untuk kembali ke tanggal otomatis.",
            parse_mode="Markdown",
        )
        logger.info(f"User {update.effective_user.id} set hardcoded date to {format_date(p_date)}")
    except ValueError as e:
        await update.message.reply_text(f"⚠️ {str(e)}")


@auth_check
async def reset_tanggal_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler /resettanggal untuk menghapus override sesi."""
    global RUNTIME_OVERRIDE_DATE
    RUNTIME_OVERRIDE_DATE = None
    p_date, e_date, is_override, source_desc = get_effective_dates()

    await update.message.reply_text(
        "🔄 *Tanggal Berhasil Direset!*\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"📅 TGL PRODUKSI: *{format_date(p_date)}*\n"
        f"📅 EXPIRED DATE  : *{format_date(e_date)}*\n"
        f"ℹ️ Sumber: _{source_desc}_",
        parse_mode="Markdown",
    )
    logger.info(f"User {update.effective_user.id} reset runtime date override")


@auth_check
async def cetak_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler untuk /cetak <jumlah> [tanggal_opsional] (Cetak langsung ke printer)."""
    if not context.args:
        await update.message.reply_text(
            "❓ Berapa lembar yang ingin dicetak?\n\n"
            "Contoh: `/cetak 5`\n"
            "Atau dengan tanggal tertentu: `/cetak 5 12-12-2012`",
            parse_mode="Markdown",
        )
        return

    try:
        num_sheets = int(context.args[0])
    except (ValueError, IndexError):
        await update.message.reply_text("⚠️ Jumlah lembar harus berupa angka. Contoh: `/cetak 5`", parse_mode="Markdown")
        return

    custom_date = None
    if len(context.args) >= 2:
        try:
            custom_date = parse_date_str(context.args[1])
        except ValueError as e:
            await update.message.reply_text(f"⚠️ {str(e)}")
            return

    await _process_print_to_printer(update, num_sheets, custom_date)


@auth_check
async def unduh_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler untuk /unduh <jumlah> [tanggal_opsional] (Kirim PDF ke chat tanpa mencetak)."""
    if not context.args:
        await update.message.reply_text(
            "❓ Berapa lembar yang ingin diunduh filenya?\n\n"
            "Contoh: `/unduh 1`",
            parse_mode="Markdown",
        )
        return

    try:
        num_sheets = int(context.args[0])
    except (ValueError, IndexError):
        await update.message.reply_text("⚠️ Jumlah lembar harus berupa angka. Contoh: `/unduh 1`", parse_mode="Markdown")
        return

    custom_date = None
    if len(context.args) >= 2:
        try:
            custom_date = parse_date_str(context.args[1])
        except ValueError as e:
            await update.message.reply_text(f"⚠️ {str(e)}")
            return

    await _process_send_pdf(update, num_sheets, custom_date)


@auth_check
async def handle_number(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler shortcut: jika user hanya mengirimkan angka (misal: 5) -> langsung cetak ke printer."""
    text = update.message.text.strip()
    if re.match(r"^\d+$", text):
        num_sheets = int(text)
        await _process_print_to_printer(update, num_sheets)


async def _process_print_to_printer(update: Update, num_sheets: int, custom_date=None):
    """Proses pembuatan PDF dan langsung mengirimkan perintah cetak ke mesin printer."""
    cfg = get_config()

    if num_sheets <= 0:
        await update.message.reply_text("⚠️ Jumlah lembar harus lebih dari 0.")
        return

    if num_sheets > 50:
        await update.message.reply_text("⚠️ Maksimal 50 lembar per cetak. Silakan bagi ke dalam beberapa batch.")
        return

    p_date, e_date, is_override, _ = get_effective_dates(custom_date)
    total_stickers = num_sheets * STICKERS_PER_PAGE

    target_printer = cfg.get("PRINTER_NAME") or get_default_printer_name()
    stage_note = f" [{cfg['ENV'].upper()}]" if cfg["ENV"] == "testing" else ""

    status_msg = await update.message.reply_text(
        f"⏳ Sedang memproses dan mengirim ke printer{stage_note}...\n"
        f"🖨️ Printer: *{target_printer}*\n"
        f"📋 {num_sheets} lembar ({total_stickers} stiker)\n"
        f"📅 TGL PRODUKSI: *{format_date(p_date)}*\n"
        f"📅 EXPIRED DATE  : *{format_date(e_date)}*",
        parse_mode="Markdown",
    )

    try:
        # 1. Buat PDF (kertas F4)
        timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"stiker_{cfg['ENV']}_{timestamp_str}_{num_sheets}lembar.pdf"
        output_path = os.path.join(cfg["OUTPUT_DIR"], filename)

        generate_pdf(
            num_sheets=num_sheets,
            output_path=output_path,
            production_date=p_date,
            expired_date=e_date,
        )

        # 2. Kirim langsung ke Printer via printer_service (win32print)
        print_res = print_pdf_f4(output_path, printer_name=target_printer)

        await status_msg.delete()

        # 3. Laporkan hasil cetak
        if print_res["success"]:
            badge = "🔒 (Manual)" if is_override else "🟢 (Otomatis)"
            msg = (
                f"🖨️ *Stiker Berhasil Dikirim ke Printer!*{stage_note}\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"🖨️ Printer: *{print_res['printer_name']}*\n"
                f"📄 Ukuran Kertas: *{print_res['paper_size']}*\n"
                f"📋 Jumlah: *{num_sheets} lembar* ({total_stickers} stiker)\n"
                f"📅 TGL PRODUKSI: *{format_date(p_date)}* {badge}\n"
                f"📅 EXPIRED DATE  : *{format_date(e_date)}*\n"
            )
            if cfg["ENV"] == "testing" and not cfg["AUTO_DELETE_PDF"]:
                msg += f"\n💾 _File PDF tersimpan di: {output_path}_"

            await update.message.reply_text(msg, parse_mode="Markdown")
            logger.info(f"User {update.effective_user.id} mencetak {num_sheets} lembar ke {target_printer}")

        else:
            # Gagal mencetak - laporkan detail kegagalan secara transparan
            err_msg = (
                f"❌ *GAGAL MENCETAK KE PRINTER!*{stage_note}\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"🖨️ Printer: *{print_res['printer_name'] or target_printer}*\n"
                f"⚠️ *Penyebab*: {print_res['error_detail'] or print_res['message']}\n"
            )
            if print_res.get("solutions"):
                err_msg += "\n💡 *Langkah Perbaikan:*\n"
                for sol in print_res["solutions"]:
                    err_msg += f"• {sol}\n"

            await update.message.reply_text(err_msg, parse_mode="Markdown")
            logger.error(f"Gagal print: {print_res['error_detail']}")

        # 4. Hapus file PDF jika konfigurasi auto-delete aktif
        if cfg.get("AUTO_DELETE_PDF", False) and print_res["success"]:
            try:
                os.remove(output_path)
            except OSError:
                pass

    except Exception as e:
        logger.error(f"Error proses print: {e}", exc_info=True)
        await status_msg.edit_text(
            f"❌ Terjadi kesalahan saat memproses cetakan.\nError: `{str(e)}`",
            parse_mode="Markdown",
        )


async def _process_send_pdf(update: Update, num_sheets: int, custom_date=None):
    """Proses pembuatan PDF dan mengirimkan dokumen ke chat Telegram (hanya jika diminta lewat /unduh)."""
    cfg = get_config()
    p_date, e_date, is_override, _ = get_effective_dates(custom_date)
    total_stickers = num_sheets * STICKERS_PER_PAGE

    status_msg = await update.message.reply_text("⏳ Sedang menyiapkan file PDF...")

    try:
        timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"stiker_{cfg['ENV']}_{timestamp_str}_{num_sheets}lembar.pdf"
        output_path = os.path.join(cfg["OUTPUT_DIR"], filename)

        generate_pdf(
            num_sheets=num_sheets,
            output_path=output_path,
            production_date=p_date,
            expired_date=e_date,
        )

        badge = "🔒 (Manual)" if is_override else "🟢 (Otomatis)"
        caption = (
            f"📄 *File PDF Stiker Tanggal Produksi*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📅 TGL PRODUKSI: *{format_date(p_date)}* {badge}\n"
            f"📅 EXPIRED DATE  : *{format_date(e_date)}*\n"
            f"📋 Jumlah: *{num_sheets} lembar* ({total_stickers} stiker)\n"
            f"📄 Format Kertas: *F4 (21,59 × 33,02 cm)*"
        )

        with open(output_path, "rb") as pdf_file:
            await update.message.reply_document(
                document=pdf_file,
                filename=filename,
                caption=caption,
                parse_mode="Markdown",
            )

        await status_msg.delete()

    except Exception as e:
        logger.error(f"Error send pdf: {e}", exc_info=True)
        await status_msg.edit_text(f"❌ Gagal membuat PDF: `{str(e)}`")


async def post_init(application: Application):
    """Mendaftarkan menu bantuan command di antarmuka Telegram."""
    commands = [
        BotCommand("start", "Menu utama & status"),
        BotCommand("help", "Panduan lengkap"),
        BotCommand("cetak", "Cetak langsung ke printer (contoh: /cetak 5)"),
        BotCommand("unduh", "Unduh file PDF stiker (contoh: /unduh 1)"),
        BotCommand("info", "Info status printer & tanggal"),
        BotCommand("settanggal", "Kunci tanggal produksi sementara"),
        BotCommand("resettanggal", "Reset ke tanggal otomatis"),
    ]
    await application.bot.set_my_commands(commands)


def main():
    """Menjalankan Telegram Bot."""
    cfg = get_config()
    token = cfg.get("TELEGRAM_BOT_TOKEN")
    target_printer = cfg.get("PRINTER_NAME") or get_default_printer_name()
    diag = get_printer_diagnostics(target_printer)

    print("=" * 65)
    print("🤖 Bot Stiker Tanggal Produksi (Direct Printer Integration)")
    print(f"🏢 STAGE AKTIF: {cfg['ENV'].upper()}")
    print(f"🖨️  PRINTER DEFAULT: {target_printer}")
    if diag["is_ready"]:
        print(f"⚡ STATUS PRINTER: 🟢 Siap Mencetak (Online)")
    else:
        print(f"⚡ STATUS PRINTER: 🔴 PERINGATAN ({'; '.join(diag['issues'])})")
    print(f"📄 UKURAN KERTAS: F4 (Folio 21.59 x 33.02 cm)")
    print(f"📁 Output Folder: {cfg['OUTPUT_DIR']}")
    print(f"🗑️  Auto Delete: {cfg['AUTO_DELETE_PDF']}")
    print(f"🕐 Timezone: {cfg['TIMEZONE']}")
    
    p_date, e_date, is_override, desc = get_effective_dates()
    if is_override:
        print(f"🔒 TANGGAL PRODUKSI: {format_date(p_date)} ({desc})")
    else:
        print(f"📅 TANGGAL PRODUKSI: {format_date(p_date)} (Otomatis)")
    print(f"📅 TANGGAL EXPIRED : {format_date(e_date)}")
    print("=" * 65)

    if token in ("YOUR_BOT_TOKEN_HERE", "YOUR_TEST_BOT_TOKEN_HERE", "YOUR_PROD_BOT_TOKEN_HERE", ""):
        token_var = "PROD_BOT_TOKEN" if cfg["IS_PRODUCTION"] else "TEST_BOT_TOKEN"
        print(f"\n❌ PERHATIAN: Token bot belum disetel untuk stage '{cfg['ENV']}'!")
        print(f"📝 Buka file 'credentials/.env' dan masukkan token Telegram Anda:")
        print(f"   {token_var}=1234567890:ABCdefGhIJKlmNoPQRstuVWxYZ\n")
        return

    # Info user
    if cfg.get("BYPASS_AUTH"):
        print("⚠️  BYPASS AUTH: AKTIF (Semua user telegram dapat mengakses bot)")
    else:
        auth_users = load_authorized_users()
        print(f"👥 User Terdaftar: {len(auth_users)} akun")

    print("\n✅ Bot siap melayani request! Tekan Ctrl+C untuk berhenti.\n")

    app = Application.builder().token(token).post_init(post_init).build()

    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("info", info_command))
    app.add_handler(CommandHandler("cetak", cetak_command))
    app.add_handler(CommandHandler("unduh", unduh_command))
    app.add_handler(CommandHandler("settanggal", set_tanggal_command))
    app.add_handler(CommandHandler("resettanggal", reset_tanggal_command))

    # Handler angka langsung
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_number))

    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
