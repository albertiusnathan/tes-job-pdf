"""
History Service - Manajemen Riwayat File Dokumen & Cetak Ulang
Mendukung:
1. Print Latest Dokumen: Mencetak ulang file terakhir tanpa upload ulang (berguna jika print gagal atau perlu salinan lagi).
2. File History: Menampilkan daftar file dokumen dan waktu cetak, serta mencetak dokumen langsung dari history.
3. Clear History: Pembersihan otomatis setelah 7 hari dan pembersihan manual berdasarkan nomor urutan (misal 1-10, all).
"""

import os
import re
import json
import shutil
import logging
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional, Tuple

from config import get_config

logger = logging.getLogger("HistoryService")


def _get_history_json_path() -> str:
    """Mengembalikan path file database JSON riwayat cetak."""
    cfg = get_config()
    return os.path.join(cfg["LOG_DIR"], "print_history.json")


def _get_history_storage_dir() -> str:
    """Mengembalikan direktori penyimpanan fisik file PDF history."""
    cfg = get_config()
    history_dir = cfg.get("HISTORY_DIR") or os.path.join(cfg.get("OUTPUT_DIR", "output"), "history")
    os.makedirs(history_dir, exist_ok=True)
    return history_dir


def _safe_load_history() -> List[Dict[str, Any]]:
    """Membaca data riwayat dari file JSON secara aman."""
    json_path = _get_history_json_path()
    if not os.path.isfile(json_path):
        return []
    try:
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, list):
                return data
            return []
    except Exception as e:
        logger.error(f"Gagal membaca history JSON ({json_path}): {e}")
        return []


def _safe_save_history(history: List[Dict[str, Any]]) -> bool:
    """Menyimpan data riwayat ke file JSON secara atomic (temp file -> replace)."""
    json_path = _get_history_json_path()
    temp_path = f"{json_path}.tmp"
    try:
        os.makedirs(os.path.dirname(json_path), exist_ok=True)
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(history, f, indent=2, ensure_ascii=False)
        if os.path.exists(json_path):
            os.replace(temp_path, json_path)
        else:
            os.rename(temp_path, json_path)
        return True
    except Exception as e:
        logger.error(f"Gagal menyimpan history JSON: {e}")
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception:
                pass
        return False


def _reindex_history(history: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Memperbarui nomor urut (order ID 1..N) agar selalu berurutan tanpa jeda."""
    for idx, item in enumerate(history, 1):
        item["id"] = idx
    return history


def init_history_service():
    """Inisialisasi direktori history dan migrasi file/log lama jika belum ada JSON."""
    _get_history_storage_dir()
    json_path = _get_history_json_path()
    if not os.path.isfile(json_path):
        _migrate_from_existing_log()
    # Jalankan auto-cleanup saat inisialisasi
    cleanup_old_history(days=7)


def _migrate_from_existing_log():
    """Migrasi data dari logs/print_history.log ke print_history.json untuk file yang sudah ada."""
    cfg = get_config()
    log_path = os.path.join(cfg["LOG_DIR"], "print_history.log")
    if not os.path.isfile(log_path):
        return

    history_dir = _get_history_storage_dir()
    search_dirs = [
        os.path.join(os.path.dirname(__file__), "output", "testing"),
        os.path.join(os.path.dirname(__file__), "output"),
        cfg.get("TEMP_UPLOAD_DIR", ""),
    ]

    entries = []
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue

                # Pattern contoh:
                # 2026-11-17 18:52:59 - [INFO] - [STATUS: SUCCESS] [User: albertiusnathan (ID: 368852731)] File: 'x' | Tipe: Dokumen PDF (KRONOLOGIS__KEJADIAN.pdf) | Ukuran: A4 | Copies: 1 lembar | Printer: 'Brother' | Detail: ...
                time_match = re.match(r"^(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})", line)
                if not time_match:
                    continue
                time_str = time_match.group(1)

                status_match = re.search(r"\[STATUS:\s*([A-Z]+)\]", line)
                status = status_match.group(1) if status_match else "UNKNOWN"

                user_match = re.search(r"\[User:\s*([^\]]+?)\s*\(ID:\s*(\d+)\)\]", line)
                username = user_match.group(1) if user_match else "User"
                user_id = int(user_match.group(2)) if user_match else 0

                file_match = re.search(r"File:\s*'([^']+)'", line)
                file_name = file_match.group(1) if file_match else ""

                type_match = re.search(r"Tipe:\s*([^|]+)", line)
                doc_type = type_match.group(1).strip() if type_match else "Dokumen"

                # Ekstrak nama asli yang ramah dibaca dari doc_type misal: Dokumen PDF (nama.pdf)
                display_name = file_name
                inner_name = re.search(r"\(([^)]+)\)", doc_type)
                if inner_name:
                    display_name = inner_name.group(1).strip()
                else:
                    clean_match = re.search(r"print_[A-Za-z0-9]+_\d{8}_\d{6}_(.+?)(?:\.pdf)?$", file_name)
                    if clean_match:
                        display_name = clean_match.group(1)

                size_match = re.search(r"Ukuran:\s*([^|]+)", line)
                paper_size = size_match.group(1).strip() if size_match else "A4"

                copies_match = re.search(r"Copies:\s*(\d+)", line)
                copies = int(copies_match.group(1)) if copies_match else 1

                printer_match = re.search(r"Printer:\s*'([^']+)'", line)
                printer_name = printer_match.group(1) if printer_match else ""

                # Cari file fisik di sistem
                actual_file_path = ""
                for s_dir in search_dirs:
                    candidate = os.path.join(s_dir, file_name)
                    if os.path.isfile(candidate):
                        # Copy ke folder history agar permanen
                        dest_path = os.path.join(history_dir, file_name)
                        try:
                            if not os.path.isfile(dest_path):
                                shutil.copy2(candidate, dest_path)
                            actual_file_path = dest_path
                        except Exception:
                            actual_file_path = candidate
                        break

                entries.append({
                    "id": len(entries) + 1,
                    "timestamp": time_str,
                    "display_name": display_name,
                    "file_name": file_name,
                    "file_path": actual_file_path,
                    "paper_size": paper_size,
                    "copies": copies,
                    "doc_type": doc_type,
                    "printer_name": printer_name,
                    "status": status,
                    "user_id": user_id,
                    "username": username,
                })

        if entries:
            _safe_save_history(entries)
            logger.info(f"Berhasil migrasi {len(entries)} riwayat dari log ke history JSON.")
    except Exception as e:
        logger.error(f"Gagal saat proses migrasi log lama: {e}")


def add_history_job(
    file_path: str,
    display_name: str,
    paper_size: str,
    copies: int = 1,
    doc_type: str = "Dokumen",
    printer_name: str = "",
    status: str = "SUCCESS",
    user_id: int = 0,
    username: str = "",
    error_detail: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Menyimpan job pencetakan ke file history dan mengamankan file fisiknya ke folder history.
    """
    history_dir = _get_history_storage_dir()
    os.makedirs(history_dir, exist_ok=True)

    # Pastikan file disimpan permanen di folder history
    saved_file_path = file_path
    base_name = os.path.basename(file_path)

    if os.path.isfile(file_path):
        target_path = os.path.join(history_dir, base_name)
        if os.path.abspath(file_path) != os.path.abspath(target_path):
            try:
                shutil.copy2(file_path, target_path)
                saved_file_path = target_path
            except Exception as e:
                logger.warning(f"Gagal menyalin file ke history storage: {e}")
                saved_file_path = file_path
        else:
            saved_file_path = target_path

    history = _safe_load_history()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    entry = {
        "id": len(history) + 1,
        "timestamp": now_str,
        "display_name": display_name,
        "file_name": base_name,
        "file_path": saved_file_path,
        "paper_size": paper_size,
        "copies": copies,
        "doc_type": doc_type,
        "printer_name": printer_name,
        "status": status,
        "user_id": user_id,
        "username": username,
        "error_detail": error_detail,
    }

    history.append(entry)
    _safe_save_history(history)

    # Jalankan pengecekan pembersihan 7 hari otomatis di background
    try:
        cleanup_old_history(days=7)
    except Exception:
        pass

    return entry


def update_latest_job_status(status: str, error_detail: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Memperbarui status pekerjaan cetak terakhir (misal setelah reprint berhasil)."""
    history = _safe_load_history()
    if not history:
        return None
    latest = history[-1]
    latest["status"] = status
    latest["error_detail"] = error_detail
    _safe_save_history(history)
    return latest


def get_latest_job(user_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """
    Mendapatkan data pekerjaan cetak terakhir.
    Bisa spesifik user_id atau global terbaru jika user_id None / tidak ada yang cocok.
    """
    history = _safe_load_history()
    if not history:
        return None

    if user_id:
        for item in reversed(history):
            if item.get("user_id") == user_id:
                return item

    return history[-1]


def get_job_by_order(order_id: int) -> Optional[Dict[str, Any]]:
    """Mendapatkan data job berdasarkan nomor urutan (1..N)."""
    history = _safe_load_history()
    for item in history:
        if item.get("id") == order_id:
            return item
    return None


def get_all_history() -> List[Dict[str, Any]]:
    """Mendapatkan seluruh riwayat pencetakan."""
    return _safe_load_history()


def parse_order_input(input_str: str, max_order: int) -> List[int]:
    """
    Mem-parsing input nomor urutan penghapusan:
    Contoh:
    - "1" -> [1]
    - "1-10" -> [1, 2, ..., 10]
    - "1, 3, 5" -> [1, 3, 5]
    - "1-3, 5-7" -> [1, 2, 3, 5, 6, 7]
    - "all" atau "semua" -> [1, 2, ..., max_order]
    """
    cleaned = input_str.strip().lower()
    if cleaned in ("all", "semua", "*"):
        return list(range(1, max_order + 1))

    results = set()
    parts = cleaned.replace(";", ",").split(",")
    for part in parts:
        part = part.strip()
        if not part:
            continue
        # Cek format range "X-Y"
        range_match = re.match(r"^(\d+)\s*[-~]\s*(\d+)$", part)
        if range_match:
            start = int(range_match.group(1))
            end = int(range_match.group(2))
            if start > end:
                start, end = end, start
            for num in range(start, end + 1):
                if 1 <= num <= max_order:
                    results.add(num)
        elif part.isdigit():
            num = int(part)
            if 1 <= num <= max_order:
                results.add(num)

    return sorted(list(results))


def delete_history_by_orders(orders: List[int]) -> Dict[str, Any]:
    """
    Menghapus riwayat pencetakan berdasarkan daftar nomor urutan (order IDs).
    Sekaligus menghapus file fisik dokumen dari disk.
    Setelah itu nomor urut akan di-reindex secara otomatis.
    """
    history = _safe_load_history()
    if not history or not orders:
        return {
            "deleted_count": 0,
            "deleted_files": [],
            "remaining_count": len(history),
        }

    orders_set = set(orders)
    remaining_history = []
    deleted_files = []

    for item in history:
        item_id = item.get("id")
        if item_id in orders_set:
            file_path = item.get("file_path", "")
            display_name = item.get("display_name", os.path.basename(file_path))
            deleted_files.append(display_name)
            # Hapus file fisik dari disk
            if file_path and os.path.isfile(file_path):
                try:
                    os.remove(file_path)
                except Exception as e:
                    logger.warning(f"Gagal menghapus file fisik {file_path}: {e}")
        else:
            remaining_history.append(item)

    # Reindex order ID
    _reindex_history(remaining_history)
    _safe_save_history(remaining_history)

    return {
        "deleted_count": len(deleted_files),
        "deleted_files": deleted_files,
        "remaining_count": len(remaining_history),
    }


def cleanup_old_history(days: int = 7) -> Dict[str, Any]:
    """
    Pembersihan otomatis: menghapus entri riwayat dan file fisik yang berusia lebih dari N hari.
    Dihapus berurutan sesuai urutan waktu tertua.
    """
    history = _safe_load_history()
    if not history:
        return {"deleted_count": 0, "deleted_files": []}

    cutoff_date = datetime.now() - timedelta(days=days)
    remaining_history = []
    deleted_files = []

    for item in history:
        timestamp_str = item.get("timestamp", "")
        is_expired = False
        try:
            item_date = datetime.strptime(timestamp_str, "%Y-%m-%d %H:%M:%S")
            if item_date < cutoff_date:
                is_expired = True
        except Exception:
            pass

        if is_expired:
            file_path = item.get("file_path", "")
            display_name = item.get("display_name", os.path.basename(file_path))
            deleted_files.append(display_name)
            if file_path and os.path.isfile(file_path):
                try:
                    os.remove(file_path)
                except Exception as e:
                    logger.warning(f"Gagal menghapus file expired {file_path}: {e}")
        else:
            remaining_history.append(item)

    if deleted_files:
        _reindex_history(remaining_history)
        _safe_save_history(remaining_history)
        logger.info(f"Auto-cleanup: {len(deleted_files)} file riwayat (> {days} hari) berhasil dibersihkan.")

    return {
        "deleted_count": len(deleted_files),
        "deleted_files": deleted_files,
        "remaining_count": len(remaining_history),
    }
