"""
Telegram Bot - Stiker Tanggal Produksi, Cetak Dokumen & Otomasi Printer
Mendukung:
1. Cetak otomatis stiker tanggal produksi langsung ke printer (Default / EPSON L360) pada kertas F4.
2. Cetak file dokumen (PDF, Gambar JPG/PNG, MS Word/Excel/PowerPoint) dengan ukuran kertas dinamis.
3. Dukungan media group: file yang dikirim bersamaan akan diproses satu per satu.
4. Konversi file ke PDF via /unduh (semua format yang didukung).
5. File preview untuk file Excel & PowerPoint: bot menampilkan preview sebelum cetak, menunggu persetujuan user.
6. Logging komprehensif: history input Telegram, history file yang diprint, dan history error aplikasi.
7. Perintah monitoring & diagnostik: /riwayat, /logerror, /exportlogs, /info, /settanggal, /resettanggal.
"""

import os
import re
import time
import asyncio
import logging
from datetime import datetime, timezone, timedelta
from telegram import (
    Update,
    BotCommand,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaDocument,
)
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

from pdf_generator import generate_pdf, format_date, resolve_dates, STICKERS_PER_PAGE
from config import get_config, parse_date_str
from printer_service import (
    print_document,
    print_pdf_f4,
    get_default_printer_name,
    get_printer_diagnostics,
)
from document_service import (
    prepare_document_for_print,
    convert_to_pdf_only,
    merge_multiple_files_to_pdf,
    generate_preview_image,
    get_paper_spec,
    normalize_paper_choice,
    is_supported_file,
    is_office_file,
    needs_preview,
    get_file_type,
    get_file_type_description,
    PAPER_SIZES,
    SUPPORTED_EXTENSIONS,
)
from logger_service import (
    log_telegram_input,
    log_print_job,
    log_app_error,
    get_recent_logs,
    get_all_log_paths,
)
import history_service

# Ambil config aktif saat startup
CFG = get_config()

# Setup console logging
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

# Media group captions buffer {media_group_id: caption}
MEDIA_GROUP_CAPTIONS = {}

# Media group items buffer {media_group_id: {"files": [...], "task": asyncio.Task, "update": Update, "caption": str}}
MEDIA_GROUP_BUFFERS = {}

# Sesi persetujuan preview {approval_id: data}
PENDING_APPROVALS = {}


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
    """Decorator untuk mengecek otorisasi user sekaligus mencatat history input."""
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        user_id = user.id if user else 0
        username = user.username or "" if user else ""
        full_name = user.full_name if user else ""

        # Identifikasi isi konten input
        content = ""
        input_type = "UNKNOWN"
        if update.message:
            if update.message.text:
                content = update.message.text
                input_type = "COMMAND" if content.startswith("/") else "TEXT"
            elif update.message.document:
                content = f"[Document: {update.message.document.file_name}] Caption: {update.message.caption or ''}"
                input_type = "DOCUMENT"
            elif update.message.photo:
                content = f"[Photo] Caption: {update.message.caption or ''}"
                input_type = "PHOTO"
        elif update.callback_query:
            content = f"[Callback: {update.callback_query.data}]"
            input_type = "CALLBACK"

        if not is_authorized(user_id):
            log_telegram_input(
                user_id=user_id,
                username=username,
                full_name=full_name,
                input_type=input_type,
                content=content,
                status="UNAUTHORIZED",
                extra="Akses ditolak (User ID belum terdaftar)",
            )
            log_app_error("AUTH", f"Percobaan akses tanpa izin oleh User ID: {user_id} (@{username})", user_id=user_id)

            if update.message:
                await update.message.reply_text(
                    "⛔ *Akses Ditolak*\n\n"
                    f"User ID Anda: `{user_id}`\n\n"
                    "Silakan minta admin menambahkan User ID ini ke file `authorized_users.md`.",
                    parse_mode="Markdown",
                )
            elif update.callback_query:
                await update.callback_query.answer("Akses Ditolak! Hubungi Admin.", show_alert=True)
            return

        # Catat input yang berhasil masuk otorisasi
        log_telegram_input(
            user_id=user_id,
            username=username,
            full_name=full_name,
            input_type=input_type,
            content=content,
            status="SUCCESS",
        )

        return await func(update, context)
    return wrapper


def stage_badge() -> str:
    """Badge status stage (Testing vs Production)."""
    cfg = get_config()
    if cfg.get("ENV") == "testing":
        return "🧪 *[STAGE: TESTING / DEBUGGING]*\n"
    return "🚀 *[STAGE: PRODUCTION]*\n"


# ==============================================================
# KEYBOARD BUILDER UNTUK PENGATURAN UKURAN DOKUMEN
# ==============================================================
def build_paper_selection_keyboard(selected_paper: str = "A4", copies: int = 1) -> InlineKeyboardMarkup:
    """Membuat inline keyboard dinamis untuk memilih ukuran dokumen dan jumlah copy."""
    paper_rows = [
        [("F4 (Folio)", "F4"), ("A4 (Standar)", "A4")],
        [("Letter", "LETTER"), ("Legal", "LEGAL")],
        [("A5", "A5"), ("A3", "A3")],
    ]
    keyboard = []
    for row in paper_rows:
        btn_row = []
        for label, code in row:
            prefix = "🔘 " if code == selected_paper else "⚪ "
            btn_row.append(InlineKeyboardButton(f"{prefix}{label}", callback_data=f"paper:{code}"))
        keyboard.append(btn_row)

    # Baris pengaturan jumlah copy
    keyboard.append([
        InlineKeyboardButton("➖", callback_data="copy:dec"),
        InlineKeyboardButton(f"📄 {copies} Copy", callback_data="copy:info"),
        InlineKeyboardButton("➕", callback_data="copy:inc"),
    ])

    # Baris fitur tambahan: Convert PDF & Preview
    keyboard.append([
        InlineKeyboardButton("📄 Convert ke PDF", callback_data="action:convert_pdf"),
        InlineKeyboardButton("👁️ Preview", callback_data="action:preview"),
    ])

    # Baris tombol aksi
    keyboard.append([
        InlineKeyboardButton("🖨️ Cetak Sekarang", callback_data="action:print"),
        InlineKeyboardButton("❌ Batalkan", callback_data="action:cancel"),
    ])

    return InlineKeyboardMarkup(keyboard)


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
        f"Selamat datang di *Bot Otomasi Cetak & Stiker Produksi* 🏷️🖨️\n\n"
        f"🖨️ *Printer Default*: `{target_printer}`\n"
        f"📅 *Tanggal Aktif*: *{format_date(p_date)}*{tag_hardcode}\n"
        f"ℹ️ *Mode*: _{source_desc}_\n\n"
        f"📌 *1. Cetak Cepat Stiker Produksi:*\n"
        f"• Ketik angka (misal `5`) untuk langsung cetak 5 lembar F4\n"
        f"• Perintah cetak: `/cetak 5` atau `/cetak 5 12-12-2012`\n\n"
        f"📄 *2. Cetak Dokumen, Konversi & Riwayat:*\n"
        f"• *Kirim file*: PDF, Gambar, Word (.docx), Excel (.xlsx), atau PowerPoint (.pptx).\n"
        f"• *Preview Otomatis*: File Excel & PowerPoint menampilkan preview sebelum disetujui cetak.\n"
        f"• `/convert` atau `/unduh`: Konversi dokumen/gambar ke file PDF.\n"
        f"• `/printlatest`: Cetak ulang file terakhir tanpa upload ulang.\n"
        f"• `/filehistory`: Lihat daftar riwayat file & cetak dari history.\n"
        f"• `/clearhistory`: Hapus riwayat (otomatis > 7 hari / input 1-10).\n\n"
        f"📊 *3. Fitur Logging & Status:*\n"
        f"• `/riwayat` - Cek riwayat log teknis printer\n"
        f"• `/logerror` - Cek riwayat error aplikasi\n"
        f"• `/exportlogs` - Unduh file log aplikasi\n"
        f"• `/info` - Status koneksi & sensor printer\n"
        f"• `/help` - Panduan lengkap fitur",
        parse_mode="Markdown",
    )


@auth_check
async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler untuk /help"""
    cfg = get_config()
    target_printer = cfg.get("PRINTER_NAME") or get_default_printer_name()
    await update.message.reply_text(
        f"{stage_badge()}\n"
        "📖 *PANDUAN LENGKAP PENGGUNAAN BOT*\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        "🏷️ *A. Cetak Stiker Tanggal Produksi:*\n"
        "• `5` *(ketik angka)* → Langsung mencetak 5 lembar stiker ke printer\n"
        "• `/cetak 3` → Cetak 3 lembar stiker\n"
        "• `/cetak 5 12-12-2012` → Cetak dengan tanggal produksi kustom (Expired otomatis +1 thn)\n"
        "• `/unduh 1` → Unduh PDF stiker ke Telegram tanpa mencetak\n\n"
        "📄 *B. Cetak File Dokumen & Konversi:*\n"
        "• *Format Didukung*: PDF, Gambar (JPG, PNG, WEBP), Word (.docx, .doc), Excel (.xlsx, .xls), PowerPoint (.pptx, .ppt).\n"
        "• *Pengaturan Ukuran Kertas*: F4 (Folio), A4, Letter, Legal, A5, A3.\n"
        "• *Fitur File Preview*: File Excel & PowerPoint otomatis menampilkan preview gambar sebelum dicetak dan meminta persetujuan.\n"
        "• *Konversi ke PDF*: Balas pesan file dengan `/convert` atau `/unduh`, kirim dengan caption `/convert`, atau klik tombol *Convert ke PDF*.\n"
        "• *Pengiriman Grup*: Jika mengirim file secara bersamaan (album/grup), caption seperti `/unduh`, `/convert`, atau `A4` berlaku untuk semua file dalam grup.\n"
        "• *Tips Cepat*: Kirim file dengan caption `A4` atau `F4 2` (langsung cetak 2 lembar F4).\n\n"
        "📁 *C. Riwayat File & Cetak Ulang (History):*\n"
        "• `/printlatest` → Cetak ulang dokumen terakhir tanpa upload ulang (berguna jika cetak gagal)\n"
        "• `/filehistory` → Tampilkan daftar file dokumen & waktu cetak\n"
        "• `/printfile 1` → Cetak file dokumen nomor urut 1 dari history\n"
        "• `/clearhistory 1-10` → Hapus riwayat file urutan 1 sampai 10 dan filenya\n"
        "• `/clearhistory all` → Hapus semua riwayat file\n"
        "  _(File riwayat juga otomatis dihapus berurutan setelah 7 hari)_\n\n"
        "📊 *D. Monitoring & Riwayat Log Teknis:*\n"
        "• `/riwayat` → Menampilkan riwayat log pencetakan teknis\n"
        "• `/logerror` → Menampilkan riwayat error aplikasi\n"
        "• `/exportlogs` → Ekspor dan unduh semua file log (.log)\n\n"
        "⚙️ *E. Debugging Tanggal:*\n"
        "• `/settanggal 20-11-2026` → Kunci tanggal sementara\n"
        "• `/resettanggal` → Kembalikan ke otomatis\n"
        "• `/info` → Cek status printer fisik dan tanggal\n\n"
        f"🖨️ *Target Printer*: `{target_printer}`",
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
        f"🏢 *Environment*: `{cfg.get('ENV').upper()}`\n\n"
        f"📌 *Status Penanggalan*: {status_date}\n"
        f"📅 *TGL PRODUKSI*: `{format_date(p_date)}`\n"
        f"📅 *EXPIRED DATE  *: `{format_date(e_date)}`\n"
        f"ℹ️ *Sumber*: {source_desc}\n\n"
        f"🕐 *Jam Server*: {now.strftime('%d-%m-%Y %H:%M:%S')} ({cfg.get('TIMEZONE')})\n"
        f"🏷️ *Kapasitas Stiker*: {STICKERS_PER_PAGE} label / lembar F4\n"
        f"📄 *Format Dokumen Lain*: Mendukung F4, A4, Letter, Legal, A3, A5\n"
        f"📝 *Logging System*: Aktif (`logs/`)\n"
    )

    if diag.get("solutions"):
        msg += "\n💡 *Solusi Printer Terdeteksi:*\n"
        for sol in diag["solutions"]:
            msg += f"• {sol}\n"

    await update.message.reply_text(msg, parse_mode="Markdown")


@auth_check
async def set_tanggal_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler /settanggal <DD-MM-YYYY>"""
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
            "Semua cetakan stiker berikutnya akan menggunakan tanggal ini.\n"
            "Gunakan `/resettanggal` untuk kembali ke tanggal otomatis.",
            parse_mode="Markdown",
        )
        logger.info(f"User {update.effective_user.id} set hardcoded date to {format_date(p_date)}")
    except ValueError as e:
        log_app_error("BOT_DATE", f"Format tanggal salah: {e}", user_id=update.effective_user.id)
        await update.message.reply_text(f"⚠️ {str(e)}")


@auth_check
async def reset_tanggal_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler /resettanggal"""
    global RUNTIME_OVERRIDE_DATE
    RUNTIME_OVERRIDE_DATE = None
    p_date, e_date, _, source_desc = get_effective_dates()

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
    """Handler untuk /cetak <jumlah> [tanggal_opsional]"""
    if not context.args:
        await update.message.reply_text(
            "❓ Berapa lembar stiker yang ingin dicetak?\n\n"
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
            log_app_error("BOT_CETAK", f"Format custom_date salah: {e}", user_id=update.effective_user.id)
            await update.message.reply_text(f"⚠️ {str(e)}")
            return

    await _process_print_to_printer(update, num_sheets, custom_date)


@auth_check
async def unduh_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Handler untuk /unduh. Mendukung:
    1. /unduh pada reply pesan file/gambar -> konversi ke PDF dan kirim balik.
    2. /unduh <jumlah_stiker> [tanggal] -> buat & unduh PDF stiker produksi.
    """
    # 1. Cek apakah user me-reply pesan file/gambar
    reply_msg = update.message.reply_to_message
    if reply_msg and (reply_msg.document or reply_msg.photo):
        handled = await _handle_convert_message_attachment(update, context, reply_msg)
        if handled:
            return

    # 2. Cek apakah pesan itu sendiri punya dokumen/foto
    if update.message.document or update.message.photo:
        handled = await _handle_convert_message_attachment(update, context, update.message)
        if handled:
            return

    # 3. Jika ada argumen stiker: /unduh 1 atau /unduh 2 2026-11-20
    if context.args:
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
                log_app_error("BOT_UNDUH", f"Format custom_date salah: {e}", user_id=update.effective_user.id)
                await update.message.reply_text(f"⚠️ {str(e)}")
                return

        await _process_send_pdf(update, num_sheets, custom_date)
        return

    # 4. Jika tanpa argumen dan tidak me-reply dokumen, tampilkan panduan
    await update.message.reply_text(
        "📥 *PANDUAN PERINTAH /UNDUH & /CONVERT*\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        "1. *Unduh File Stiker Produksi (PDF):*\n"
        "   Ketik `/unduh <jumlah_lembar>`\n"
        "   Contoh: `/unduh 1` atau `/unduh 2 2026-11-25`\n\n"
        "2. *Konversi Dokumen Apapun ke PDF:*\n"
        "   • Kirim file (Word, Excel, PowerPoint, Gambar) dengan caption `/unduh` atau `/convert`\n"
        "   • Atau *reply* pesan file tersebut dengan ketik `/unduh` atau `/convert`\n"
        "   • Dukungan file grup (album): caption `/unduh` berlaku untuk semua file di album!\n\n"
        "Bot akan otomatis mengonversi dokumen tersebut ke format `.pdf` dan mengirimkannya kembali.",
        parse_mode="Markdown",
    )


@auth_check
async def convert_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Handler untuk /convert atau /pdf: mengonversi dokumen/gambar ke format PDF.
    """
    reply_msg = update.message.reply_to_message
    if reply_msg and (reply_msg.document or reply_msg.photo):
        handled = await _handle_convert_message_attachment(update, context, reply_msg)
        if handled:
            return

    if update.message.document or update.message.photo:
        handled = await _handle_convert_message_attachment(update, context, update.message)
        if handled:
            return

    await update.message.reply_text(
        "📄 *KONVERSI DOKUMEN KE PDF*\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        "Fitur ini mengonversi file dokumen apapun ke format PDF:\n"
        "• *MS Word* (`.docx`, `.doc`)\n"
        "• *MS Excel* (`.xlsx`, `.xls`)\n"
        "• *MS PowerPoint* (`.pptx`, `.ppt`)\n"
        "• *Gambar* (`.jpg`, `.jpeg`, `.png`, `.webp`, `.bmp`)\n\n"
        "📥 *Cara Menggunakan:*\n"
        "1. Kirim file langsung dengan caption `/convert` atau `/unduh`\n"
        "2. Atau *reply* pesan file yang sudah dikirim dengan ketik `/convert` atau `/unduh`\n"
        "3. Untuk file album (banyak file), beri caption `/convert` pada salah satu foto/dokumen.",
        parse_mode="Markdown",
    )


async def _process_convert_and_send(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    input_file_path: str,
    original_filename: str,
    status_message=None,
):
    """Mengonversi dokumen/gambar ke format PDF dan mengirimkannya kembali ke pengguna."""
    cfg = get_config()
    user = update.effective_user
    user_id = user.id if user else 0
    username = user.username or (user.first_name if user else "User")

    if status_message:
        try:
            await status_message.edit_text(f"⚙️ Mengonversi `{original_filename}` ke format PDF...", parse_mode="Markdown")
        except Exception:
            pass
    else:
        status_message = await update.effective_message.reply_text(
            f"⚙️ Mengonversi `{original_filename}` ke format PDF...",
            parse_mode="Markdown",
        )

    base_name = os.path.splitext(original_filename)[0]
    out_pdf_name = f"{base_name}.pdf"
    timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_pdf_path = os.path.join(cfg["OUTPUT_DIR"], f"converted_{timestamp_str}_{out_pdf_name}")

    try:
        pdf_path, total_pages, type_desc = convert_to_pdf_only(input_file_path, out_pdf_path)

        with open(pdf_path, "rb") as pdf_file:
            await update.effective_message.reply_document(
                document=pdf_file,
                filename=out_pdf_name,
                caption=(
                    f"✅ *Konversi Berhasil!*\n"
                    f"━━━━━━━━━━━━━━━━━━━━━\n"
                    f"📄 *File:* `{out_pdf_name}`\n"
                    f"📑 *Tipe Asal:* {type_desc}\n"
                    f"📄 *Total Halaman:* {total_pages} halaman"
                ),
                parse_mode="Markdown",
            )

        try:
            await status_message.delete()
        except Exception:
            pass

        log_telegram_input(
            user_id=user_id,
            username=username,
            full_name=user.full_name if user else "",
            input_type="CONVERT_PDF",
            content=f"Converted {original_filename} -> {out_pdf_name} ({total_pages} pages)",
            status="SUCCESS",
        )

    except Exception as e:
        log_app_error("CONVERT_PDF", f"Gagal konversi {original_filename} ke PDF: {e}", user_id=user_id, exc_info=True)
        try:
            await status_message.edit_text(
                f"❌ Gagal mengonversi `{original_filename}` ke PDF:\n`{str(e)}`",
                parse_mode="Markdown",
            )
        except Exception:
            await update.effective_message.reply_text(
                f"❌ Gagal mengonversi `{original_filename}` ke PDF:\n`{str(e)}`",
                parse_mode="Markdown",
            )


async def _process_media_group_after_delay(media_group_id: str, context: ContextTypes.DEFAULT_TYPE):
    """
    Menunggu sampai seluruh file dalam satu media group (album) selesai diunduh,
    kemudian memproses sesuai caption atau menampilkan opsi gabung/cetak.
    """
    # Tunggu sebentar agar semua pesan update Telegram untuk album ini masuk
    await asyncio.sleep(1.8)

    group_data = MEDIA_GROUP_BUFFERS.pop(media_group_id, None)
    if not group_data:
        return

    files = group_data.get("files", [])
    if not files:
        return

    # Urutkan file berdasarkan message_id agar urutan halaman persis seperti yang dikirim user
    files.sort(key=lambda x: x.get("message_id", 0))

    update = group_data["update"]
    caption = group_data.get("caption", "").strip()
    user = update.effective_user
    user_id = user.id if user else 0
    username = user.username or (user.first_name if user else "User")
    cfg = get_config()

    caption_lower = caption.lower()
    is_convert_intent = any(k in caption_lower for k in ["/unduh", "unduh", "/convert", "convert", "to pdf", "ke pdf"])

    # 1. Jika user meminta /unduh atau /convert pada album, tampilkan pilihan:
    # Gabung jadi 1 PDF atau jadikan PDF terpisah per file
    if is_convert_intent:
        if len(files) == 1:
            finfo = files[0]
            await _process_convert_and_send(update, context, finfo["path"], finfo["name"])
            return

        session_id = f"mg_{int(time.time() * 1000)}"
        PENDING_APPROVALS[session_id] = {
            "media_group_id": media_group_id,
            "files": files,
            "user_id": user_id,
            "created_at": time.time(),
        }

        file_list_str = "\n".join([f"• `{f['name']}`" for f in files[:8]])
        if len(files) > 8:
            file_list_str += f"\n• ...dan {len(files) - 8} file lainnya"

        kb = InlineKeyboardMarkup([
            [
                InlineKeyboardButton(f"📑 Gabung Jadi 1 PDF ({len(files)} file)", callback_data=f"mg_merge:{session_id}"),
            ],
            [
                InlineKeyboardButton("📄 Konversi Terpisah per File", callback_data=f"mg_sep:{session_id}"),
                InlineKeyboardButton("❌ Batalkan", callback_data=f"mg_canc:{session_id}"),
            ]
        ])

        await update.effective_message.reply_text(
            f"📦 *Album File Diterima ({len(files)} file)*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"{file_list_str}\n\n"
            f"💡 Ingin menggabungkan semua file ini menjadi *1 file PDF tunggal* atau konversi terpisah?",
            reply_markup=kb,
            parse_mode="Markdown",
        )
        return

    # 2. Cek apakah ada ukuran kertas langsung di caption (misal: "A4", "F4", "A4 2", "/cetak A4")
    direct_paper = None
    direct_copies = 1
    if caption:
        tokens = caption.upper().replace("/", "").split()
        for t in tokens:
            if t in PAPER_SIZES:
                direct_paper = t
            elif t.isdigit():
                direct_copies = max(1, min(50, int(t)))

    if direct_paper:
        # Cetak semua file dalam grup langsung ke ukuran tersebut
        st_msg = await update.effective_message.reply_text(
            f"🖨️ *Mencetak Album ({len(files)} file)* ke ukuran *{direct_paper}* ({direct_copies} copy)...",
            parse_mode="Markdown"
        )
        success_count = 0
        for finfo in files:
            p_res = await _execute_file_print(
                update=update,
                status_message=None,
                file_path=finfo["path"],
                original_filename=finfo["name"],
                paper_size_key=direct_paper,
                copies=direct_copies,
            )
            success_count += 1

        try:
            await st_msg.edit_text(
                f"✅ *Pencetakan Selesai!*\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"🖨️ Berhasil mengirim {success_count} dokumen dari album ke printer.",
                parse_mode="Markdown"
            )
        except Exception:
            pass
        return

    # 3. Jika tidak ada caption cetak/convert langsung:
    # Tanyakan aksi untuk seluruh album: Gabung PDF, Cetak Semua, atau Batalkan
    session_id = f"mg_{int(time.time() * 1000)}"
    PENDING_APPROVALS[session_id] = {
        "media_group_id": media_group_id,
        "files": files,
        "user_id": user_id,
        "created_at": time.time(),
    }

    file_list_str = "\n".join([f"• `{f['name']}`" for f in files[:8]])
    if len(files) > 8:
        file_list_str += f"\n• ...dan {len(files) - 8} file lainnya"

    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(f"📑 Gabung Jadi 1 PDF ({len(files)} file)", callback_data=f"mg_merge:{session_id}"),
        ],
        [
            InlineKeyboardButton("🖨️ Cetak Semua (A4)", callback_data=f"mg_print_a4:{session_id}"),
            InlineKeyboardButton("🖨️ Cetak Semua (F4)", callback_data=f"mg_print_f4:{session_id}"),
        ],
        [
            InlineKeyboardButton("📄 Konversi PDF Terpisah", callback_data=f"mg_sep:{session_id}"),
            InlineKeyboardButton("❌ Batalkan", callback_data=f"mg_canc:{session_id}"),
        ]
    ])

    await update.effective_message.reply_text(
        f"📦 *Album File Diterima ({len(files)} file)*\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"{file_list_str}\n\n"
        f"Silakan pilih aksi untuk kumpulan file ini:",
        reply_markup=kb,
        parse_mode="Markdown",
    )


async def _handle_convert_message_attachment(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    target_message,
) -> bool:
    """Mengambil lampiran dokumen atau foto dari pesan dan memproses konversi ke PDF."""
    cfg = get_config()
    user = update.effective_user

    if target_message.document:
        doc = target_message.document
        filename = doc.file_name or f"dokumen_{int(time.time())}"
        file_obj = await doc.get_file()
    elif target_message.photo:
        photo = target_message.photo[-1]
        filename = f"foto_{int(time.time())}.jpg"
        file_obj = await photo.get_file()
    else:
        return False

    if not is_supported_file(filename):
        await update.effective_message.reply_text(
            f"⚠️ Format file `{filename}` belum didukung untuk konversi.\n"
            "Format yang didukung: *PDF, JPG, PNG, WEBP, BMP, DOCX, DOC, XLSX, XLS, PPTX, PPT*.",
            parse_mode="Markdown",
        )
        return True

    safe_name = re.sub(r"[^a-zA-Z0-9_\-\.]", "_", filename)
    timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    temp_save_path = os.path.join(cfg["TEMP_UPLOAD_DIR"], f"{user.id}_{timestamp_str}_{safe_name}")

    status_dl = await update.effective_message.reply_text("⏳ Mengunduh file untuk dikonversi...")
    try:
        await file_obj.download_to_drive(temp_save_path)
    except Exception as e:
        log_app_error("FILE_DOWNLOAD", f"Gagal mengunduh file {filename}: {e}", user_id=user.id, exc_info=True)
        await status_dl.edit_text(f"❌ Gagal mengunduh file: `{str(e)}`")
        return True

    await _process_convert_and_send(update, context, temp_save_path, safe_name, status_message=status_dl)
    return True


async def _show_file_preview_approval(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    file_path: str,
    original_filename: str,
    paper_size: str = "A4",
    copies: int = 1,
    status_message=None,
):
    """Menghasilkan pratinjau (preview gambar) dari file dan mengirimkannya untuk persetujuan cetak."""
    cfg = get_config()
    user = update.effective_user
    user_id = user.id if user else 0

    if status_message:
        try:
            await status_message.edit_text("⏳ Menyiapkan preview dokumen...", parse_mode="Markdown")
        except Exception:
            pass
    else:
        status_message = await update.effective_message.reply_text("⏳ Menyiapkan preview dokumen...", parse_mode="Markdown")

    timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    preview_pdf_path = os.path.join(cfg["OUTPUT_DIR"], f"prev_{timestamp_str}_{original_filename}.pdf")
    preview_img_path = os.path.join(cfg["OUTPUT_DIR"], f"prev_{timestamp_str}_{original_filename}.png")

    try:
        # 1. Konversi ke PDF sementara
        pdf_path, total_pages, type_desc = convert_to_pdf_only(file_path, preview_pdf_path)

        # 2. Render halaman awal menjadi gambar preview
        img_path, pages_count = generate_preview_image(pdf_path, preview_img_path, page_index=0, dpi=130, max_pages=2)

        approval_id = f"{user_id}_{int(time.time() * 1000)}"
        PENDING_APPROVALS[approval_id] = {
            "file_path": file_path,
            "pdf_path": pdf_path,
            "preview_image_path": img_path,
            "filename": original_filename,
            "paper_size": paper_size,
            "copies": copies,
            "user_id": user_id,
            "created_at": time.time(),
        }

        approval_kb = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("✅ Setuju & Cetak", callback_data=f"prev_appr:{approval_id}"),
                InlineKeyboardButton("📄 Unduh PDF", callback_data=f"prev_down:{approval_id}"),
            ],
            [
                InlineKeyboardButton("❌ Batalkan", callback_data=f"prev_canc:{approval_id}"),
            ]
        ])

        caption_text = (
            f"👁️ *PREVIEW DOKUMEN SEBELUM DICETAK*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📄 *File:* `{original_filename}`\n"
            f"📑 *Tipe:* {type_desc}\n"
            f"📄 *Total Halaman:* {total_pages} halaman\n"
            f"🖨️ *Target Cetak:* *{paper_size}* ({copies} copy)\n\n"
            f"⚠️ *Perhatian:* Dokumen jenis spreadsheet/presentasi perlu dipastikan pratinjaunya sebelum dicetak ke printer fisik.\n"
            f"Apakah pratinjau di atas sudah sesuai dan disetujui untuk dicetak?"
        )

        try:
            await status_message.delete()
        except Exception:
            pass

        with open(img_path, "rb") as pf:
            await update.effective_message.reply_photo(
                photo=pf,
                caption=caption_text,
                reply_markup=approval_kb,
                parse_mode="Markdown",
            )

    except Exception as e:
        log_app_error("PREVIEW_GEN", f"Gagal membuat preview {original_filename}: {e}", user_id=user_id, exc_info=True)
        try:
            fallback_kb = InlineKeyboardMarkup([
                [
                    InlineKeyboardButton(f"🖨️ Tetap Cetak ({paper_size})", callback_data=f"direct_print:{paper_size}:{copies}"),
                    InlineKeyboardButton("❌ Batalkan", callback_data="action:cancel"),
                ]
            ])
            context.user_data["pending_file"] = {
                "file_path": file_path,
                "filename": original_filename,
                "paper_size": paper_size,
                "copies": copies,
            }
            await status_message.edit_text(
                f"⚠️ Tidak dapat membuat gambar preview untuk `{original_filename}`:\n`{str(e)}`\n\n"
                f"Tetap ingin mencetak file ini?",
                reply_markup=fallback_kb,
                parse_mode="Markdown"
            )
        except Exception:
            pass


@auth_check
async def handle_number(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler shortcut: angka langsung (misal: 5) -> cetak stiker ke printer."""
    text = update.message.text.strip()
    if re.match(r"^\d+$", text):
        num_sheets = int(text)
        await _process_print_to_printer(update, num_sheets)


# ==============================================================
# FITUR CETAK FILE LAIN (PDF, GAMBAR, OFFICE) & ATUR UKURAN
# ==============================================================

@auth_check
async def cetak_file_guide_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler /cetakfile - Panduan cetak file dokumen/gambar."""
    await update.message.reply_text(
        "📄 *PANDUAN MENCETAK FILE LAIN*\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        "Anda dapat mencetak dokumen lain selain stiker produksi langsung ke printer!\n\n"
        "📥 *Format yang didukung:*\n"
        "• *PDF*\n"
        "• *Gambar*: JPG, PNG, WEBP, BMP\n"
        "• *MS Word*: .docx, .doc\n"
        "• *MS Excel*: .xlsx, .xls *(dengan pratinjau/preview sebelum cetak)*\n"
        "• *MS PowerPoint*: .pptx, .ppt *(dengan pratinjau/preview sebelum cetak)*\n\n"
        "📥 *Langkah-langkah:*\n"
        "1. Kirimkan file ke chat ini (bisa satu per satu atau sekaligus dalam grup/album).\n"
        "2. Jika file Excel/PowerPoint, bot akan menampilkan preview gambar dan meminta persetujuan.\n"
        "3. Untuk file lain, pilih ukuran dokumen (F4, A4, Letter, Legal, A5, A3) dan jumlah copy.\n"
        "4. Klik *🖨️ Cetak Sekarang*!\n\n"
        "💡 *Tips Cepat:* Kirim file dengan caption nama ukuran, misal:\n"
        "• `A4` → Langsung cetak ukuran A4 (1 copy)\n"
        "• `F4 2` → Langsung cetak ukuran F4 (2 copy)\n"
        "• `/unduh` atau `/convert` → Konversi file ke PDF tanpa mencetak",
        parse_mode="Markdown",
    )


@auth_check
async def handle_document_or_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler saat user mengirimkan file dokumen (PDF, Office) atau foto/gambar."""
    cfg = get_config()
    user = update.effective_user
    caption = (update.message.caption or "").strip()

    # Tangani Media Group (album telegram)
    media_group_id = update.message.media_group_id
    if media_group_id:
        if caption:
            MEDIA_GROUP_CAPTIONS[media_group_id] = caption
        elif media_group_id in MEDIA_GROUP_CAPTIONS:
            caption = MEDIA_GROUP_CAPTIONS[media_group_id]

    # Dapatkan file objek dari dokumen atau foto
    if update.message.document:
        doc = update.message.document
        filename = doc.file_name or f"dokumen_{int(time.time())}.pdf"
        file_obj = await doc.get_file()
    elif update.message.photo:
        photo = update.message.photo[-1]  # Resolusi tertinggi
        filename = f"foto_{int(time.time())}.jpg"
        file_obj = await photo.get_file()
    else:
        return

    # Validasi format file
    if not is_supported_file(filename):
        await update.message.reply_text(
            f"⚠️ Format file `{filename}` belum didukung.\n"
            "Format yang didukung: *PDF, JPG, PNG, WEBP, BMP, DOCX, DOC, XLSX, XLS, PPTX, PPT*.",
            parse_mode="Markdown",
        )
        return

    # Unduh file ke direktori temporary
    safe_name = re.sub(r"[^a-zA-Z0-9_\-\.]", "_", filename)
    timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    temp_save_path = os.path.join(cfg["TEMP_UPLOAD_DIR"], f"{user.id}_{timestamp_str}_{safe_name}")

    # Jika merupakan bagian dari media_group (album foto/dokumen), tampung dan buffer
    if media_group_id:
        file_unique_id = getattr(file_obj, "file_unique_id", None) or f"{int(time.time()*1000)}"
        temp_save_path = os.path.join(cfg["TEMP_UPLOAD_DIR"], f"{user.id}_{timestamp_str}_{file_unique_id}_{safe_name}")

        try:
            await file_obj.download_to_drive(temp_save_path)
        except Exception as e:
            log_app_error("FILE_DOWNLOAD", f"Gagal mengunduh file media group {filename}: {e}", user_id=user.id, exc_info=True)
            return

        file_item = {
            "path": temp_save_path,
            "name": safe_name,
            "filename": filename,
            "message_id": update.message.message_id if update.message else 0,
        }

        if media_group_id not in MEDIA_GROUP_BUFFERS:
            MEDIA_GROUP_BUFFERS[media_group_id] = {
                "files": [file_item],
                "update": update,
                "caption": caption,
                "task": None,
            }
        else:
            MEDIA_GROUP_BUFFERS[media_group_id]["files"].append(file_item)
            if caption:
                MEDIA_GROUP_BUFFERS[media_group_id]["caption"] = caption

        # Batalkan timer sebelumnya jika masih ada, dan buat timer baru
        prev_task = MEDIA_GROUP_BUFFERS[media_group_id].get("task")
        if prev_task and not prev_task.done():
            prev_task.cancel()

        MEDIA_GROUP_BUFFERS[media_group_id]["task"] = asyncio.create_task(
            _process_media_group_after_delay(media_group_id, context)
        )
        return

    status_dl = await update.message.reply_text("⏳ Mengunduh file dari Telegram...")
    try:
        await file_obj.download_to_drive(temp_save_path)
    except Exception as e:
        log_app_error("FILE_DOWNLOAD", f"Gagal mengunduh file {filename}: {e}", user_id=user.id, exc_info=True)
        await status_dl.edit_text(f"❌ Gagal mengunduh file: `{str(e)}`")
        return

    # 1. Cek apakah caption meminta konversi ke PDF (/unduh, /convert, to pdf, ke pdf)
    caption_lower = caption.lower()
    is_convert_intent = any(k in caption_lower for k in ["/unduh", "unduh", "/convert", "convert", "to pdf", "ke pdf"])
    if is_convert_intent:
        await _process_convert_and_send(update, context, temp_save_path, safe_name, status_message=status_dl)
        return

    # 2. Cek apakah user menuliskan ukuran kertas di caption (misal: "A4", "F4", "A4 2", "/cetak A4")
    direct_paper = None
    direct_copies = 1
    if caption:
        tokens = caption.upper().replace("/", "").split()
        for t in tokens:
            if t in PAPER_SIZES:
                direct_paper = t
            elif t.isdigit():
                direct_copies = max(1, min(50, int(t)))

    # 3. Cek apakah file memerlukan preview wajib sebelum cetak (Excel, PowerPoint)
    if needs_preview(filename):
        target_paper = direct_paper or "A4"
        await _show_file_preview_approval(
            update=update,
            context=context,
            file_path=temp_save_path,
            original_filename=safe_name,
            paper_size=target_paper,
            copies=direct_copies,
            status_message=status_dl,
        )
        return

    # 4. Jika tidak butuh preview dan direct_paper sudah ditentukan di caption, langsung cetak
    if direct_paper:
        await status_dl.edit_text(f"⚙️ Memproses file ke ukuran *{direct_paper}* ({direct_copies} copy)...", parse_mode="Markdown")
        await _execute_file_print(
            update=update,
            status_message=status_dl,
            file_path=temp_save_path,
            original_filename=safe_name,
            paper_size_key=direct_paper,
            copies=direct_copies,
        )
        return

    # 5. Jika tidak ada caption ukuran, tampilkan menu inline button
    try:
        await status_dl.delete()
    except Exception:
        pass

    context.user_data["pending_file"] = {
        "file_path": temp_save_path,
        "filename": safe_name,
        "paper_size": "A4",
        "copies": 1,
    }

    target_printer = cfg.get("PRINTER_NAME") or get_default_printer_name()
    keyboard = build_paper_selection_keyboard(selected_paper="A4", copies=1)

    await update.message.reply_text(
        f"📄 *File Diterima: `{safe_name}`*\n"
        f"📑 *Tipe:* {get_file_type_description(safe_name)}\n"
        f"🖨️ *Printer Target*: `{target_printer}`\n\n"
        f"Silakan pilih *Ukuran Dokumen / Kertas* & *Jumlah Copy* di bawah ini:",
        reply_markup=keyboard,
        parse_mode="Markdown",
    )


async def handle_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler interaksi inline buttons (pemilihan ukuran kertas, copies, dan tombol cetak)."""
    query = update.callback_query
    user = update.effective_user
    user_id = user.id if user else 0
    username = user.username or (user.first_name if user else "User")
    cfg = get_config()

    try:
        await query.answer()
    except Exception:
        pass

    # Cek otorisasi user pada tombol
    if not is_authorized(user_id):
        log_telegram_input(
            user_id=user_id,
            username=username,
            full_name=user.full_name if user else "",
            input_type="CALLBACK",
            content=query.data,
            status="UNAUTHORIZED",
        )
        await query.answer("⛔ Anda tidak memiliki akses!", show_alert=True)
        return

    log_telegram_input(
        user_id=user_id,
        username=username,
        full_name=user.full_name if user else "",
        input_type="CALLBACK",
        content=query.data,
        status="SUCCESS",
    )

    data = query.data

    # ==========================================================
    # ROUTING CALLBACK FITUR HISTORY, PRINT LATEST & CLEAR
    # ==========================================================
    if data == "reprint:latest":
        await _handle_reprint_latest(update, context, message_to_edit=query.message)
        return

    elif data.startswith("print_order:"):
        order_id = int(data.split(":", 1)[1])
        job = history_service.get_job_by_order(order_id)
        if not job:
            await query.answer(f"⚠️ Dokumen #{order_id} tidak ditemukan di riwayat!", show_alert=True)
            return
        await _execute_history_job_print(update, context, job, order_id, message_to_edit=query.message)
        return

    elif data.startswith("hist_page:"):
        page_num = int(data.split(":", 1)[1])
        text, kb = build_file_history_view(page=page_num)
        await query.edit_message_text(text, reply_markup=kb, parse_mode="Markdown")
        return

    elif data == "hist_info":
        await query.answer("Navigasi halaman daftar file history", show_alert=False)
        return

    elif data == "hist_action:clear_menu":
        await _show_clear_history_menu(query.message)
        return

    elif data.startswith("clear_hist:"):
        spec = data.split(":", 1)[1]
        all_hist = history_service.get_all_history()
        orders = history_service.parse_order_input(spec, max_order=len(all_hist))
        if not orders:
            await query.answer("⚠️ Tidak ada riwayat yang cocok untuk dihapus.", show_alert=True)
            return
        res = history_service.delete_history_by_orders(orders)
        file_list_str = "\n".join([f"• `{fname}`" for fname in res["deleted_files"][:10]])
        if len(res["deleted_files"]) > 10:
            file_list_str += f"\n• ...dan {len(res['deleted_files']) - 10} dokumen lainnya"

        back_kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("📋 Kembali ke Daftar Riwayat", callback_data="hist_page:1")]
        ])

        await query.edit_message_text(
            f"🗑️ *Riwayat Berhasil Dihapus!*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"Berhasil membersihkan: *{res['deleted_count']} dokumen*\n\n"
            f"📄 *File yang dihapus:*\n{file_list_str}\n\n"
            f"📊 *Sisa riwayat aktif*: {res['remaining_count']} dokumen",
            reply_markup=back_kb,
            parse_mode="Markdown",
        )
        return

    # ==========================================================
    # ROUTING CALLBACK MEDIA GROUP (ALBUM GABUNG / PISAH / CETAK)
    # ==========================================================
    if data.startswith("mg_merge:"):
        session_id = data.split(":", 1)[1]
        session = PENDING_APPROVALS.get(session_id)
        if not session or not session.get("files"):
            await query.answer("⚠️ Sesi album telah kedaluwarsa.", show_alert=True)
            return

        files = session["files"]
        input_paths = [f["path"] for f in files if os.path.isfile(f["path"])]
        if not input_paths:
            await query.edit_message_text("⚠️ File dalam album sudah tidak ditemukan.")
            PENDING_APPROVALS.pop(session_id, None)
            return

        await query.answer("⏳ Menggabungkan file...")
        await query.edit_message_text(f"⚙️ Sedang menggabungkan {len(input_paths)} file menjadi 1 PDF...", parse_mode="Markdown")

        timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        merged_pdf_name = f"album_{timestamp_str}.pdf"
        merged_pdf_path = os.path.join(cfg["OUTPUT_DIR"], merged_pdf_name)

        try:
            out_pdf, total_pages = merge_multiple_files_to_pdf(input_paths, merged_pdf_path, paper_size_key="A4")
            with open(out_pdf, "rb") as f:
                await query.message.reply_document(
                    document=f,
                    filename=merged_pdf_name,
                    caption=(
                        f"✅ *Penggabungan Album Berhasil!*\n"
                        f"━━━━━━━━━━━━━━━━━━━━━\n"
                        f"📄 *File:* `{merged_pdf_name}`\n"
                        f"📑 *Jumlah File Digabung:* {len(input_paths)} file\n"
                        f"📄 *Total Halaman:* {total_pages} halaman"
                    ),
                    parse_mode="Markdown",
                )
            try:
                await query.message.delete()
            except Exception:
                pass
        except Exception as e:
            log_app_error("ALBUM_MERGE", f"Gagal gabung album ke PDF: {e}", user_id=user_id, exc_info=True)
            await query.edit_message_text(f"❌ Gagal menggabungkan album: `{str(e)}`")
        finally:
            PENDING_APPROVALS.pop(session_id, None)
        return

    elif data.startswith("mg_sep:"):
        session_id = data.split(":", 1)[1]
        session = PENDING_APPROVALS.pop(session_id, None)
        if not session or not session.get("files"):
            await query.answer("⚠️ Sesi album telah kedaluwarsa.", show_alert=True)
            return

        files = session["files"]
        await query.answer("⏳ Memproses konversi per file...")
        await query.edit_message_text(f"⚙️ Mengonversi {len(files)} file ke PDF secara terpisah...", parse_mode="Markdown")

        for finfo in files:
            if os.path.isfile(finfo["path"]):
                await _process_convert_and_send(update, context, finfo["path"], finfo["name"])

        try:
            await query.message.delete()
        except Exception:
            pass
        return

    elif data.startswith("mg_print_a4:") or data.startswith("mg_print_f4:"):
        paper = "A4" if "a4" in data else "F4"
        session_id = data.split(":", 1)[1]
        session = PENDING_APPROVALS.pop(session_id, None)
        if not session or not session.get("files"):
            await query.answer("⚠️ Sesi album telah kedaluwarsa.", show_alert=True)
            return

        files = session["files"]
        await query.answer(f"🖨️ Mencetak {len(files)} file ke {paper}...")
        await query.edit_message_text(f"🖨️ Sedang mencetak {len(files)} dokumen ke ukuran *{paper}*...", parse_mode="Markdown")

        success_count = 0
        for finfo in files:
            if os.path.isfile(finfo["path"]):
                await _execute_file_print(
                    update=update,
                    status_message=None,
                    file_path=finfo["path"],
                    original_filename=finfo["name"],
                    paper_size_key=paper,
                    copies=1,
                )
                success_count += 1

        await query.edit_message_text(
            f"✅ *Pencetakan Selesai!*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🖨️ Berhasil mengirim {success_count} file ke printer ({paper}).",
            parse_mode="Markdown",
        )
        return

    elif data.startswith("mg_canc:"):
        session_id = data.split(":", 1)[1]
        session = PENDING_APPROVALS.pop(session_id, None)
        if session:
            for finfo in session.get("files", []):
                p = finfo.get("path")
                if p and os.path.isfile(p):
                    try:
                        os.remove(p)
                    except Exception:
                        pass
        await query.answer("Album dibatalkan.")
        await query.edit_message_text("❌ Proses album file dibatalkan.")
        return

    # ==========================================================
    # ROUTING CALLBACK PERSETUJUAN PREVIEW (EXCEL/PPT/PREVIEW)
    # ==========================================================
    if data.startswith("prev_appr:"):
        approval_id = data.split(":", 1)[1]
        appr_data = PENDING_APPROVALS.get(approval_id)
        if not appr_data or not os.path.isfile(appr_data.get("file_path", "")):
            await query.answer("⚠️ Sesi persetujuan preview telah kedaluwarsa atau file sudah dibersihkan.", show_alert=True)
            return

        file_path = appr_data["file_path"]
        orig_name = appr_data["filename"]
        paper_size = appr_data["paper_size"]
        copies = appr_data["copies"]

        await query.answer("✅ Persetujuan diterima, memproses cetak...")
        try:
            await query.edit_message_caption(
                caption=f"✅ *Persetujuan Diterima!*\nSedang memproses dan mencetak `{orig_name}` ke ukuran *{paper_size}* ({copies} copy)...",
                parse_mode="Markdown"
            )
        except Exception:
            pass

        await _execute_file_print(
            update=update,
            status_message=query.message,
            file_path=file_path,
            original_filename=orig_name,
            paper_size_key=paper_size,
            copies=copies,
        )
        PENDING_APPROVALS.pop(approval_id, None)
        return

    elif data.startswith("prev_down:"):
        approval_id = data.split(":", 1)[1]
        appr_data = PENDING_APPROVALS.get(approval_id)
        if not appr_data:
            await query.answer("⚠️ Sesi persetujuan telah kedaluwarsa.", show_alert=True)
            return

        pdf_path = appr_data.get("pdf_path")
        if not pdf_path or not os.path.isfile(pdf_path):
            await query.answer("⏳ Mengonversi ke PDF...", show_alert=False)
            cfg = get_config()
            pdf_path = os.path.join(cfg["OUTPUT_DIR"], f"conv_{int(time.time())}_{appr_data['filename']}.pdf")
            convert_to_pdf_only(appr_data["file_path"], pdf_path)

        base_no_ext = os.path.splitext(appr_data["filename"])[0]
        pdf_name = f"{base_no_ext}.pdf"
        with open(pdf_path, "rb") as f:
            await query.message.reply_document(
                document=f,
                filename=pdf_name,
                caption=f"📄 File PDF hasil konversi dari `{appr_data['filename']}`"
            )
        await query.answer("✅ File PDF berhasil dikirim!", show_alert=False)
        return

    elif data.startswith("prev_canc:"):
        approval_id = data.split(":", 1)[1]
        appr_data = PENDING_APPROVALS.pop(approval_id, None)
        if appr_data:
            for p in [appr_data.get("file_path"), appr_data.get("pdf_path"), appr_data.get("preview_image_path")]:
                if p and os.path.isfile(p):
                    try:
                        os.remove(p)
                    except Exception:
                        pass
        await query.answer("Pencetakan dibatalkan.")
        try:
            await query.edit_message_caption(caption="❌ Pencetakan dokumen dibatalkan oleh pengguna.")
        except Exception:
            await query.message.reply_text("❌ Pencetakan dokumen dibatalkan.")
        return

    elif data.startswith("direct_print:"):
        parts = data.split(":")
        paper_size = parts[1] if len(parts) > 1 else "A4"
        copies = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 1
        pending = context.user_data.get("pending_file")
        if not pending or not os.path.isfile(pending.get("file_path", "")):
            await query.answer("⚠️ File tidak ditemukan atau sesi kedaluwarsa.", show_alert=True)
            return
        await query.edit_message_text(f"⏳ Sedang mencetak `{pending['filename']}` ({copies} copy)...")
        await _execute_file_print(
            update=update,
            status_message=query.message,
            file_path=pending["file_path"],
            original_filename=pending["filename"],
            paper_size_key=paper_size,
            copies=copies,
        )
        context.user_data.pop("pending_file", None)
        return

    # ==========================================================
    # ROUTING CALLBACK PENDING FILE (DOKUMEN/GAMBAR BARU)
    # ==========================================================
    pending = context.user_data.get("pending_file")
    if not pending or not os.path.isfile(pending.get("file_path", "")):
        await query.edit_message_text("⚠️ Sesi dokumen telah kedaluwarsa atau file sudah dibersihkan. Silakan kirim ulang filenya.")
        return

    if data.startswith("paper:"):
        new_paper = data.split(":", 1)[1]
        pending["paper_size"] = new_paper
        spec = get_paper_spec(new_paper)
        await query.edit_message_reply_markup(
            reply_markup=build_paper_selection_keyboard(new_paper, pending["copies"])
        )

    elif data == "copy:inc":
        if pending["copies"] < 50:
            pending["copies"] += 1
            await query.edit_message_reply_markup(
                reply_markup=build_paper_selection_keyboard(pending["paper_size"], pending["copies"])
            )

    elif data == "copy:dec":
        if pending["copies"] > 1:
            pending["copies"] -= 1
            await query.edit_message_reply_markup(
                reply_markup=build_paper_selection_keyboard(pending["paper_size"], pending["copies"])
            )

    elif data == "copy:info":
        await query.answer(f"Jumlah copy yang akan dicetak: {pending['copies']}", show_alert=False)

    elif data == "action:convert_pdf":
        file_path = pending["file_path"]
        orig_name = pending["filename"]
        await query.edit_message_text(f"⚙️ Mengonversi `{orig_name}` ke format PDF...", parse_mode="Markdown")
        await _process_convert_and_send(update, context, file_path, orig_name, status_message=query.message)
        context.user_data.pop("pending_file", None)
        return

    elif data == "action:preview":
        file_path = pending["file_path"]
        orig_name = pending["filename"]
        paper_size = pending["paper_size"]
        copies = pending["copies"]
        await query.edit_message_text("⏳ Menyiapkan pratinjau dokumen...", parse_mode="Markdown")
        await _show_file_preview_approval(
            update=update,
            context=context,
            file_path=file_path,
            original_filename=orig_name,
            paper_size=paper_size,
            copies=copies,
            status_message=query.message,
        )
        context.user_data.pop("pending_file", None)
        return

    elif data == "action:cancel":
        # Hapus file temporary
        try:
            if os.path.isfile(pending["file_path"]):
                os.remove(pending["file_path"])
        except Exception:
            pass
        context.user_data.pop("pending_file", None)
        await query.edit_message_text("❌ Pencetakan dokumen dibatalkan.")

    elif data == "action:print":
        # Eksekusi pencetakan
        file_path = pending["file_path"]
        orig_name = pending["filename"]
        paper_size = pending["paper_size"]
        copies = pending["copies"]

        await query.edit_message_text(f"⏳ Sedang memproses dan mencetak `{orig_name}` pada kertas *{paper_size}* ({copies} copy)...", parse_mode="Markdown")

        await _execute_file_print(
            update=update,
            status_message=query.message,
            file_path=file_path,
            original_filename=orig_name,
            paper_size_key=paper_size,
            copies=copies,
        )
        context.user_data.pop("pending_file", None)


async def _execute_file_print(
    update: Update,
    status_message,
    file_path: str,
    original_filename: str,
    paper_size_key: str,
    copies: int,
):
    """Helper untuk memproses resizing file ke ukuran target dan mengirimkannya ke printer."""
    cfg = get_config()
    user = update.effective_user
    user_id = user.id if user else 0
    username = user.username or (user.first_name if user else "User")

    target_printer = cfg.get("PRINTER_NAME") or get_default_printer_name()
    timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    ready_pdf_name = f"print_{paper_size_key}_{timestamp_str}_{original_filename}.pdf"
    ready_pdf_path = os.path.join(cfg["OUTPUT_DIR"], ready_pdf_name)

    try:
        # 1. Sesuaikan dokumen/gambar ke ukuran kertas target
        prepared_path, total_pages, doc_desc = prepare_document_for_print(
            input_file_path=file_path,
            output_pdf_path=ready_pdf_path,
            paper_size_key=paper_size_key,
        )

        # 2. Kirim ke printer dengan DevMode ukuran kertas & copies (non-blocking + spooler polling)
        print_res = await asyncio.to_thread(
            print_document,
            file_path=prepared_path,
            printer_name=target_printer,
            paper_size_key=paper_size_key,
            copies=copies,
            doc_type=f"{doc_desc} ({original_filename})",
            user_id=user_id,
            username=username,
        )

        # 3. Simpan ke sistem riwayat (history service)
        history_entry = history_service.add_history_job(
            file_path=prepared_path,
            display_name=original_filename,
            paper_size=paper_size_key,
            copies=copies,
            doc_type=f"{doc_desc} ({original_filename})",
            printer_name=print_res.get("printer_name") or target_printer,
            status="SUCCESS" if print_res["success"] else "FAILED",
            user_id=user_id,
            username=username,
            error_detail=print_res.get("error_detail"),
        )

        stage_note = f" [{cfg['ENV'].upper()}]" if cfg["ENV"] == "testing" else ""

        # 4. Laporkan hasil cetak
        if print_res["success"]:
            msg = (
                f"🖨️ *Dokumen Berhasil Dikirim ke Printer!*{stage_note}\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"📄 File: `{original_filename}`\n"
                f"🖨️ Printer: *{print_res['printer_name']}*\n"
                f"📐 Ukuran Kertas: *{print_res['paper_size']}*\n"
                f"📋 Jumlah Cetak: *{copies} copy* ({total_pages} halaman/dokumen)\n"
            )
            if cfg["ENV"] == "testing" and not cfg["AUTO_DELETE_PDF"]:
                msg += f"\n💾 _File tersimpan di: {ready_pdf_path}_"

            await status_message.edit_text(msg, parse_mode="Markdown")
            logger.info(f"User {user_id} mencetak file {original_filename} ({paper_size_key}) ke {target_printer}")

        else:
            err_msg = (
                f"❌ *GAGAL MENCETAK DOKUMEN!*{stage_note}\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"📄 File: `{original_filename}`\n"
                f"🖨️ Printer: *{print_res['printer_name'] or target_printer}*\n"
                f"⚠️ *Penyebab*: {print_res['error_detail'] or print_res['message']}\n"
            )
            if print_res.get("solutions"):
                err_msg += "\n💡 *Langkah Perbaikan:*\n"
                for sol in print_res["solutions"]:
                    err_msg += f"• {sol}\n"

            err_msg += "\n💡 _Setelah memeriksa printer, Anda dapat mencetak ulang file ini tanpa upload lagi dengan menekan tombol di bawah atau ketik `/printlatest`._"

            retry_kb = InlineKeyboardMarkup([
                [InlineKeyboardButton("🔁 Cetak Ulang Dokumen Terakhir", callback_data="reprint:latest")]
            ])

            await status_message.edit_text(err_msg, reply_markup=retry_kb, parse_mode="Markdown")
            logger.error(f"Gagal cetak dokumen: {print_res['error_detail']}")

        # 5. Bersihkan file temp upload mentah dari Telegram
        try:
            if os.path.isfile(file_path):
                os.remove(file_path)
        except Exception:
            pass

    except Exception as e:
        log_app_error("PROCESS_FILE_PRINT", f"Gagal memproses file {original_filename}: {e}", user_id=user_id, exc_info=True)
        await status_message.edit_text(
            f"❌ Terjadi kesalahan saat memproses file dokumen.\nError: `{str(e)}`",
            parse_mode="Markdown",
        )


# ==============================================================
# FITUR HISTORY, PRINT LATEST & CLEAR HISTORY
# ==============================================================

def build_file_history_view(page: int = 1, page_size: int = 8):
    """
    Membuat antarmuka pesan daftar file history sesuai permintaan pengguna:
    Hanya menampilkan nama file dan kapan job tersebut di-print, serta tombol cetak.
    """
    all_history = history_service.get_all_history()
    if not all_history:
        text = (
            "📋 *DAFTAR FILE HISTORY*\n"
            "━━━━━━━━━━━━━━━━━━━━━\n"
            "Belum ada riwayat file yang tersimpan.\n"
            "Kirim file dokumen (PDF/Gambar) ke bot untuk mulai mencetak!"
        )
        return text, None

    total_items = len(all_history)
    total_pages = max(1, (total_items + page_size - 1) // page_size)
    page = max(1, min(page, total_pages))

    start_idx = (page - 1) * page_size
    end_idx = min(start_idx + page_size, total_items)
    page_items = all_history[start_idx:end_idx]

    text = (
        f"📋 *DAFTAR FILE HISTORY* (Total: {total_items} Dokumen)\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
    )

    for item in page_items:
        order_id = item.get("id")
        fname = item.get("display_name") or item.get("file_name", "Dokumen")
        ts = item.get("timestamp", "-")
        # Format ringkas: nama file dan waktu print
        text += f"*{order_id}.* `{fname}`\n   📅 {ts}\n"

    text += (
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "🖨️ *Cara Cetak Ulang Dokumen:*\n"
        "• Tekan tombol nomor di bawah untuk langsung mencetak\n"
        "• Atau ketik perintah: `/printfile <nomor>` (contoh: `/printfile 1`)\n"
    )

    buttons = []
    row = []
    for item in page_items:
        order_id = item.get("id")
        row.append(InlineKeyboardButton(f"🖨️ #{order_id}", callback_data=f"print_order:{order_id}"))
        if len(row) == 4:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)

    nav_row = []
    if total_pages > 1:
        if page > 1:
            nav_row.append(InlineKeyboardButton("⬅️ Prev", callback_data=f"hist_page:{page - 1}"))
        nav_row.append(InlineKeyboardButton(f"📄 Hal {page}/{total_pages}", callback_data="hist_info"))
        if page < total_pages:
            nav_row.append(InlineKeyboardButton("Next ➡️", callback_data=f"hist_page:{page + 1}"))
        buttons.append(nav_row)

    buttons.append([
        InlineKeyboardButton("🗑️ Hapus History", callback_data="hist_action:clear_menu"),
        InlineKeyboardButton("🔄 Segarkan", callback_data=f"hist_page:{page}"),
    ])

    return text, InlineKeyboardMarkup(buttons)


async def _handle_reprint_latest(update: Update, context: ContextTypes.DEFAULT_TYPE, message_to_edit=None):
    """Mencetak ulang dokumen terakhir tanpa perlu upload ulang (Fitur 1)."""
    user = update.effective_user
    user_id = user.id if user else 0
    username = user.username or (user.first_name if user else "User")
    cfg = get_config()
    target_printer = cfg.get("PRINTER_NAME") or get_default_printer_name()

    job = history_service.get_latest_job(user_id=user_id)
    if not job:
        msg = "⚠️ Belum ada riwayat dokumen yang pernah dicetak."
        if message_to_edit:
            await message_to_edit.edit_text(msg)
        else:
            await update.effective_message.reply_text(msg)
        return

    file_path = job.get("file_path", "")
    display_name = job.get("display_name") or job.get("file_name", "Dokumen")
    paper_size = job.get("paper_size", "A4")
    copies = job.get("copies", 1)
    doc_type = job.get("doc_type", "Dokumen")

    if not file_path or not os.path.isfile(file_path):
        err = f"⚠️ File fisik untuk dokumen terakhir (`{display_name}`) sudah tidak ditemukan di server atau telah dibersihkan."
        if message_to_edit:
            await message_to_edit.edit_text(err, parse_mode="Markdown")
        else:
            await update.effective_message.reply_text(err, parse_mode="Markdown")
        return

    loading_text = (
        f"⏳ Sedang mencetak ulang dokumen terakhir:\n"
        f"📄 File: `{display_name}`\n"
        f"🖨️ Printer: *{target_printer}*\n"
        f"📐 Ukuran: *{paper_size}* ({copies} copy)..."
    )

    if message_to_edit:
        status_msg = message_to_edit
        await status_msg.edit_text(loading_text, parse_mode="Markdown")
    else:
        status_msg = await update.effective_message.reply_text(loading_text, parse_mode="Markdown")

    print_res = await asyncio.to_thread(
        print_document,
        file_path=file_path,
        printer_name=target_printer,
        paper_size_key=paper_size,
        copies=copies,
        doc_type=f"Cetak Ulang - {doc_type}",
        user_id=user_id,
        username=username,
    )

    if print_res["success"]:
        history_service.update_latest_job_status("SUCCESS", None)
        await status_msg.edit_text(
            f"🖨️ *Dokumen Terakhir Berhasil Dicetak Ulang!*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📄 File: `{display_name}`\n"
            f"🖨️ Printer: *{print_res['printer_name']}*\n"
            f"📐 Ukuran: *{paper_size}*\n"
            f"📋 Jumlah: *{copies} copy*",
            parse_mode="Markdown",
        )
        logger.info(f"User {user_id} berhasil cetak ulang dokumen terakhir: {display_name}")
    else:
        history_service.update_latest_job_status("FAILED", print_res.get("error_detail"))
        retry_kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🔁 Coba Cetak Ulang Lagi", callback_data="reprint:latest")]
        ])
        err_msg = (
            f"❌ *GAGAL MENCETAK ULANG DOKUMEN!*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📄 File: `{display_name}`\n"
            f"🖨️ Printer: *{print_res['printer_name'] or target_printer}*\n"
            f"⚠️ *Penyebab*: {print_res['error_detail'] or print_res['message']}\n"
        )
        if print_res.get("solutions"):
            err_msg += "\n💡 *Langkah Perbaikan:*\n"
            for sol in print_res["solutions"]:
                err_msg += f"• {sol}\n"
        err_msg += "\n_Tekan tombol di bawah untuk mencoba cetak ulang lagi setelah printer siap._"
        await status_msg.edit_text(err_msg, reply_markup=retry_kb, parse_mode="Markdown")


async def _execute_history_job_print(update: Update, context: ContextTypes.DEFAULT_TYPE, job: dict, order_id: int, message_to_edit=None):
    """Mencetak dokumen tertentu dari riwayat berdasarkan nomor urutan (Fitur 2)."""
    user = update.effective_user
    user_id = user.id if user else 0
    username = user.username or (user.first_name if user else "User")
    cfg = get_config()
    target_printer = cfg.get("PRINTER_NAME") or get_default_printer_name()

    file_path = job.get("file_path", "")
    display_name = job.get("display_name") or job.get("file_name", "Dokumen")
    paper_size = job.get("paper_size", "A4")
    copies = job.get("copies", 1)
    doc_type = job.get("doc_type", "Dokumen")

    if not file_path or not os.path.isfile(file_path):
        err = f"⚠️ File fisik untuk #{order_id} (`{display_name}`) tidak ditemukan di server atau telah dibersihkan."
        if message_to_edit:
            await message_to_edit.edit_text(err, parse_mode="Markdown")
        else:
            await update.effective_message.reply_text(err, parse_mode="Markdown")
        return

    loading_text = (
        f"⏳ Sedang mencetak dokumen #{order_id} dari history:\n"
        f"📄 File: `{display_name}`\n"
        f"🖨️ Printer: *{target_printer}*\n"
        f"📐 Ukuran: *{paper_size}* ({copies} copy)..."
    )

    if message_to_edit:
        status_msg = message_to_edit
        await status_msg.edit_text(loading_text, parse_mode="Markdown")
    else:
        status_msg = await update.effective_message.reply_text(loading_text, parse_mode="Markdown")

    print_res = await asyncio.to_thread(
        print_document,
        file_path=file_path,
        printer_name=target_printer,
        paper_size_key=paper_size,
        copies=copies,
        doc_type=f"Cetak History #{order_id} - {doc_type}",
        user_id=user_id,
        username=username,
    )

    if print_res["success"]:
        await status_msg.edit_text(
            f"🖨️ *Dokumen #{order_id} Berhasil Dicetak!*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📄 File: `{display_name}`\n"
            f"🖨️ Printer: *{print_res['printer_name']}*\n"
            f"📐 Ukuran: *{paper_size}*\n"
            f"📋 Jumlah: *{copies} copy*",
            parse_mode="Markdown",
        )
        logger.info(f"User {user_id} berhasil mencetak file history #{order_id}: {display_name}")
    else:
        retry_kb = InlineKeyboardMarkup([
            [InlineKeyboardButton(f"🔁 Coba Cetak #{order_id} Lagi", callback_data=f"print_order:{order_id}")]
        ])
        err_msg = (
            f"❌ *GAGAL MENCETAK DOKUMEN #{order_id}!*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📄 File: `{display_name}`\n"
            f"🖨️ Printer: *{print_res['printer_name'] or target_printer}*\n"
            f"⚠️ *Penyebab*: {print_res['error_detail'] or print_res['message']}\n"
        )
        if print_res.get("solutions"):
            err_msg += "\n💡 *Langkah Perbaikan:*\n"
            for sol in print_res["solutions"]:
                err_msg += f"• {sol}\n"
        await status_msg.edit_text(err_msg, reply_markup=retry_kb, parse_mode="Markdown")


async def _show_clear_history_menu(message):
    """Menampilkan panduan dan tombol pilihan pembersihan riwayat."""
    all_history = history_service.get_all_history()
    total_items = len(all_history)
    if not all_history:
        await message.edit_text("ℹ️ Riwayat file sudah kosong. Tidak ada yang perlu dibersihkan.")
        return

    kb_rows = [
        [InlineKeyboardButton("🗑️ Hapus Nomor 1 (Paling Lama)", callback_data="clear_hist:1")],
    ]
    if total_items >= 5:
        kb_rows.append([InlineKeyboardButton("🗑️ Hapus 1-5", callback_data="clear_hist:1-5")])
    if total_items >= 10:
        kb_rows.append([InlineKeyboardButton("🗑️ Hapus 1-10", callback_data="clear_hist:1-10")])
    kb_rows.append([InlineKeyboardButton("⚠️ Hapus Seluruh Riwayat (All)", callback_data="clear_hist:all")])
    kb_rows.append([InlineKeyboardButton("🔙 Kembali ke Riwayat", callback_data="hist_page:1")])

    kb = InlineKeyboardMarkup(kb_rows)
    await message.edit_text(
        f"🗑️ *PEMBERSIHAN RIWAYAT FILE (CLEAR HISTORY)*\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"📊 Total tersimpan: *{total_items} dokumen*\n\n"
        f"Gunakan perintah teks `/clearhistory <urutan>`:\n"
        f"• `/clearhistory 1` → Hapus nomor urut 1\n"
        f"• `/clearhistory 1-10` → Hapus nomor urut 1 sampai 10\n"
        f"• `/clearhistory 1, 3, 5` → Hapus urutan 1, 3, dan 5\n"
        f"• `/clearhistory all` → Hapus semua riwayat & filenya\n\n"
        f"ℹ️ *Otomatis:* Riwayat & file > 7 hari otomatis dihapus sesuai urutan waktu.\n\n"
        f"Atau pilih tombol aksi cepat:",
        reply_markup=kb,
        parse_mode="Markdown",
    )


@auth_check
async def print_latest_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler /printlatest - Mencetak ulang dokumen terakhir tanpa upload ulang (Fitur 1)."""
    await _handle_reprint_latest(update, context)


@auth_check
async def file_history_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler /filehistory - Menampilkan daftar file dan kapan di-print, serta tombol cetak (Fitur 2)."""
    text, kb = build_file_history_view(page=1)
    await update.message.reply_text(text, reply_markup=kb, parse_mode="Markdown")


@auth_check
async def print_file_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler /printfile <nomor> - Mencetak file dokumen dari history berdasarkan nomor urutan (Fitur 2)."""
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text(
            "❓ Masukkan nomor urutan file yang ingin dicetak dari history.\n\n"
            "Contoh: `/printfile 1` atau `/printfile 5`\n"
            "Ketik `/filehistory` untuk melihat daftar nomor dokumen.",
            parse_mode="Markdown",
        )
        return

    order_id = int(context.args[0])
    job = history_service.get_job_by_order(order_id)
    if not job:
        await update.message.reply_text(
            f"⚠️ Dokumen dengan nomor #{order_id} tidak ditemukan di history.\n"
            "Ketik `/filehistory` untuk melihat daftar nomor yang tersedia.",
            parse_mode="Markdown",
        )
        return

    await _execute_history_job_print(update, context, job, order_id)


@auth_check
async def clear_history_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler /clearhistory [urutan] - Menghapus riwayat dan file fisiknya (Fitur 3)."""
    all_history = history_service.get_all_history()
    total_items = len(all_history)

    if not all_history:
        await update.message.reply_text("ℹ️ Riwayat file sudah kosong. Tidak ada yang perlu dibersihkan.")
        return

    if not context.args:
        # Tampilkan panduan dan tombol interaktif
        kb_rows = [
            [InlineKeyboardButton("🗑️ Hapus Nomor 1 (Paling Lama)", callback_data="clear_hist:1")],
        ]
        if total_items >= 5:
            kb_rows.append([InlineKeyboardButton("🗑️ Hapus 1-5", callback_data="clear_hist:1-5")])
        if total_items >= 10:
            kb_rows.append([InlineKeyboardButton("🗑️ Hapus 1-10", callback_data="clear_hist:1-10")])
        kb_rows.append([InlineKeyboardButton("⚠️ Hapus Seluruh Riwayat (All)", callback_data="clear_hist:all")])

        kb = InlineKeyboardMarkup(kb_rows)

        await update.message.reply_text(
            f"🗑️ *PEMBERSIHAN RIWAYAT FILE (CLEAR HISTORY)*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"📊 Total riwayat tersimpan: *{total_items} dokumen*\n\n"
            f"Anda dapat menghapus riwayat berdasarkan nomor urutan (order):\n\n"
            f"📌 *Contoh Penggunaan:*\n"
            f"• `/clearhistory 1` → Hapus nomor urut 1\n"
            f"• `/clearhistory 1-10` → Hapus urutan 1 sampai 10\n"
            f"• `/clearhistory 1, 3, 5` → Hapus nomor 1, 3, dan 5\n"
            f"• `/clearhistory all` → Hapus seluruh riwayat dan filenya\n\n"
            f"ℹ️ *Pembersihan Otomatis:* File dan riwayat yang berusia lebih dari 7 hari otomatis dihapus oleh sistem sesuai urutan waktu.\n\n"
            f"Atau pilih tombol aksi cepat di bawah:",
            reply_markup=kb,
            parse_mode="Markdown",
        )
        return

    arg_input = " ".join(context.args)
    orders = history_service.parse_order_input(arg_input, max_order=total_items)

    if not orders:
        await update.message.reply_text(
            f"⚠️ Nomor urutan tidak valid atau di luar jangkauan (1-{total_items}).\n"
            f"Contoh: `/clearhistory 1-5` atau `/clearhistory 1, 3`",
            parse_mode="Markdown",
        )
        return

    res = history_service.delete_history_by_orders(orders)
    file_list_str = "\n".join([f"• `{fname}`" for fname in res["deleted_files"][:15]])
    if len(res["deleted_files"]) > 15:
        file_list_str += f"\n• ...dan {len(res['deleted_files']) - 15} dokumen lainnya"

    await update.message.reply_text(
        f"🗑️ *Riwayat Berhasil Dihapus!*\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"Berhasil membersihkan: *{res['deleted_count']} dokumen*\n\n"
        f"📄 *File yang dihapus:*\n"
        f"{file_list_str}\n\n"
        f"📊 *Sisa riwayat aktif*: {res['remaining_count']} dokumen",
        parse_mode="Markdown",
    )
    logger.info(f"User {update.effective_user.id} menghapus {res['deleted_count']} entri riwayat ({arg_input})")


async def auto_history_cleanup_task(interval_seconds: int = 3600):
    """Background task untuk membersihkan riwayat & file > 7 hari secara berkala (Fitur 3)."""
    while True:
        try:
            res = history_service.cleanup_old_history(days=7)
            if res.get("deleted_count", 0) > 0:
                logger.info(f"Auto-cleanup berkala: {res['deleted_count']} file lama (> 7 hari) berhasil dihapus.")
        except Exception as e:
            logger.error(f"Error pada auto_history_cleanup_task: {e}")
        await asyncio.sleep(interval_seconds)


# ==============================================================
# FITUR LOGGING & MONITORING VIA TELEGRAM (/riwayat, /logerror, /exportlogs)
# ==============================================================

@auth_check
async def riwayat_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler /riwayat - Menampilkan 5 riwayat pencetakan terakhir."""
    limit = 5
    if context.args and context.args[0].isdigit():
        limit = min(20, max(1, int(context.args[0])))

    recent_prints = get_recent_logs("print", count=limit)

    if not recent_prints:
        await update.message.reply_text("📋 *Riwayat Pencetakan:*\nBelum ada riwayat cetak yang tercatat.", parse_mode="Markdown")
        return

    msg = f"📋 *RIWAYAT PENCETAKAN TERAKHIR ({len(recent_prints)} TERBARU)*\n━━━━━━━━━━━━━━━━━━━━━\n\n"
    for idx, line in enumerate(recent_prints, 1):
        # Format line: 2026-11-16 22:50:00 - [INFO] - [STATUS: SUCCESS] [User: John (ID: 123)] File: 'x' | ...
        badge = "🟢" if "STATUS: SUCCESS" in line else "🔴"
        # Ambil tanggal dan jam
        match_time = re.match(r"^(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})", line)
        time_str = match_time.group(1) if match_time else ""

        # Ekstrak detail pesan
        details = line.split(" - ", 2)[-1]
        msg += f"{badge} *#{idx}* `{time_str}`\n{details}\n\n"

    await update.message.reply_text(msg)


@auth_check
async def logerror_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler /logerror - Menampilkan riwayat error terakhir."""
    limit = 5
    if context.args and context.args[0].isdigit():
        limit = min(15, max(1, int(context.args[0])))

    recent_errors = get_recent_logs("error", count=limit)

    if not recent_errors:
        await update.message.reply_text("🟢 *Status Sistem Normal*\nTidak ada catatan error terbaru pada log.", parse_mode="Markdown")
        return

    msg = f"⚠️ *CATATAN ERROR SISTEM TERAKHIR ({len(recent_errors)} TERBARU)*\n━━━━━━━━━━━━━━━━━━━━━\n\n"
    for idx, line in enumerate(recent_errors, 1):
        msg += f"🔴 *#{idx}*\n`{line[:250]}`\n\n"

    await update.message.reply_text(msg, parse_mode="Markdown")


@auth_check
async def export_logs_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler /exportlogs - Mengirim file log (.log) ke chat Telegram."""
    log_files = get_all_log_paths()
    sent_count = 0

    status_msg = await update.message.reply_text("📦 Menyiapkan berkas log sistem...")

    for key, path in log_files.items():
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            try:
                with open(path, "rb") as f:
                    await update.message.reply_document(
                        document=f,
                        filename=os.path.basename(path),
                        caption=f"📁 Log: `{os.path.basename(path)}`",
                        parse_mode="Markdown",
                    )
                sent_count += 1
            except Exception as e:
                log_app_error("EXPORT_LOGS", f"Gagal kirim log {path}: {e}")

    await status_msg.delete()
    if sent_count == 0:
        await update.message.reply_text("ℹ️ Belum ada data log yang tersimpan di server.")


# ==============================================================
# LOGIKA PROSES CETAK STIKER PRODUKSI (EXISTING DILENGKAPI LOGGING)
# ==============================================================

async def _process_print_to_printer(update: Update, num_sheets: int, custom_date=None):
    """Proses pembuatan PDF stiker dan langsung mengirimkan perintah cetak ke mesin printer."""
    cfg = get_config()
    user = update.effective_user
    user_id = user.id if user else 0
    username = user.username or (user.first_name if user else "User")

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
        f"⏳ Sedang memproses stiker ke printer{stage_note}...\n"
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

        # 2. Kirim langsung ke Printer via printer_service (non-blocking + spooler polling)
        print_res = await asyncio.to_thread(
            print_pdf_f4,
            pdf_path=output_path,
            printer_name=target_printer,
            user_id=user_id,
            username=username,
            copies=num_sheets,
        )

        await status_msg.delete()

        # 3. Simpan ke sistem riwayat (history service)
        history_service.add_history_job(
            file_path=output_path,
            display_name=f"Stiker Produksi ({num_sheets} lembar)",
            paper_size="F4",
            copies=num_sheets,
            doc_type=f"Stiker Tanggal Produksi ({num_sheets} lembar)",
            printer_name=print_res.get("printer_name") or target_printer,
            status="SUCCESS" if print_res["success"] else "FAILED",
            user_id=user_id,
            username=username,
            error_detail=print_res.get("error_detail"),
        )

        # 4. Laporkan hasil cetak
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
            logger.info(f"User {user_id} mencetak {num_sheets} lembar stiker ke {target_printer}")

        else:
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

            err_msg += "\n💡 _Setelah memeriksa printer, Anda dapat mencetak ulang stiker ini dengan menekan tombol di bawah atau ketik `/printlatest`._"

            retry_kb = InlineKeyboardMarkup([
                [InlineKeyboardButton("🔁 Cetak Ulang Dokumen Terakhir", callback_data="reprint:latest")]
            ])

            await update.message.reply_text(err_msg, reply_markup=retry_kb, parse_mode="Markdown")
            logger.error(f"Gagal print stiker: {print_res['error_detail']}")

        # 4. Hapus file PDF jika konfigurasi auto-delete aktif
        if cfg.get("AUTO_DELETE_PDF", False) and print_res["success"]:
            try:
                os.remove(output_path)
            except OSError:
                pass

    except Exception as e:
        log_app_error("PROCESS_STICKER_PRINT", f"Error proses stiker print: {e}", user_id=user_id, exc_info=True)
        await status_msg.edit_text(
            f"❌ Terjadi kesalahan saat memproses cetakan stiker.\nError: `{str(e)}`",
            parse_mode="Markdown",
        )


async def _process_send_pdf(update: Update, num_sheets: int, custom_date=None):
    """Proses pembuatan PDF dan mengirimkan dokumen ke chat Telegram (/unduh)."""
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
        log_app_error("UNDUH_PDF", f"Error send pdf: {e}", user_id=update.effective_user.id, exc_info=True)
        await status_msg.edit_text(f"❌ Gagal membuat PDF: `{str(e)}`")


# ==============================================================
# GLOBAL EXCEPTION HANDLER
# ==============================================================
async def global_error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    """Global error handler untuk menangkap dan mencatat semua exception tak tertangani."""
    user_id = None
    if isinstance(update, Update) and update.effective_user:
        user_id = update.effective_user.id

    error_msg = f"Unhandled Telegram Error: {context.error}"
    logger.error(error_msg, exc_info=context.error)
    log_app_error("TELEGRAM_SYSTEM", error_msg, user_id=user_id, exc_info=context.error)

    if isinstance(update, Update) and update.effective_message:
        try:
            await update.effective_message.reply_text(
                "❌ Terjadi kesalahan pada sistem bot. Error telah dicatat ke log aplikasi.",
                parse_mode="Markdown",
            )
        except Exception:
            pass


async def post_init(application: Application):
    """Mendaftarkan menu bantuan command di antarmuka Telegram & background tasks."""
    commands = [
        BotCommand("start", "Menu utama & status"),
        BotCommand("help", "Panduan lengkap penggunaan"),
        BotCommand("printlatest", "Cetak ulang dokumen terakhir tanpa upload"),
        BotCommand("filehistory", "Daftar riwayat file & cetak dari history"),
        BotCommand("printfile", "Cetak file dari history (contoh: /printfile 1)"),
        BotCommand("clearhistory", "Hapus riwayat file (contoh: /clearhistory 1-10)"),
        BotCommand("cetak", "Cetak stiker produksi (contoh: /cetak 5)"),
        BotCommand("cetakfile", "Panduan cetak file dokumen & gambar lain"),
        BotCommand("convert", "Konversi dokumen/gambar ke format PDF"),
        BotCommand("unduh", "Unduh PDF stiker atau konversi file"),
        BotCommand("riwayat", "Riwayat log pencetakan teknis"),
        BotCommand("logerror", "Riwayat error aplikasi"),
        BotCommand("exportlogs", "Unduh file log aplikasi (.log)"),
        BotCommand("info", "Info status printer & tanggal"),
        BotCommand("settanggal", "Kunci tanggal produksi sementara"),
        BotCommand("resettanggal", "Reset ke tanggal otomatis"),
    ]
    await application.bot.set_my_commands(commands)

    # Inisialisasi storage history & migrasi riwayat lama
    try:
        history_service.init_history_service()
    except Exception as e:
        logger.error(f"Gagal inisialisasi history_service: {e}")

    # Jalankan background periodic task auto-cleanup riwayat > 7 hari
    application.create_task(auto_history_cleanup_task(interval_seconds=3600))


def main():
    """Menjalankan Telegram Bot."""
    cfg = get_config()
    token = cfg.get("TELEGRAM_BOT_TOKEN")
    target_printer = cfg.get("PRINTER_NAME") or get_default_printer_name()
    diag = get_printer_diagnostics(target_printer)

    print("=" * 65)
    print("🤖 Bot Stiker & Otomasi Cetak Dokumen (Direct Windows Printer)")
    print(f"🏢 STAGE AKTIF: {cfg['ENV'].upper()}")
    print(f"🖨️  PRINTER DEFAULT: {target_printer}")
    if diag["is_ready"]:
        print(f"⚡ STATUS PRINTER: 🟢 Siap Mencetak (Online)")
    else:
        print(f"⚡ STATUS PRINTER: 🔴 PERINGATAN ({'; '.join(diag['issues'])})")
    print(f"📄 UKURAN DOKUMEN: F4, A4, Letter, Legal, A3, A5 (Dinamis)")
    print(f"📁 Output Folder: {cfg['OUTPUT_DIR']}")
    print(f"📁 Logs Folder: {cfg['LOG_DIR']}")
    print(f"📁 Temp Upload: {cfg['TEMP_UPLOAD_DIR']}")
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

    # Daftarkan error handler global
    app.add_error_handler(global_error_handler)

    # Command handlers
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("info", info_command))
    app.add_handler(CommandHandler("cetak", cetak_command))
    app.add_handler(CommandHandler("cetakfile", cetak_file_guide_command))
    app.add_handler(CommandHandler(["convert", "pdf"], convert_command))
    app.add_handler(CommandHandler(["unduh", "download"], unduh_command))
    app.add_handler(CommandHandler("settanggal", set_tanggal_command))
    app.add_handler(CommandHandler("resettanggal", reset_tanggal_command))
    app.add_handler(CommandHandler("riwayat", riwayat_command))
    app.add_handler(CommandHandler("logerror", logerror_command))
    app.add_handler(CommandHandler("exportlogs", export_logs_command))

    # Fitur Baru: Print Latest, File History, Print dari History, & Clear History
    app.add_handler(CommandHandler(["printlatest", "reprint", "cetakterakhir"], print_latest_command))
    app.add_handler(CommandHandler(["filehistory", "history"], file_history_command))
    app.add_handler(CommandHandler("printfile", print_file_command))
    app.add_handler(CommandHandler(["clearhistory", "hapushistory"], clear_history_command))

    # Callback Query Handler untuk tombol pilihan ukuran kertas & copies
    app.add_handler(CallbackQueryHandler(handle_callback_query))

    # File & Photo Handlers (untuk cetak dokumen selain tanggal produksi)
    app.add_handler(MessageHandler(filters.Document.ALL | filters.PHOTO, handle_document_or_photo))

    # Handler angka langsung (misal kirim '5')
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_number))

    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
