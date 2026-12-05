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
import shutil
import subprocess
import threading
import logging
import win32print
import win32api
import win32con

from config import (
    SUMATRAPDF_PATH,
    PRINT_LOCK_TIMEOUT,
    PRINT_JOB_TIMEOUT,
    PRINT_POLL_INTERVAL,
)
from logger_service import log_print_job, log_app_error
from document_service import get_paper_spec

logger = logging.getLogger("PrinterService")

# Lock global untuk mencegah race condition saat beberapa job print datang bersamaan
_PRINT_LOCK = threading.Lock()


def find_sumatrapdf() -> str:
    """Mencari path executable SumatraPDF.exe di sistem Windows."""
    if SUMATRAPDF_PATH and os.path.isfile(SUMATRAPDF_PATH):
        return SUMATRAPDF_PATH

    in_path = shutil.which("SumatraPDF.exe") or shutil.which("SumatraPDF")
    if in_path:
        return in_path

    candidates = [
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "SumatraPDF", "SumatraPDF.exe"),
        os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "SumatraPDF", "SumatraPDF.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "SumatraPDF", "SumatraPDF.exe"),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return ""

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


def _get_spooler_job_ids(printer_name: str) -> set:
    """Mengambil set JobId yang sedang berada di antrean spooler printer."""
    try:
        hPrinter = win32print.OpenPrinter(printer_name)
        try:
            jobs = win32print.EnumJobs(hPrinter, 0, -1, 2)
            return {job["JobId"] for job in jobs}
        finally:
            win32print.ClosePrinter(hPrinter)
    except Exception:
        return set()


def _poll_spooler_until_done(
    printer_name: str,
    baseline_job_ids: set,
    timeout: float = PRINT_JOB_TIMEOUT,
    poll_interval: float = PRINT_POLL_INTERVAL,
) -> dict:
    """
    Memantau antrean spooler Windows sampai job baru selesai dicetak,
    mengalami kendala fisik/error, atau melewati batas waktu (timeout).
    """
    start_time = time.monotonic()
    saw_new_job = False
    grace_period = 6.0  # Jika job langsung selesai sangat cepat sebelum sempat terdeteksi

    time.sleep(1.5)

    while True:
        elapsed = time.monotonic() - start_time
        diag = get_printer_diagnostics(printer_name)

        if not diag["is_ready"]:
            return {
                "completed": False,
                "status": "problem",
                "issues": diag["issues"],
                "solutions": diag["solutions"],
            }

        current_ids = _get_spooler_job_ids(printer_name)
        new_ids = current_ids - baseline_job_ids

        if new_ids:
            saw_new_job = True
        elif saw_new_job:
            # Job baru sempat masuk antrean dan kini sudah hilang -> selesai dicetak
            return {"completed": True, "status": "completed", "issues": [], "solutions": []}
        elif elapsed >= grace_period:
            # Tidak ada error dan tidak ada job tertahan setelah grace period -> dianggap selesai cepat
            return {"completed": True, "status": "completed", "issues": [], "solutions": []}

        if elapsed >= timeout:
            return {
                "completed": False,
                "status": "timeout",
                "issues": [f"Job cetak melewati batas waktu ({int(timeout)} detik) di antrean spooler."],
                "solutions": ["Periksa antrean printer di Windows (Devices and Printers) dan pastikan printer tidak macet."],
            }

        time.sleep(poll_interval)


def _send_to_spooler(abs_path: str, target_printer: str, copies: int, timeout: float) -> tuple:
    """
    Mengirim file ke spooler printer.
    Untuk file PDF, memprioritaskan SumatraPDF (-print-to) jika tersedia,
    dan fallback ke win32api.ShellExecute jika tidak ditemukan.
    Mengembalikan (ok: bool, method: str, error_msg: str, solutions: list).
    """
    is_pdf = abs_path.lower().endswith(".pdf")
    sumatra_path = find_sumatrapdf() if is_pdf else ""

    if is_pdf and sumatra_path:
        cmd = [
            sumatra_path,
            "-print-to", target_printer,
            "-silent",
            "-print-settings", f"{max(1, int(copies))}x",
            abs_path,
        ]
        try:
            proc = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode != 0:
                stderr_text = proc.stderr.decode("utf-8", errors="replace").strip()
                return (
                    False,
                    "SumatraPDF",
                    f"SumatraPDF gagal mencetak (exit code {proc.returncode}): {stderr_text or 'Unknown error'}",
                    ["Pastikan SumatraPDF terinstall dengan benar dan file PDF tidak korup."],
                )
            return (True, "SumatraPDF", "", [])
        except subprocess.TimeoutExpired:
            return (
                False,
                "SumatraPDF",
                f"Proses SumatraPDF timeout setelah {int(timeout)} detik.",
                ["Periksa apakah dialog printer muncul atau restart layanan Print Spooler Windows."],
            )
        except Exception as e:
            return (
                False,
                "SumatraPDF",
                f"Gagal menjalankan SumatraPDF: {e}",
                ["Periksa path SumatraPDF di config.py atau install ulang SumatraPDF."],
            )

    if is_pdf and not sumatra_path:
        logger.warning("SumatraPDF.exe tidak ditemukan, fallback ke ShellExecute.")

    ret = win32api.ShellExecute(
        0,
        "printto",
        abs_path,
        f'"{target_printer}"',
        ".",
        0,  # SW_HIDE
    )
    if ret <= 32:
        return (
            False,
            "ShellExecute",
            f"Gagal mengeksekusi print command (Error Code: {ret}).",
            ["Install SumatraPDF atau pastikan ada pembaca PDF bawaan Windows."],
        )
    return (True, "ShellExecute", "", [])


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

    # 2. Acquire lock untuk mencegah race condition antar job Telegram
    acquired = _PRINT_LOCK.acquire(timeout=PRINT_LOCK_TIMEOUT)
    if not acquired:
        err_msg = f"Printer sedang sibuk memproses job lain (timeout {PRINT_LOCK_TIMEOUT} detik)."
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
        return {
            "success": False,
            "printer_name": target_printer,
            "paper_size": paper_name,
            "message": err_msg,
            "error_detail": "Antrean internal sedang penuh/sibuk.",
            "solutions": ["Tunggu beberapa saat hingga job sebelumnya selesai, lalu coba lagi."],
        }

    try:
        # 3. Pengecekan Awal Status Printer (Pre-print check)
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

        # 4. Terapkan Pengaturan Kertas pada DevMode Printer
        set_printer_devmode(target_printer, paper_size_key=paper_size_key, copies=copies)

        # Snapshot JobId sebelum mengirim job baru agar tidak tertukar dengan job lain
        baseline_job_ids = _get_spooler_job_ids(target_printer)

        # 5. Eksekusi Pencetakan ke Windows Spooler (SumatraPDF / ShellExecute)
        abs_path = os.path.abspath(file_path)
        try:
            sent_ok, method, err_msg, sols = _send_to_spooler(
                abs_path, target_printer, copies=copies, timeout=PRINT_JOB_TIMEOUT
            )
            if not sent_ok:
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
                log_app_error("PRINTER_SERVICE", f"{method} error saat mencetak {file_name}: {err_msg}", user_id=user_id)
                return {
                    "success": False,
                    "printer_name": target_printer,
                    "paper_size": paper_name,
                    "message": err_msg,
                    "error_detail": err_msg,
                    "solutions": sols,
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

        # 6. Monitoring Antrean Spooler sampai selesai / problem / timeout
        poll_res = _poll_spooler_until_done(
            target_printer,
            baseline_job_ids=baseline_job_ids,
            timeout=PRINT_JOB_TIMEOUT,
            poll_interval=PRINT_POLL_INTERVAL,
        )

        if not poll_res["completed"]:
            error_msg = "; ".join(poll_res["issues"])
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
                error_detail=f"Spooler {poll_res['status']}: {error_msg}",
            )
            log_app_error("PRINTER_SERVICE", f"Spooler {poll_res['status']} '{target_printer}': {error_msg}", user_id=user_id)
            return {
                "success": False,
                "printer_name": target_printer,
                "paper_size": paper_name,
                "message": f"Job terkirim ({method}) tetapi mengalami kendala: {error_msg}",
                "error_detail": error_msg,
                "solutions": poll_res["solutions"],
            }

        # Berhasil dicetak dan selesai dari antrean spooler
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
            error_detail=f"Selesai dicetak via {method} ke {target_printer}",
        )
        return {
            "success": True,
            "printer_name": target_printer,
            "paper_size": f"{paper_name} ({paper_spec['desc']})",
            "message": f"File selesai dicetak ke printer '{target_printer}' (via {method}).",
            "error_detail": None,
            "solutions": [],
        }
    finally:
        _PRINT_LOCK.release()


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
