"""
Logging Service - Manajemen History & Logging Aplikasi
Mencatat:
1. History Input Telegram (perintah, teks, tombol, file upload)
2. History File yang Dicetak (nama file, tipe dokumen, ukuran kertas, printer, status keberhasilan)
3. History Error Aplikasi (modul, error message, stack trace)
"""

import os
import sys
import logging
from logging.handlers import RotatingFileHandler
from datetime import datetime
from config import BASE_DIR

# Direktori khusus log
LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)

# Path file log
TELEGRAM_LOG_PATH = os.path.join(LOG_DIR, "telegram_inputs.log")
PRINT_LOG_PATH = os.path.join(LOG_DIR, "print_history.log")
ERROR_LOG_PATH = os.path.join(LOG_DIR, "app_errors.log")
APP_LOG_PATH = os.path.join(LOG_DIR, "app.log")

# Maksimum ukuran file log sebelum rotasi (5 MB), simpan hingga 5 backup
MAX_LOG_BYTES = 5 * 1024 * 1024
BACKUP_COUNT = 5


def _create_rotating_logger(name: str, file_path: str, level=logging.INFO) -> logging.Logger:
    """Helper untuk membuat dedicated logger dengan RotatingFileHandler ber-encoding UTF-8."""
    lgr = logging.getLogger(name)
    lgr.setLevel(level)
    lgr.propagate = False  # Jangan duplikasi ke root logger console

    # Hindari duplikasi handler jika fungsi dipanggil ulang
    if not lgr.handlers:
        handler = RotatingFileHandler(
            file_path,
            maxBytes=MAX_LOG_BYTES,
            backupCount=BACKUP_COUNT,
            encoding="utf-8",
        )
        formatter = logging.Formatter(
            "%(asctime)s - [%(levelname)s] - %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        handler.setFormatter(formatter)
        lgr.addHandler(handler)

    return lgr


# Inisialisasi dedicated loggers
_tg_logger = _create_rotating_logger("TelegramInputs", TELEGRAM_LOG_PATH)
_print_logger = _create_rotating_logger("PrintHistory", PRINT_LOG_PATH)
_error_logger = _create_rotating_logger("AppErrors", ERROR_LOG_PATH, level=logging.WARNING)
_app_logger = _create_rotating_logger("AppGeneral", APP_LOG_PATH, level=logging.DEBUG)


def log_telegram_input(
    user_id: int,
    username: str = "",
    full_name: str = "",
    input_type: str = "MESSAGE",
    content: str = "",
    status: str = "RECEIVED",
    extra: str = None,
):
    """
    Mencatat setiap interaksi / input yang masuk dari Telegram.

    Args:
        user_id: ID Telegram pengguna
        username: Username Telegram (@user)
        full_name: Nama lengkap / first_name user
        input_type: Jenis input (COMMAND, TEXT, DOCUMENT, PHOTO, CALLBACK)
        content: Isi pesan, nama file, atau argumen perintah
        status: Status eksekusi (RECEIVED, SUCCESS, FAILED, UNAUTHORIZED, INVALID)
        extra: Keterangan tambahan opsional
    """
    user_info = f"ID: {user_id}"
    if username:
        user_info += f" | @{username}"
    if full_name:
        user_info += f" ({full_name})"

    msg = f"[USER: {user_info}] [TYPE: {input_type.upper()}] [STATUS: {status}] Content: {content}"
    if extra:
        msg += f" | Info: {extra}"

    _tg_logger.info(msg)


def log_print_job(
    user_id: int,
    username: str,
    file_name: str,
    file_path: str,
    doc_type: str,
    paper_size: str,
    copies: int,
    printer_name: str,
    success: bool,
    error_detail: str = None,
):
    """
    Mencatat riwayat setiap file yang dicetak ke printer.

    Args:
        user_id: ID Telegram pemohon cetak
        username: Nama / username pemohon
        file_name: Nama file yang dicetak
        file_path: Path absolut file di komputer
        doc_type: Jenis dokumen ('Stiker Tanggal Produksi', 'File Dokumen PDF', 'Gambar', dll)
        paper_size: Ukuran kertas ('F4 (Folio)', 'A4', 'Letter', 'Legal', dll)
        copies: Jumlah lembar / eksemplar
        printer_name: Nama printer tujuan
        success: True jika berhasil terkirim ke spooler printer, False jika gagal
        error_detail: Keterangan error fisik/sistem jika gagal
    """
    status_str = "SUCCESS" if success else "FAILED"
    msg = (
        f"[STATUS: {status_str}] "
        f"[User: {username} (ID: {user_id})] "
        f"File: '{file_name}' | "
        f"Tipe: {doc_type} | "
        f"Ukuran: {paper_size} | "
        f"Copies: {copies} lembar | "
        f"Printer: '{printer_name}'"
    )
    if error_detail:
        msg += f" | Detail: {error_detail}"

    if success:
        _print_logger.info(msg)
    else:
        _print_logger.warning(msg)


def log_app_error(
    module_name: str,
    error_message: str,
    user_id: int = None,
    exc_info=None,
):
    """
    Mencatat error dan exception yang terjadi pada aplikasi.

    Args:
        module_name: Nama modul / komponen asal error (BOT, PRINTER, PDF_GEN, DOC_SERVICE)
        error_message: Pesan error ringkas
        user_id: ID Telegram user jika error dipicu oleh request pengguna
        exc_info: sys.exc_info() atau Exception object untuk mencatat stack trace
    """
    user_str = f" [User: {user_id}]" if user_id else ""
    msg = f"[MODUL: {module_name}]{user_str} {error_message}"
    _error_logger.error(msg, exc_info=exc_info)


def get_recent_logs(log_type: str = "print", count: int = 5) -> list[str]:
    """
    Membaca N baris riwayat log terakhir untuk ditampilkan ke user / admin via bot.

    Args:
        log_type: 'print', 'telegram', 'error', atau 'app'
        count: Jumlah baris terakhir yang ingin diambil

    Returns:
        List string baris log terakhir (terbaru di awal)
    """
    path_map = {
        "print": PRINT_LOG_PATH,
        "telegram": TELEGRAM_LOG_PATH,
        "error": ERROR_LOG_PATH,
        "app": APP_LOG_PATH,
    }

    target_path = path_map.get(log_type.lower(), PRINT_LOG_PATH)
    if not os.path.isfile(target_path):
        return []

    try:
        with open(target_path, "r", encoding="utf-8", errors="replace") as f:
            lines = [line.strip() for line in f if line.strip()]
            return lines[-count:][::-1]  # Urutkan dari yang terbaru
    except Exception as e:
        log_app_error("LOGGER_SERVICE", f"Gagal membaca file log {target_path}: {e}")
        return []


def get_all_log_paths() -> dict:
    """Mengembalikan dict path file log yang tersedia untuk diunduh / diekspor."""
    return {
        "telegram_inputs": TELEGRAM_LOG_PATH,
        "print_history": PRINT_LOG_PATH,
        "app_errors": ERROR_LOG_PATH,
        "app_general": APP_LOG_PATH,
    }
