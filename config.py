"""
Konfigurasi Aplikasi - Stiker Tanggal Produksi

Mendukung stage 'testing' (debugging) dan 'production'.
Toggle environment menggunakan BOOLEAN (True/False) untuk meminimalisir typo.
Data sensitif & kredensial disimpan terpisah pada folder credentials/.env
"""

import os
from datetime import datetime, date

# ==============================================================
# 1. TOGGLE ENVIRONMENT (BOOLEAN)
# --------------------------------------------------------------
# True  = PRODUCTION (Operasional resmi)
# False = TESTING    (Debugging / Pengembangan)
# ==============================================================
IS_PRODUCTION = False  # Ubah ke True untuk Production, False untuk Testing

# ==============================================================
# 2. FITUR HARDCODE TANGGAL PRODUKSI (MANUAL OVERRIDE)
# --------------------------------------------------------------
# Toggle Manual / Otomatis (Boolean):
# True  = Menggunakan tanggal manual dari MANUAL_PRODUCTION_DATE & MANUAL_EXPIRED_DATE
# False = Otomatis menggunakan tanggal real-time (hari ini & +1 tahun ke depan)
# ==============================================================
IsDateOverride = False  # Ubah ke False jika ingin otomatis real-time

# Nilai hardcode yang telah Anda atur (dipertahankan):
# Catatan: Nilai di bawah hanya digunakan jika IsDateOverride bernilai True.
MANUAL_PRODUCTION_DATE = "2026-12-25"
MANUAL_EXPIRED_DATE = "2027-12-26"

# ==============================================================
# 2B. KONFIGURASI PRINTER (win32print)
# --------------------------------------------------------------
# Nama printer yang digunakan untuk mencetak langsung.
# Set None untuk otomatis menggunakan Default Printer Windows.
# Contoh: None atau "EPSON L360 Series"
# ==============================================================
PRINTER_NAME = None

# Path ke SumatraPDF.exe untuk pencetakan PDF yang lebih cepat & stabil.
# Set None untuk auto-detect di lokasi instalasi standar Windows / PATH.
# Contoh: r"C:\Program Files\SumatraPDF\SumatraPDF.exe"
SUMATRAPDF_PATH = None

# Timeout & interval monitoring antrean printer (spooler) dalam detik
PRINT_LOCK_TIMEOUT = 30       # Maksimal waktu tunggu antrean jika ada job lain sedang berjalan
PRINT_JOB_TIMEOUT = 120       # Maksimal waktu tunggu spooler menyelesaikan pencetakan
PRINT_POLL_INTERVAL = 2.0     # Interval pengecekan status job di spooler (detik)

# ==============================================================
# 3. LOADER DATA KREDENSIAL & SENSITIF (.env)
# ==============================================================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(BASE_DIR, "logs")
TEMP_UPLOAD_DIR = os.path.join(BASE_DIR, "output", "uploads")
HISTORY_DIR = os.path.join(BASE_DIR, "output", "history")
HISTORY_RETENTION_DAYS = 7

def _load_env_file(filepath: str) -> dict:
    """Membaca file format .env secara manual tanpa dependensi eksternal."""
    env_vars = {}
    if not os.path.isfile(filepath):
        return env_vars
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" in line:
                    key, val = line.split("=", 1)
                    key = key.strip()
                    val = val.strip().strip("\"'")
                    env_vars[key] = val
    except Exception as e:
        print(f"⚠️ Gagal membaca {filepath}: {e}")
    return env_vars

# Prioritas pencarian file kredensial:
# 1. credentials/.env (folder terpisah)
# 2. .env (root workspace)
_CREDENTIALS_PATHS = [
    os.path.join(BASE_DIR, "credentials", ".env"),
    os.path.join(BASE_DIR, ".env"),
]

_SECRETS = {}
for p in _CREDENTIALS_PATHS:
    if os.path.exists(p):
        _SECRETS.update(_load_env_file(p))
        break

def get_secret(key: str, default: str = "") -> str:
    """Mengambil nilai credential dari environment OS atau file .env."""
    return os.getenv(key, _SECRETS.get(key, default))

# ==============================================================
# 4. KONFIGURASI PER STAGE (TESTING VS PRODUCTION)
# ==============================================================
ENV_CONFIGS = {
    # ----------------------------------------------------------
    # STAGE: TESTING (IS_PRODUCTION = False)
    # ----------------------------------------------------------
    "testing": {
        # Bot token dibaca dari TEST_BOT_TOKEN di credentials/.env
        "TELEGRAM_BOT_TOKEN": get_secret("TEST_BOT_TOKEN", "YOUR_TEST_BOT_TOKEN_HERE"),
        
        # Direktori output PDF testing
        "OUTPUT_DIR": os.path.join(BASE_DIR, "output", "testing"),
        
        # File PDF dipertahankan agar bisa diinspeksi saat debugging
        "AUTO_DELETE_PDF": False,
        
        # Mode debug: log lebih rinci
        "DEBUG": True,
        
        # Bypass auth untuk kemudahan testing jika diinginkan
        "BYPASS_AUTH": False,
        
        # Timezone default
        "TIMEZONE": "Asia/Makassar",
    },
    
    # ----------------------------------------------------------
    # STAGE: PRODUCTION (IS_PRODUCTION = True)
    # ----------------------------------------------------------
    "production": {
        # Bot token dibaca dari PROD_BOT_TOKEN di credentials/.env
        "TELEGRAM_BOT_TOKEN": get_secret("PROD_BOT_TOKEN", "YOUR_PROD_BOT_TOKEN_HERE"),
        
        # Direktori output PDF production
        "OUTPUT_DIR": os.path.join(BASE_DIR, "output"),
        
        # File PDF otomatis dibersihkan setelah terkirim
        "AUTO_DELETE_PDF": True,
        
        # Mode non-debug
        "DEBUG": False,
        
        # Wajib verifikasi akun terdaftar
        "BYPASS_AUTH": False,
        
        # Timezone default
        "TIMEZONE": "Asia/Makassar",
    },
}

# ==============================================================
# 5. GETTER CONFIG AKTIF
# ==============================================================
def get_config() -> dict:
    """Mengambil konfigurasi aktif berdasarkan boolean IS_PRODUCTION."""
    env = "production" if bool(IS_PRODUCTION) else "testing"
    
    cfg = ENV_CONFIGS[env].copy()
    cfg["ENV"] = env
    cfg["IS_PRODUCTION"] = bool(IS_PRODUCTION)
    cfg["IsDateOverride"] = bool(IsDateOverride)
    cfg["PRINTER_NAME"] = PRINTER_NAME
    cfg["MANUAL_PRODUCTION_DATE"] = MANUAL_PRODUCTION_DATE
    cfg["MANUAL_EXPIRED_DATE"] = MANUAL_EXPIRED_DATE
    cfg["AUTHORIZED_USER_IDS"] = get_secret("AUTHORIZED_USER_IDS", "")
    cfg["LOG_DIR"] = LOG_DIR
    cfg["TEMP_UPLOAD_DIR"] = TEMP_UPLOAD_DIR
    cfg["HISTORY_DIR"] = HISTORY_DIR
    cfg["HISTORY_RETENTION_DAYS"] = HISTORY_RETENTION_DAYS
    
    # Pastikan direktori output dan log ada
    os.makedirs(cfg["OUTPUT_DIR"], exist_ok=True)
    os.makedirs(LOG_DIR, exist_ok=True)
    os.makedirs(TEMP_UPLOAD_DIR, exist_ok=True)
    os.makedirs(HISTORY_DIR, exist_ok=True)
    return cfg


def parse_date_str(date_input) -> datetime:
    """Helper untuk parsing format tanggal string ke datetime."""
    if date_input is None:
        return None
    if isinstance(date_input, datetime):
        return date_input
    if isinstance(date_input, date):
        return datetime.combine(date_input, datetime.min.time())
    
    date_str = str(date_input).strip()
    formats = [
        "%d-%m-%Y", "%Y-%m-%d",
        "%d/%m/%Y", "%Y/%m/%d",
        "%d %b %Y", "%d %B %Y",
    ]
    for fmt in formats:
        try:
            return datetime.strptime(date_str, fmt)
        except ValueError:
            continue
    raise ValueError(f"Format tanggal tidak dikenali: '{date_str}'. Gunakan format DD-MM-YYYY atau YYYY-MM-DD.")
