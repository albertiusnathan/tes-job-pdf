"""
Printer Service - Integrasi Cetak Otomatis Windows (win32print)
Menangani pengiriman file PDF langsung ke Default Printer dengan ukuran kertas F4.
Dilengkapi pengecekan status printer & diagnostik kegagalan (kertas habis, tinta habis, offline, dll).
"""

import os
import time
import logging
import win32print
import win32api
import win32con

logger = logging.getLogger("PrinterService")

# ==============================================================
# KAMUS STATUS PRINTER & KODE ERROR (win32print)
# ==============================================================
PRINTER_STATUS_MAP = {
    win32print.PRINTER_STATUS_PAUSED: (
        "Printer sedang di-pause",
        "Buka menu Devices and Printers di Windows lalu Resume antrean printer."
    ),
    win32print.PRINTER_STATUS_ERROR: (
        "Printer mengalami error perangkat keras/sistem",
        "Restart printer dan periksa lampu indikator pada printer."
    ),
    win32print.PRINTER_STATUS_PAPER_JAM: (
        "Kertas macet (Paper Jam) di dalam printer!",
        "Matikan printer, buka penutup, dan tarik kertas yang macet secara perlahan."
    ),
    win32print.PRINTER_STATUS_PAPER_OUT: (
        "Kertas di tray printer habis (Paper Out)!",
        "Masukkan kertas F4 (Folio) ke dalam tray printer."
    ),
    win32print.PRINTER_STATUS_MANUAL_FEED: (
        "Printer menunggu pengisian kertas manual",
        "Masukkan kertas F4 ke feeder manual printer."
    ),
    win32print.PRINTER_STATUS_PAPER_PROBLEM: (
        "Masalah pada penarikan kertas",
        "Ratakan tumpukan kertas F4 dan pastikan pemandu kertas terpasang pas."
    ),
    win32print.PRINTER_STATUS_OFFLINE: (
        "Printer OFFLINE (mati atau kabel USB terlepas)!",
        "Pastikan kabel USB terhubung ke komputer dan tombol power printer menyala."
    ),
    win32print.PRINTER_STATUS_OUTPUT_BIN_FULL: (
        "Tray penampung hasil cetak penuh",
        "Ambil kertas hasil cetak dari tray depan printer."
    ),
    win32print.PRINTER_STATUS_NOT_AVAILABLE: (
        "Printer tidak merespons atau tidak tersedia",
        "Periksa sambungan kabel USB printer ke komputer."
    ),
    win32print.PRINTER_STATUS_TONER_LOW: (
        "Tinta printer menipis (Ink/Toner Low)!",
        "Periksa tabung tinta dan siapkan isi ulang."
    ),
    win32print.PRINTER_STATUS_NO_TONER: (
        "Tinta printer habis (Ink/Toner Empty)!",
        "Isi ulang tabung tinta printer sebelum melanjutkan pencetakan."
    ),
    win32print.PRINTER_STATUS_DOOR_OPEN: (
        "Pintu / Cover printer masih terbuka!",
        "Tutup penutup scanner atau cover depan printer dengan rapat."
    ),
    win32print.PRINTER_STATUS_USER_INTERVENTION: (
        "Printer memerlukan tindakan fisik pengguna (User Intervention)!",
        "Periksa lampu merah/indikator tombol pada printer EPSON L360."
    ),
    win32print.PRINTER_STATUS_OUT_OF_MEMORY: (
        "Memori buffer printer penuh",
        "Restart printer dan komputer."
    ),
}

JOB_STATUS_MAP = {
    win32print.JOB_STATUS_PAUSED: "Pekerjaan cetak dijeda (Paused)",
    win32print.JOB_STATUS_ERROR: "Terjadi kesalahan pada job pencetakan",
    win32print.JOB_STATUS_OFFLINE: "Printer terputus (Offline) saat proses mencetak",
    win32print.JOB_STATUS_PAPEROUT: "Kertas printer habis saat sedang mencetak!",
    win32print.JOB_STATUS_BLOCKED_DEVQ: "Antrean terblokir oleh kendala pada perangkat printer",
    win32print.JOB_STATUS_USER_INTERVENTION: "Printer meminta tindakan fisik (cek kertas / tinta / cover)",
}


def get_default_printer_name() -> str:
    """Mengambil nama printer default Windows."""
    try:
        return win32print.GetDefaultPrinter()
    except Exception as e:
        logger.error(f"Gagal mendeteksi default printer: {e}")
        return ""


def get_printer_diagnostics(printer_name: str) -> dict:
    """
    Memeriksa kondisi fisik dan status antrean printer secara mendalam.
    Mengembalikan dict berisi status, daftar kendala, dan rekomendasi solusi.
    """
    issues = []
    solutions = []
    raw_status = 0
    job_count = 0

    try:
        hPrinter = win32print.OpenPrinter(printer_name)
    except Exception as e:
        return {
            "is_ready": False,
            "status_code": -1,
            "issues": [f"Tidak dapat mengakses printer '{printer_name}': {str(e)}"],
            "solutions": ["Pastikan driver printer terinstall dan printer terhubung ke komputer."],
            "job_count": 0,
        }

    try:
        info = win32print.GetPrinter(hPrinter, 2)
        raw_status = info["Status"]
        job_count = info["cJobs"]

        # 1. Periksa bit flags status printer
        for flag, (desc, sol) in PRINTER_STATUS_MAP.items():
            if raw_status & flag:
                issues.append(desc)
                solutions.append(sol)

        # 2. Periksa status pekerjaan di antrean printer
        jobs = win32print.EnumJobs(hPrinter, 0, -1, 2)
        for job in jobs:
            j_status = job.get("Status", 0)
            p_status_msg = job.get("pStatus", "").strip()

            if p_status_msg:
                issues.append(f"Antrean Job #{job['JobId']}: {p_status_msg}")

            for j_flag, j_desc in JOB_STATUS_MAP.items():
                if j_status & j_flag:
                    if j_desc not in issues:
                        issues.append(j_desc)

    except Exception as e:
        issues.append(f"Gagal membaca status printer: {str(e)}")
    finally:
        win32print.ClosePrinter(hPrinter)

    is_ready = len(issues) == 0
    return {
        "is_ready": is_ready,
        "status_code": raw_status,
        "issues": issues,
        "solutions": list(dict.fromkeys(solutions)),  # Unik tanpa duplikat
        "job_count": job_count,
    }


def set_printer_f4_devmode(printer_name: str):
    """
    Mengatur konfigurasi DevMode printer ke ukuran kertas F4 (Folio 215.9 x 330.2 mm).
    """
    try:
        hPrinter = win32print.OpenPrinter(printer_name)
        info = win32print.GetPrinter(hPrinter, 2)
        devmode = info.get("pDevMode")

        if devmode:
            # Atur ke DMPAPER_FOLIO (14 = 8.5 x 13 in = 215.9 x 330.2 mm = F4)
            devmode.PaperSize = win32con.DMPAPER_FOLIO
            devmode.PaperWidth = 2159   # 215.9 mm (dalam persepuluh milimeter)
            devmode.PaperLength = 3302  # 330.2 mm (dalam persepuluh milimeter)
            devmode.Fields |= (
                win32con.DM_PAPERSIZE
                | win32con.DM_PAPERWIDTH
                | win32con.DM_PAPERLENGTH
            )
            # Update DocumentProperties di memori
            win32print.DocumentProperties(
                0, hPrinter, printer_name, devmode, devmode,
                win32con.DM_IN_BUFFER | win32con.DM_OUT_BUFFER
            )
            logger.info(f"DevMode F4 diaplikasikan pada printer '{printer_name}'")
        win32print.ClosePrinter(hPrinter)
    except Exception as e:
        logger.warning(f"Catatan penyesuaian DevMode F4 (opsional): {e}")


def print_pdf_f4(pdf_path: str, printer_name: str = None) -> dict:
    """
    Mencetak file PDF secara langsung ke printer default dengan ukuran F4.

    Args:
        pdf_path: Path absolut file PDF yang akan dicetak.
        printer_name: Nama printer tujuan. Jika None, otomatis menggunakan default printer.

    Returns:
        dict dengan informasi status, error (jika ada), dan solusi.
    """
    if not os.path.exists(pdf_path):
        return {
            "success": False,
            "printer_name": "",
            "paper_size": "F4 (Folio)",
            "message": "File PDF tidak ditemukan.",
            "error_detail": f"Path '{pdf_path}' tidak ada di sistem.",
            "solutions": [],
        }

    # 1. Tentukan Printer Tujuan (Default Printer)
    target_printer = printer_name or get_default_printer_name()
    if not target_printer:
        return {
            "success": False,
            "printer_name": "",
            "paper_size": "F4 (Folio)",
            "message": "Tidak ada printer default yang terdeteksi di Windows.",
            "error_detail": "Windows tidak memiliki Default Printer.",
            "solutions": ["Buka menu Windows Settings -> Printers & Scanners, lalu tentukan Default Printer."],
        }

    # 2. Pengecekan Awal Status Printer (Pre-print check)
    diag_before = get_printer_diagnostics(target_printer)
    if not diag_before["is_ready"]:
        error_msg = "; ".join(diag_before["issues"])
        return {
            "success": False,
            "printer_name": target_printer,
            "paper_size": "F4 (Folio)",
            "message": f"Printer '{target_printer}' tidak siap mencetak.",
            "error_detail": error_msg,
            "solutions": diag_before["solutions"],
        }

    # 3. Terapkan Pengaturan Kertas F4 pada Printer
    set_printer_f4_devmode(target_printer)

    # 4. Eksekusi Pencetakan ke Windows Spooler
    abs_path = os.path.abspath(pdf_path)
    try:
        # Gunakan ShellExecute "printto" untuk mencetak langsung ke printer yang dituju
        ret = win32api.ShellExecute(
            0,
            "printto",
            abs_path,
            f'"{target_printer}"',
            ".",
            0  # SW_HIDE
        )
        # Jika nilai kembalian > 32 berarti pemanggilan API Windows berhasil dieksekusi
        if ret <= 32:
            return {
                "success": False,
                "printer_name": target_printer,
                "paper_size": "F4 (Folio)",
                "message": f"Gagal mengeksekusi print command (Error Code: {ret}).",
                "error_detail": "Sistem Windows gagal meneruskan file ke aplikasi pencetak.",
                "solutions": ["Pastikan ada pembaca PDF bawaan Windows atau coba print manual sekali."],
            }
    except Exception as e:
        return {
            "success": False,
            "printer_name": target_printer,
            "paper_size": "F4 (Folio)",
            "message": "Terjadi error saat mengirim file ke spooler printer.",
            "error_detail": str(e),
            "solutions": ["Periksa apakah antrean printer sedang terblokir."],
        }

    # 5. Monitoring Antrean Cetak & Deteksi Kegagalan Seketika (Post-print check)
    time.sleep(2.0)  # Beri waktu spooler memproses job
    diag_after = get_printer_diagnostics(target_printer)

    if not diag_after["is_ready"]:
        error_msg = "; ".join(diag_after["issues"])
        return {
            "success": False,
            "printer_name": target_printer,
            "paper_size": "F4 (Folio)",
            "message": f"Job terkirim tetapi printer mengalami kendala: {error_msg}",
            "error_detail": error_msg,
            "solutions": diag_after["solutions"],
        }

    # Berhasil terkirim dan diterima antrean printer
    return {
        "success": True,
        "printer_name": target_printer,
        "paper_size": "F4 (Folio 215.9 x 330.2 mm)",
        "message": f"File berhasil dikirim ke printer '{target_printer}'.",
        "error_detail": None,
        "solutions": [],
    }
