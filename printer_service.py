"""
Printer Service - Integrasi Cetak Otomatis Windows (win32print)
Menangani pengiriman file PDF langsung ke Default Printer dengan dukungan berbagai ukuran kertas
(F4, A4, Letter, Legal, A3, A5, Custom).
Dilengkapi:
- Pengecekan status printer & diagnostik kegagalan fisik (kertas habis, tinta habis, offline, dll).
- Konfigurasi DevMode Windows per ukuran dokumen dan jumlah copy.
- Integrasi otomatis dengan Logging Service untuk mencatat riwayat print & error.
"""

import os
import time
import logging
import win32print
import win32api
import win32con

from logger_service import log_print_job, log_app_error
from document_service import get_paper_spec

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
        "Masukkan kertas ke dalam tray printer sesuai ukuran yang diminta."
    ),
    win32print.PRINTER_STATUS_MANUAL_FEED: (
        "Printer menunggu pengisian kertas manual",
        "Masukkan kertas ke feeder manual printer."
    ),
    win32print.PRINTER_STATUS_PAPER_PROBLEM: (
        "Masalah pada penarikan kertas",
        "Ratakan tumpukan kertas dan pastikan pemandu kertas terpasang pas."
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
        "Periksa lampu merah/indikator tombol pada printer."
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
        log_app_error("PRINTER_SERVICE", f"Gagal mendeteksi default printer: {e}")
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
        err = f"Tidak dapat mengakses printer '{printer_name}': {str(e)}"
        log_app_error("PRINTER_SERVICE", err)
        return {
            "is_ready": False,
            "status_code": -1,
            "issues": [err],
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
            p_status = job.get("pStatus")
            p_status_msg = p_status.strip() if isinstance(p_status, str) else ""

            if p_status_msg:
                issues.append(f"Antrean Job #{job['JobId']}: {p_status_msg}")

            for j_flag, j_desc in JOB_STATUS_MAP.items():
                if j_status & j_flag:
                    if j_desc not in issues:
                        issues.append(j_desc)

    except Exception as e:
        issues.append(f"Gagal membaca status printer: {str(e)}")
        log_app_error("PRINTER_SERVICE", f"Gagal membaca GetPrinter/EnumJobs: {e}")
    finally:
        win32print.ClosePrinter(hPrinter)

    is_ready = len(issues) == 0
    return {
        "is_ready": is_ready,
        "status_code": raw_status,
        "issues": issues,
        "solutions": list(dict.fromkeys(solutions)),
        "job_count": job_count,
    }


def set_printer_devmode(
    printer_name: str,
    paper_size_key: str = "F4",
    copies: int = 1,
):
    """
    Mengatur konfigurasi DevMode printer sesuai ukuran kertas yang diminta dan jumlah salinan (copies).
    """
    spec = get_paper_spec(paper_size_key)
    try:
        hPrinter = win32print.OpenPrinter(printer_name)
        info = win32print.GetPrinter(hPrinter, 2)
        devmode = info.get("pDevMode")

        if devmode:
            # Paper size code
            devmode.PaperSize = spec.get("dmpaper", win32con.DMPAPER_FOLIO)
            # Width & length dalam persepuluh milimeter (0.1 mm)
            devmode.PaperWidth = int(spec["width_mm"] * 10)
            devmode.PaperLength = int(spec["length_mm"] * 10)

            fields = (
                win32con.DM_PAPERSIZE
                | win32con.DM_PAPERWIDTH
                | win32con.DM_PAPERLENGTH
            )

            if copies > 1:
                devmode.Copies = int(copies)
                fields |= win32con.DM_COPIES

            devmode.Fields |= fields

            win32print.DocumentProperties(
                0, hPrinter, printer_name, devmode, devmode,
                win32con.DM_IN_BUFFER | win32con.DM_OUT_BUFFER
            )
            logger.info(
                f"DevMode applied: Paper={spec['name']} ({spec['width_mm']}x{spec['length_mm']}mm), "
                f"Copies={copies} on '{printer_name}'"
            )
        win32print.ClosePrinter(hPrinter)
    except Exception as e:
        logger.warning(f"Catatan penyesuaian DevMode (opsional): {e}")


def set_printer_f4_devmode(printer_name: str):
    """Fungsi kompatibilitas mundur untuk mengatur DevMode F4."""
    set_printer_devmode(printer_name, paper_size_key="F4", copies=1)


def print_document(
    file_path: str,
    printer_name: str = None,
    paper_size_key: str = "F4",
    copies: int = 1,
    doc_type: str = "Dokumen",
    user_id: int = 0,
    username: str = "System",
) -> dict:
    """
    Mencetak dokumen apapun (PDF atau file yang didukung) ke printer dengan konfigurasi ukuran kertas & logging.

    Args:
        file_path: Path absolut file yang akan dicetak.
        printer_name: Nama printer tujuan. Jika None, otomatis menggunakan default printer.
        paper_size_key: Kode ukuran kertas (F4, A4, Letter, Legal, A3, A5).
        copies: Jumlah copy / salinan.
        doc_type: Deskripsi jenis dokumen untuk pencatatan log.
        user_id: ID Telegram pemohon.
        username: Nama Telegram pemohon.

    Returns:
        dict dengan informasi status, error (jika ada), dan solusi.
    """
    file_name = os.path.basename(file_path)
    paper_spec = get_paper_spec(paper_size_key)
    paper_name = paper_spec["name"]

    if not os.path.exists(file_path):
        err_detail = f"File '{file_path}' tidak ditemukan di sistem."
        log_print_job(
            user_id=user_id,
            username=username,
            file_name=file_name,
            file_path=file_path,
            doc_type=doc_type,
            paper_size=paper_name,
            copies=copies,
            printer_name=printer_name or "N/A",
            success=False,
            error_detail=err_detail,
        )
        return {
            "success": False,
            "printer_name": "",
            "paper_size": paper_name,
            "message": "File tidak ditemukan.",
            "error_detail": err_detail,
            "solutions": [],
        }

    # 1. Tentukan Printer Tujuan (Default Printer)
    target_printer = printer_name or get_default_printer_name()
    if not target_printer:
        err_detail = "Tidak ada printer default yang terdeteksi di Windows."
        log_print_job(
            user_id=user_id,
            username=username,
            file_name=file_name,
            file_path=file_path,
            doc_type=doc_type,
            paper_size=paper_name,
            copies=copies,
            printer_name="N/A",
            success=False,
            error_detail=err_detail,
        )
        log_app_error("PRINTER_SERVICE", err_detail, user_id=user_id)
        return {
            "success": False,
            "printer_name": "",
            "paper_size": paper_name,
            "message": err_detail,
            "error_detail": "Windows tidak memiliki Default Printer.",
            "solutions": ["Buka menu Windows Settings -> Printers & Scanners, lalu tentukan Default Printer."],
        }

    # 2. Pengecekan Awal Status Printer (Pre-print check)
    diag_before = get_printer_diagnostics(target_printer)
    if not diag_before["is_ready"]:
        error_msg = "; ".join(diag_before["issues"])
        log_print_job(
            user_id=user_id,
            username=username,
            file_name=file_name,
            file_path=file_path,
            doc_type=doc_type,
            paper_size=paper_name,
            copies=copies,
            printer_name=target_printer,
            success=False,
            error_detail=f"Pre-check failed: {error_msg}",
        )
        log_app_error("PRINTER_SERVICE", f"Pre-check printer '{target_printer}' tidak siap: {error_msg}", user_id=user_id)
        return {
            "success": False,
            "printer_name": target_printer,
            "paper_size": paper_name,
            "message": f"Printer '{target_printer}' tidak siap mencetak.",
            "error_detail": error_msg,
            "solutions": diag_before["solutions"],
        }

    # 3. Terapkan Pengaturan Kertas pada DevMode Printer
    set_printer_devmode(target_printer, paper_size_key=paper_size_key, copies=copies)

    # 4. Eksekusi Pencetakan ke Windows Spooler
    abs_path = os.path.abspath(file_path)
    try:
        ret = win32api.ShellExecute(
            0,
            "printto",
            abs_path,
            f'"{target_printer}"',
            ".",
            0  # SW_HIDE
        )
        if ret <= 32:
            err_msg = f"Gagal mengeksekusi print command (Error Code: {ret})."
            log_print_job(
                user_id=user_id,
                username=username,
                file_name=file_name,
                file_path=file_path,
                doc_type=doc_type,
                paper_size=paper_name,
                copies=copies,
                printer_name=target_printer,
                success=False,
                error_detail=err_msg,
            )
            log_app_error("PRINTER_SERVICE", f"ShellExecute error code {ret} saat mencetak {file_name}", user_id=user_id)
            return {
                "success": False,
                "printer_name": target_printer,
                "paper_size": paper_name,
                "message": err_msg,
                "error_detail": "Sistem Windows gagal meneruskan file ke aplikasi pencetak.",
                "solutions": ["Pastikan ada pembaca PDF bawaan Windows atau coba print manual sekali."],
            }
    except Exception as e:
        err_msg = f"Terjadi exception saat mengirim file ke spooler: {str(e)}"
        log_print_job(
            user_id=user_id,
            username=username,
            file_name=file_name,
            file_path=file_path,
            doc_type=doc_type,
            paper_size=paper_name,
            copies=copies,
            printer_name=target_printer,
            success=False,
            error_detail=err_msg,
        )
        log_app_error("PRINTER_SERVICE", err_msg, user_id=user_id, exc_info=True)
        return {
            "success": False,
            "printer_name": target_printer,
            "paper_size": paper_name,
            "message": "Terjadi error saat mengirim file ke spooler printer.",
            "error_detail": str(e),
            "solutions": ["Periksa apakah antrean printer sedang terblokir."],
        }

    # 5. Monitoring Antrean Cetak & Deteksi Kegagalan Seketika (Post-print check)
    time.sleep(2.0)
    diag_after = get_printer_diagnostics(target_printer)

    if not diag_after["is_ready"]:
        error_msg = "; ".join(diag_after["issues"])
        log_print_job(
            user_id=user_id,
            username=username,
            file_name=file_name,
            file_path=file_path,
            doc_type=doc_type,
            paper_size=paper_name,
            copies=copies,
            printer_name=target_printer,
            success=False,
            error_detail=f"Post-check alert: {error_msg}",
        )
        log_app_error("PRINTER_SERVICE", f"Post-check error '{target_printer}': {error_msg}", user_id=user_id)
        return {
            "success": False,
            "printer_name": target_printer,
            "paper_size": paper_name,
            "message": f"Job terkirim tetapi printer mengalami kendala: {error_msg}",
            "error_detail": error_msg,
            "solutions": diag_after["solutions"],
        }

    # Berhasil terkirim dan diterima antrean printer
    log_print_job(
        user_id=user_id,
        username=username,
        file_name=file_name,
        file_path=file_path,
        doc_type=doc_type,
        paper_size=paper_name,
        copies=copies,
        printer_name=target_printer,
        success=True,
        error_detail=f"Berhasil dikirim ke {target_printer}",
    )
    return {
        "success": True,
        "printer_name": target_printer,
        "paper_size": f"{paper_name} ({paper_spec['desc']})",
        "message": f"File berhasil dikirim ke printer '{target_printer}'.",
        "error_detail": None,
        "solutions": [],
    }


def print_pdf_f4(
    pdf_path: str,
    printer_name: str = None,
    user_id: int = 0,
    username: str = "System",
    copies: int = 1,
) -> dict:
    """
    Fungsi kompatibilitas mundur: mencetak stiker PDF secara langsung dengan ukuran F4.
    """
    return print_document(
        file_path=pdf_path,
        printer_name=printer_name,
        paper_size_key="F4",
        copies=copies,
        doc_type="Stiker Tanggal Produksi",
        user_id=user_id,
        username=username,
    )
