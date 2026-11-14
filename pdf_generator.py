"""
PDF Generator - Stiker Tanggal Produksi & Expired Date
Menghasilkan PDF berisi stiker label pada kertas F4
Layout: 3 kolom x 24 baris = 72 stiker per lembar

Spesifikasi:
- Kertas: F4 (21.59 x 33.02 cm)
- Ukuran stiker: 6.8 cm x 1.3 cm
- Gutter printer: 1 cm (EPSON L360)
- Font: Arial Bold, 12pt (area dimaksimalkan, minimal whitespace)
- Format tanggal: DD MMM YYYY
- Fitur: Dukungan Hardcode Tanggal Produksi & Stage Testing/Production
"""

from reportlab.lib.units import cm
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from datetime import datetime
import os

from config import get_config, parse_date_str

# ==============================================================
# FONT SETUP (Arial Bold 12pt)
# ==============================================================
def _register_arial_bold() -> str:
    """Registrasi font Arial Bold. Fallback ke Helvetica-Bold jika tidak ditemukan."""
    font_candidates = [
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\ARIALBD.TTF",
        "/usr/share/fonts/truetype/msttcorefonts/Arial_Bold.ttf",
        "/usr/share/fonts/TTF/arialbd.ttf",
        "/Library/Fonts/Arial Bold.ttf",
    ]
    for path in font_candidates:
        if os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont("Arial-Bold", path))
                return "Arial-Bold"
            except Exception:
                pass
    return "Helvetica-Bold"

FONT_NAME = _register_arial_bold()
FONT_SIZE = 12

# ==============================================================
# LAYOUT CONSTANTS (semua dalam points, 1 pt = 1/72 inch)
# ==============================================================

# Ukuran kertas F4 (21.59 x 33.02 cm)
F4_WIDTH = 21.59 * cm
F4_HEIGHT = 33.02 * cm

# Grid layout
COLS = 3
ROWS = 24
STICKERS_PER_PAGE = COLS * ROWS  # 72

# Ukuran stiker (191.7pt x 36.6pt ≈ 6.76cm x 1.29cm)
STICKER_WIDTH = 191.7   # points (≈ 6.76 cm)
STICKER_HEIGHT = 36.6   # points (≈ 1.29 cm)

# Gap antar kolom dan baris
COL_GAP = 4.0    # points (≈ 0.14 cm)
ROW_GAP = 1.6    # points (≈ 0.06 cm)

# Posisi awal grid
GRID_X_START = 14.4   # points dari kiri
GRID_Y_START = 2.2    # points dari atas

# Ketebalan border stiker
BORDER_WIDTH = 0.75

# Mapping bulan English
MONTH_MAP_EN = {
    1: "JAN", 2: "FEB", 3: "MAR", 4: "APR",
    5: "MAY", 6: "JUN", 7: "JUL", 8: "AUG",
    9: "SEP", 10: "OCT", 11: "NOV", 12: "DEC"
}


def format_date(dt: datetime) -> str:
    """Format tanggal ke DD MMM YYYY. Misal: 14 NOV 2026"""
    if dt is None:
        return ""
    if isinstance(dt, str):
        dt = parse_date_str(dt)
    day = dt.strftime("%d")
    month = MONTH_MAP_EN[dt.month]
    year = dt.strftime("%Y")
    return f"{day} {month} {year}"


def resolve_dates(production_date_input=None, expired_date_input=None):
    """
    Menentukan tanggal produksi & expired dengan prioritas:
    1. Nilai eksplisit yang dikirim (misal via perintah user: 12-12-2012)
       -> expired otomatis persis 1 tahun setelahnya (12-12-2013)
    2. Jika IsDateOverride True (dan tidak ada input tanggal kustom)
       -> MANUAL_PRODUCTION_DATE & MANUAL_EXPIRED_DATE
    3. Jika IsDateOverride False
       -> Otomatis real-time (hari ini & +1 tahun ke depan)
    """
    cfg = get_config()
    is_override = cfg.get("IsDateOverride", False)

    # 1. Tentukan Tanggal Produksi
    if production_date_input is not None:
        p_date = parse_date_str(production_date_input)
        is_hardcoded = False
    elif is_override and cfg.get("MANUAL_PRODUCTION_DATE") is not None:
        p_date = parse_date_str(cfg["MANUAL_PRODUCTION_DATE"])
        is_hardcoded = True
    else:
        p_date = datetime.now()
        is_hardcoded = False

    # 2. Tentukan Tanggal Expired
    if expired_date_input is not None:
        e_date = parse_date_str(expired_date_input)
    elif production_date_input is None and is_override and cfg.get("MANUAL_EXPIRED_DATE") is not None:
        # HANYA gunakan MANUAL_EXPIRED_DATE jika user TIDAK menginput tanggal kustom
        e_date = parse_date_str(cfg["MANUAL_EXPIRED_DATE"])
    else:
        # Otomatis: tanggal sama persis, 1 tahun berikutnya dari p_date
        try:
            e_date = p_date.replace(year=p_date.year + 1)
        except ValueError:
            # Handle 29 Feb kabisat -> 28 Feb
            e_date = p_date.replace(year=p_date.year + 1, day=28)

    return p_date, e_date, is_hardcoded


def generate_pdf(
    num_sheets: int,
    output_path: str,
    production_date: datetime = None,
    expired_date: datetime = None,
) -> str:
    """
    Generate PDF stiker tanggal produksi.

    Args:
        num_sheets: Jumlah lembar F4 yang ingin dicetak
        output_path: Path file PDF output
        production_date: Tanggal produksi (jika None, diambil dari resolve_dates)
        expired_date: Tanggal expired (jika None, diambil dari resolve_dates)

    Returns:
        Path ke file PDF yang dihasilkan
    """
    p_date, e_date, _ = resolve_dates(production_date, expired_date)

    prod_text = f"TGL PRODUKSI : {format_date(p_date)}"
    exp_text = f"EXPIRED DATE  : {format_date(e_date)}"

    # Hitung lebar teks untuk memaksimalkan area dan menjaga kerapian
    w1 = pdfmetrics.stringWidth(prod_text, FONT_NAME, FONT_SIZE)
    w2 = pdfmetrics.stringWidth(exp_text, FONT_NAME, FONT_SIZE)
    max_w = max(w1, w2)
    # Rata kiri blok teks yang posisinya berada di tengah stiker (margin kiri-kanan seimbang)
    left_padding = max(4.0, (STICKER_WIDTH - max_w) / 2)

    # Buat PDF
    c = canvas.Canvas(output_path, pagesize=(F4_WIDTH, F4_HEIGHT))

    for sheet in range(num_sheets):
        if sheet > 0:
            c.showPage()

        _draw_page(c, prod_text, exp_text, left_padding)

    c.save()
    return output_path


def _draw_page(c: canvas.Canvas, prod_text: str, exp_text: str, left_padding: float):
    """Draw satu halaman penuh berisi 72 stiker dengan area maksimal."""
    page_height = F4_HEIGHT

    c.setFont(FONT_NAME, FONT_SIZE)
    c.setStrokeColorRGB(0, 0, 0)
    c.setFillColorRGB(0, 0, 0)

    for row in range(ROWS):
        for col in range(COLS):
            # Hitung posisi cell (dari atas kiri)
            cell_x = GRID_X_START + col * (STICKER_WIDTH + COL_GAP)
            cell_y_from_top = GRID_Y_START + row * (STICKER_HEIGHT + ROW_GAP)

            # Konversi ke koordinat ReportLab (origin di bawah kiri)
            cell_y = page_height - cell_y_from_top - STICKER_HEIGHT

            # Gambar border stiker
            c.setLineWidth(BORDER_WIDTH)
            c.setStrokeColorRGB(0, 0, 0)
            c.rect(cell_x, cell_y, STICKER_WIDTH, STICKER_HEIGHT, stroke=1, fill=0)

            # Teks mengisi area stiker secara optimal
            text_x = cell_x + left_padding
            # Baris 1 baseline di cell_y + 20.5 pt, Baris 2 baseline di cell_y + 6.5 pt
            line1_y = cell_y + 20.5
            line2_y = cell_y + 6.5

            c.setFillColorRGB(0, 0, 0)
            c.setFont(FONT_NAME, FONT_SIZE)
            c.drawString(text_x, line1_y, prod_text)
            c.drawString(text_x, line2_y, exp_text)


def generate_sticker_pdf(
    num_sheets: int,
    output_dir: str = None,
    production_date=None,
    expired_date=None,
) -> str:
    """
    Fungsi utama untuk generate PDF stiker.

    Args:
        num_sheets: Jumlah lembar
        output_dir: Direktori output (default: sesuai config aktif)
        production_date: Tanggal produksi kustom / override
        expired_date: Tanggal expired kustom / override

    Returns:
        Path ke file PDF yang dihasilkan
    """
    cfg = get_config()
    if output_dir is None:
        output_dir = cfg["OUTPUT_DIR"]

    os.makedirs(output_dir, exist_ok=True)

    p_date, e_date, is_hardcoded = resolve_dates(production_date, expired_date)

    timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"stiker_{cfg['ENV']}_{timestamp_str}_{num_sheets}lembar.pdf"
    output_path = os.path.join(output_dir, filename)

    generate_pdf(num_sheets, output_path, production_date=p_date, expired_date=e_date)

    total_stickers = num_sheets * STICKERS_PER_PAGE
    print(f"✅ PDF berhasil dibuat! [Stage: {cfg['ENV'].upper()}]")
    print(f"📄 File: {output_path}")
    print(f"📋 Jumlah lembar: {num_sheets}")
    print(f"🏷️  Total stiker: {total_stickers}")
    print(f"🔤 Font: {FONT_NAME} {FONT_SIZE}pt")
    if is_hardcoded:
        print(f"🔒 TGL PRODUKSI (HARDCODED): {format_date(p_date)}")
    else:
        print(f"📅 TGL PRODUKSI: {format_date(p_date)}")
    print(f"📅 EXPIRED DATE: {format_date(e_date)}")

    return output_path


# Test langsung
if __name__ == "__main__":
    path = generate_sticker_pdf(1)
    print(f"\nFile tersimpan di: {path}")
