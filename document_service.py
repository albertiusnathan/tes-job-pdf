"""
Document Service - Pemrosesan & Pengaturan Ukuran Dokumen
Mendukung:
1. Konversi dan penyesuaian ukuran halaman PDF ke berbagai ukuran kertas (F4, A4, Letter, Legal, A3, A5, Custom).
2. Konversi file gambar (JPG, PNG, JPEG, WEBP, BMP) menjadi dokumen PDF dengan ukuran kertas yang dipilih.
3. Menjaga proporsi (aspect ratio) dokumen dengan margin aman agar tidak terpotong oleh fisik printer.
"""

import os
from typing import Tuple, Dict, Any

# Dimensi kertas standar (dalam milimeter dan points: 1 pt = 1/72 inch, 1 mm ≈ 2.83465 pt)
MM_TO_PT = 72.0 / 25.4

PAPER_SIZES: Dict[str, Dict[str, Any]] = {
    "F4": {
        "name": "F4 (Folio)",
        "desc": "Folio 215.9 × 330.2 mm (Standar Perkantoran)",
        "width_mm": 215.9,
        "length_mm": 330.2,
        "width_pt": 215.9 * MM_TO_PT,   # ≈ 612 pt
        "length_pt": 330.2 * MM_TO_PT,  # ≈ 936 pt
        "dmpaper": 14,  # win32con.DMPAPER_FOLIO
    },
    "A4": {
        "name": "A4",
        "desc": "A4 210.0 × 297.0 mm (Standar Dokumen)",
        "width_mm": 210.0,
        "length_mm": 297.0,
        "width_pt": 210.0 * MM_TO_PT,   # ≈ 595.28 pt
        "length_pt": 297.0 * MM_TO_PT,  # ≈ 841.89 pt
        "dmpaper": 9,   # win32con.DMPAPER_A4
    },
    "LETTER": {
        "name": "Letter",
        "desc": "Letter 215.9 × 279.4 mm (Quarto)",
        "width_mm": 215.9,
        "length_mm": 279.4,
        "width_pt": 215.9 * MM_TO_PT,   # ≈ 612 pt
        "length_pt": 279.4 * MM_TO_PT,  # ≈ 792 pt
        "dmpaper": 1,   # win32con.DMPAPER_LETTER
    },
    "LEGAL": {
        "name": "Legal",
        "desc": "Legal 215.9 × 355.6 mm",
        "width_mm": 215.9,
        "length_mm": 355.6,
        "width_pt": 215.9 * MM_TO_PT,   # ≈ 612 pt
        "length_pt": 355.6 * MM_TO_PT,  # ≈ 1008 pt
        "dmpaper": 5,   # win32con.DMPAPER_LEGAL
    },
    "A3": {
        "name": "A3",
        "desc": "A3 297.0 × 420.0 mm (Format Besar)",
        "width_mm": 297.0,
        "length_mm": 420.0,
        "width_pt": 297.0 * MM_TO_PT,   # ≈ 841.89 pt
        "length_pt": 420.0 * MM_TO_PT,  # ≈ 1190.55 pt
        "dmpaper": 8,   # win32con.DMPAPER_A3
    },
    "A5": {
        "name": "A5",
        "desc": "A5 148.0 × 210.0 mm (Buku Saku / Resep)",
        "width_mm": 148.0,
        "length_mm": 210.0,
        "width_pt": 148.0 * MM_TO_PT,   # ≈ 419.53 pt
        "length_pt": 210.0 * MM_TO_PT,  # ≈ 595.28 pt
        "dmpaper": 11,  # win32con.DMPAPER_A5
    },
}

SUPPORTED_EXTENSIONS = {
    ".pdf": "PDF",
    ".jpg": "IMAGE",
    ".jpeg": "IMAGE",
    ".png": "IMAGE",
    ".webp": "IMAGE",
    ".bmp": "IMAGE",
}


def get_paper_spec(paper_name: str) -> Dict[str, Any]:
    """
    Mengambil spesifikasi ukuran kertas berdasarkan kode nama (case-insensitive).
    Default ke F4 jika tidak dikenali.
    """
    key = paper_name.strip().upper()
    if key in PAPER_SIZES:
        return PAPER_SIZES[key]
    
    # Cek kecocokan parsial
    for k, v in PAPER_SIZES.items():
        if k in key or key in v["name"].upper():
            return v
    
    # Fallback default
    return PAPER_SIZES["F4"]


def normalize_paper_choice(choice_str: str) -> str:
    """Normalisasi string pilihan ukuran kertas menjadi key baku ('F4', 'A4', dll)."""
    if not choice_str:
        return "F4"
    cleaned = choice_str.strip().upper()
    for key in PAPER_SIZES:
        if key in cleaned:
            return key
    return "F4"


def is_supported_file(filename: str) -> bool:
    """Memeriksa apakah ekstensi file didukung untuk dicetak."""
    ext = os.path.splitext(filename)[1].lower()
    return ext in SUPPORTED_EXTENSIONS


def get_file_type(filename: str) -> str:
    """Mendapatkan tipe file: 'PDF', 'IMAGE', atau 'UNKNOWN'."""
    ext = os.path.splitext(filename)[1].lower()
    return SUPPORTED_EXTENSIONS.get(ext, "UNKNOWN")


def resize_pdf_to_paper(
    input_pdf_path: str,
    output_pdf_path: str,
    paper_size_key: str = "F4",
    margin_mm: float = 6.0,
) -> Tuple[str, int]:
    """
    Menyesuaikan ukuran setiap halaman PDF ke target ukuran kertas menggunakan PyMuPDF (fitz).
    Menjaga aspect ratio dan otomatis mendeteksi orientasi (Landscape vs Portrait).

    Args:
        input_pdf_path: Path file PDF sumber
        output_pdf_path: Path file PDF hasil penyesuaian
        paper_size_key: Kode ukuran kertas (F4, A4, Letter, Legal, A3, A5)
        margin_mm: Margin pengaman tepi dalam mm (mencegah clipping hardware printer)

    Returns:
        (output_pdf_path, total_pages)
    """
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz

    spec = get_paper_spec(paper_size_key)
    base_w_pt = spec["width_pt"]
    base_h_pt = spec["length_pt"]
    margin_pt = margin_mm * MM_TO_PT

    doc_in = fitz.open(input_pdf_path)
    doc_out = fitz.open()

    total_pages = len(doc_in)

    try:
        for page_idx in range(total_pages):
            src_page = doc_in[page_idx]
            src_rect = src_page.rect
            is_landscape = src_rect.width > src_rect.height

            # Sesuaikan orientasi halaman tujuan sesuai orientasi halaman sumber
            if is_landscape:
                target_w = max(base_w_pt, base_h_pt)
                target_h = min(base_w_pt, base_h_pt)
            else:
                target_w = min(base_w_pt, base_h_pt)
                target_h = max(base_w_pt, base_h_pt)

            new_page = doc_out.new_page(width=target_w, height=target_h)

            # Area konten di dalam margin
            printable_rect = fitz.Rect(
                margin_pt,
                margin_pt,
                target_w - margin_pt,
                target_h - margin_pt,
            )

            # Letakkan konten halaman asli ke halaman baru dengan aspect ratio terjaga
            new_page.show_pdf_page(printable_rect, doc_in, page_idx, keep_proportion=True)

        doc_out.save(output_pdf_path)
    finally:
        doc_out.close()
        doc_in.close()

    return output_pdf_path, total_pages


def convert_image_to_paper_pdf(
    input_img_path: str,
    output_pdf_path: str,
    paper_size_key: str = "A4",
    margin_mm: float = 8.0,
) -> Tuple[str, int]:
    """
    Mengonversi file gambar ke PDF dengan ukuran kertas yang ditentukan menggunakan ReportLab.
    Gambar ditempatkan di tengah (centered) dan diskalakan proporsional.

    Args:
        input_img_path: Path file gambar sumber
        output_pdf_path: Path file PDF hasil
        paper_size_key: Kode ukuran kertas (F4, A4, dll)
        margin_mm: Margin tepi kertas

    Returns:
        (output_pdf_path, total_pages=1)
    """
    from reportlab.pdfgen import canvas
    from reportlab.lib.utils import ImageReader

    spec = get_paper_spec(paper_size_key)
    base_w_pt = spec["width_pt"]
    base_h_pt = spec["length_pt"]
    margin_pt = margin_mm * MM_TO_PT

    # Baca dimensi asli gambar
    img_reader = ImageReader(input_img_path)
    orig_w, orig_h = img_reader.getSize()

    is_landscape = orig_w > orig_h
    if is_landscape:
        page_w = max(base_w_pt, base_h_pt)
        page_h = min(base_w_pt, base_h_pt)
    else:
        page_w = min(base_w_pt, base_h_pt)
        page_h = max(base_w_pt, base_h_pt)

    # Area cetak yang tersedia
    avail_w = page_w - (2 * margin_pt)
    avail_h = page_h - (2 * margin_pt)

    # Hitung scaling proporsional
    scale_w = avail_w / orig_w
    scale_h = avail_h / orig_h
    scale = min(scale_w, scale_h)

    draw_w = orig_w * scale
    draw_h = orig_h * scale

    # Posisi di tengah
    draw_x = margin_pt + (avail_w - draw_w) / 2.0
    draw_y = margin_pt + (avail_h - draw_h) / 2.0

    c = canvas.Canvas(output_pdf_path, pagesize=(page_w, page_h))
    c.drawImage(
        img_reader,
        draw_x,
        draw_y,
        width=draw_w,
        height=draw_h,
        preserveAspectRatio=True,
    )
    c.showPage()
    c.save()

    return output_pdf_path, 1


def prepare_document_for_print(
    input_file_path: str,
    output_pdf_path: str,
    paper_size_key: str = "A4",
) -> Tuple[str, int, str]:
    """
    Fungsi all-in-one untuk menyiapkan dokumen/gambar agar siap dicetak sesuai ukuran kertas.

    Args:
        input_file_path: Path file asli (PDF / JPG / PNG / dll)
        output_pdf_path: Path PDF output yang siap dikirim ke printer
        paper_size_key: Ukuran kertas target (F4, A4, Letter, Legal, A3, A5)

    Returns:
        (output_pdf_path, total_halaman, deskripsi_tipe)
    """
    os.makedirs(os.path.dirname(os.path.abspath(output_pdf_path)), exist_ok=True)
    file_type = get_file_type(input_file_path)

    if file_type == "PDF":
        out_path, pages = resize_pdf_to_paper(input_file_path, output_pdf_path, paper_size_key)
        return out_path, pages, "Dokumen PDF"
    elif file_type == "IMAGE":
        out_path, pages = convert_image_to_paper_pdf(input_file_path, output_pdf_path, paper_size_key)
        return out_path, pages, "File Gambar"
    else:
        raise ValueError(f"Tipe file tidak didukung: {os.path.basename(input_file_path)}")
