"""
Document Service - Pemrosesan & Pengaturan Ukuran Dokumen
Mendukung:
1. Konversi dan penyesuaian ukuran halaman PDF ke berbagai ukuran kertas (F4, A4, Letter, Legal, A3, A5, Custom).
2. Konversi file gambar (JPG, PNG, JPEG, WEBP, BMP) menjadi dokumen PDF dengan ukuran kertas yang dipilih.
3. Konversi file MS Office (Word .docx/.doc, Excel .xlsx/.xls, PowerPoint .pptx/.ppt) ke PDF:
   - Prioritas 1: COM Automation jika MS Office terinstall di Windows.
   - Prioritas 2 (Fallback): Konverter Pure Python (ReportLab + ZipFile + XML) sehingga bekerja 100% pada sistem TANPA MS Office.
4. Preview (thumbnail) halaman dokumen untuk persetujuan user sebelum cetak.
5. Menjaga proporsi (aspect ratio) dokumen dengan margin aman agar tidak terpotong oleh fisik printer.
"""

import os
import io
import zipfile
import logging
import tempfile
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape
from typing import Tuple, Dict, Any, Optional, List

logger = logging.getLogger("DocumentService")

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

# Ekstensi file yang didukung beserta tipenya
SUPPORTED_EXTENSIONS = {
    # PDF
    ".pdf": "PDF",
    # Gambar
    ".jpg": "IMAGE",
    ".jpeg": "IMAGE",
    ".png": "IMAGE",
    ".webp": "IMAGE",
    ".bmp": "IMAGE",
    # MS Word
    ".docx": "WORD",
    ".doc": "WORD",
    # MS Excel
    ".xlsx": "EXCEL",
    ".xls": "EXCEL",
    # MS PowerPoint
    ".pptx": "POWERPOINT",
    ".ppt": "POWERPOINT",
}

# Tipe file yang memerlukan preview sebelum cetak (bukan gambar/pdf/word)
PREVIEW_REQUIRED_TYPES = {"EXCEL", "POWERPOINT"}

# Deskripsi jenis file untuk pesan bot
FILE_TYPE_DESCRIPTIONS = {
    "PDF": "Dokumen PDF",
    "IMAGE": "File Gambar",
    "WORD": "Dokumen MS Word",
    "EXCEL": "Spreadsheet MS Excel",
    "POWERPOINT": "Presentasi MS PowerPoint",
}


def get_paper_spec(paper_name: str) -> Dict[str, Any]:
    """Mengambil spesifikasi ukuran kertas berdasarkan kode nama (case-insensitive)."""
    key = paper_name.strip().upper()
    if key in PAPER_SIZES:
        return PAPER_SIZES[key]
    for k, v in PAPER_SIZES.items():
        if k in key or key in v["name"].upper():
            return v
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
    """Memeriksa apakah ekstensi file didukung untuk dicetak atau dikonversi."""
    ext = os.path.splitext(filename)[1].lower()
    return ext in SUPPORTED_EXTENSIONS


def get_file_type(filename: str) -> str:
    """Mendapatkan tipe file: 'PDF', 'IMAGE', 'WORD', 'EXCEL', 'POWERPOINT', atau 'UNKNOWN'."""
    ext = os.path.splitext(filename)[1].lower()
    return SUPPORTED_EXTENSIONS.get(ext, "UNKNOWN")


def get_file_type_description(filename: str) -> str:
    """Mendapatkan deskripsi tipe file yang ramah dibaca."""
    ftype = get_file_type(filename)
    return FILE_TYPE_DESCRIPTIONS.get(ftype, "File Dokumen")


def needs_preview(filename: str) -> bool:
    """
    Menentukan apakah tipe file memerlukan preview sebelum dicetak.
    File yang BUKAN gambar, PDF, atau MS Word perlu preview (Excel, PowerPoint).
    """
    ftype = get_file_type(filename)
    return ftype in PREVIEW_REQUIRED_TYPES


def is_office_file(filename: str) -> bool:
    """Memeriksa apakah file merupakan dokumen MS Office (Word, Excel, PowerPoint)."""
    ftype = get_file_type(filename)
    return ftype in ("WORD", "EXCEL", "POWERPOINT")


# ==============================================================
# PURE PYTHON CONVERTERS (STANDALONE - TANPA MS OFFICE)
# ==============================================================

def _pure_python_docx_to_pdf(input_path: str, output_pdf_path: str) -> str:
    """Konversi .docx ke PDF menggunakan pure Python (ReportLab) tanpa MS Office."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

    styles = getSampleStyleSheet()
    normal_style = ParagraphStyle(
        'DocxNormal',
        parent=styles['Normal'],
        fontSize=10.5,
        leading=14,
        textColor=colors.HexColor('#1a1a1a'),
    )
    heading1_style = ParagraphStyle(
        'DocxHeading1',
        parent=styles['Heading1'],
        fontSize=16,
        leading=20,
        textColor=colors.HexColor('#0f172a'),
        spaceAfter=8,
    )
    heading2_style = ParagraphStyle(
        'DocxHeading2',
        parent=styles['Heading2'],
        fontSize=13,
        leading=16,
        textColor=colors.HexColor('#1e293b'),
        spaceAfter=6,
    )

    story = []

    # Coba gunakan python-docx jika terpasang
    loaded_via_docx = False
    try:
        import docx
        doc = docx.Document(input_path)
        for p in doc.paragraphs:
            text = p.text.strip()
            if not text:
                story.append(Spacer(1, 4))
                continue
            if p.style and "Heading 1" in p.style.name:
                story.append(Paragraph(escape(text), heading1_style))
            elif p.style and "Heading 2" in p.style.name:
                story.append(Paragraph(escape(text), heading2_style))
            else:
                runs_html = []
                for r in p.runs:
                    r_text = escape(r.text)
                    if r.bold and r.italic:
                        r_text = f"<b><i>{r_text}</i></b>"
                    elif r.bold:
                        r_text = f"<b>{r_text}</b>"
                    elif r.italic:
                        r_text = f"<i>{r_text}</i>"
                    runs_html.append(r_text)
                story.append(Paragraph("".join(runs_html) or escape(text), normal_style))
                story.append(Spacer(1, 4))

        for tbl in doc.tables:
            table_data = []
            for row in tbl.rows:
                row_data = [Paragraph(escape(cell.text.strip()) or "-", normal_style) for cell in row.cells]
                table_data.append(row_data)
            if table_data:
                t = Table(table_data, repeatRows=1)
                t.setStyle(TableStyle([
                    ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#cbd5e1')),
                    ('VALIGN', (0,0), (-1,-1), 'TOP'),
                    ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#f1f5f9')),
                ]))
                story.append(t)
                story.append(Spacer(1, 8))
        loaded_via_docx = True
    except Exception:
        pass

    # Fallback jika python-docx tidak ada atau gagal: parse XML Word bawaan zipfile
    if not loaded_via_docx:
        try:
            with zipfile.ZipFile(input_path, 'r') as z:
                xml_content = z.read('word/document.xml')
                tree = ET.fromstring(xml_content)
                w_ns = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'

                # Cari semua paragraf dan tabel
                for body_child in tree.iter(f'{{{w_ns}}}body'):
                    for el in body_child:
                        tag = el.tag.split('}')[-1]
                        if tag == 'p':
                            p_parts = []
                            for r in el.iter(f'{{{w_ns}}}r'):
                                is_b = r.find(f'{{{w_ns}}}rPr/{{{w_ns}}}b') is not None
                                is_i = r.find(f'{{{w_ns}}}rPr/{{{w_ns}}}i') is not None
                                t_el = r.find(f'{{{w_ns}}}t')
                                if t_el is not None and t_el.text:
                                    txt = escape(t_el.text)
                                    if is_b and is_i:
                                        txt = f"<b><i>{txt}</i></b>"
                                    elif is_b:
                                        txt = f"<b>{txt}</b>"
                                    elif is_i:
                                        txt = f"<i>{txt}</i>"
                                    p_parts.append(txt)
                            line = "".join(p_parts).strip()
                            if line:
                                story.append(Paragraph(line, normal_style))
                                story.append(Spacer(1, 4))
                            else:
                                story.append(Spacer(1, 4))

                        elif tag == 'tbl':
                            table_rows = []
                            for tr in el.iter(f'{{{w_ns}}}tr'):
                                row_cells = []
                                for tc in tr.iter(f'{{{w_ns}}}tc'):
                                    c_texts = []
                                    for t_el in tc.iter(f'{{{w_ns}}}t'):
                                        if t_el.text:
                                            c_texts.append(escape(t_el.text))
                                    row_cells.append(Paragraph(" ".join(c_texts) or "-", normal_style))
                                if row_cells:
                                    table_rows.append(row_cells)
                            if table_rows:
                                t = Table(table_rows, repeatRows=1)
                                t.setStyle(TableStyle([
                                    ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#cbd5e1')),
                                    ('VALIGN', (0,0), (-1,-1), 'TOP'),
                                    ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#f1f5f9')),
                                ]))
                                story.append(t)
                                story.append(Spacer(1, 8))
        except Exception as e:
            logger.error(f"Gagal parse document.xml DOCX: {e}")

    if not story:
        story.append(Paragraph(f"<b>Dokumen Word:</b> {os.path.basename(input_path)}", heading2_style))
        story.append(Paragraph("<i>(Tidak ada konten teks yang dapat diekstrak)</i>", normal_style))

    doc_pdf = SimpleDocTemplate(
        output_pdf_path,
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=36,
        bottomMargin=36,
    )
    doc_pdf.build(story)
    return output_pdf_path


def _pure_python_xlsx_to_pdf(input_path: str, output_pdf_path: str) -> str:
    """Konversi .xlsx ke PDF menggunakan pure Python (ReportLab) tanpa MS Office."""
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib import colors
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        'XlsxTitle',
        parent=styles['Heading2'],
        fontSize=12,
        leading=15,
        textColor=colors.HexColor('#1e40af'),
        spaceAfter=6,
    )
    cell_style = ParagraphStyle(
        'XlsxCell',
        parent=styles['Normal'],
        fontSize=8,
        leading=10,
        textColor=colors.HexColor('#1f2937'),
    )
    header_cell_style = ParagraphStyle(
        'XlsxHeaderCell',
        parent=styles['Normal'],
        fontSize=8,
        leading=10,
        fontName='Helvetica-Bold',
        textColor=colors.whitesmoke,
    )

    story = []

    # 1. Baca shared strings
    shared_strings = []
    try:
        with zipfile.ZipFile(input_path, 'r') as z:
            if 'xl/sharedStrings.xml' in z.namelist():
                sst_xml = z.read('xl/sharedStrings.xml')
                sst_tree = ET.fromstring(sst_xml)
                s_ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
                for si in sst_tree.iter(f'{{{s_ns}}}si'):
                    text = "".join(t.text for t in si.iter(f'{{{s_ns}}}t') if t.text)
                    shared_strings.append(text)
    except Exception:
        pass

    # 2. Baca daftar sheet
    sheets = []
    try:
        with zipfile.ZipFile(input_path, 'r') as z:
            if 'xl/workbook.xml' in z.namelist():
                wb_xml = z.read('xl/workbook.xml')
                wb_tree = ET.fromstring(wb_xml)
                s_ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
                for s in wb_tree.iter(f'{{{s_ns}}}sheet'):
                    sheets.append(s.attrib.get('name', f"Sheet{len(sheets)+1}"))

            sheet_files = [f for f in z.namelist() if f.startswith('xl/worksheets/sheet') and f.endswith('.xml')]
            sheet_files.sort()

            for idx, s_file in enumerate(sheet_files):
                sheet_name = sheets[idx] if idx < len(sheets) else f"Sheet {idx+1}"
                s_xml = z.read(s_file)
                s_tree = ET.fromstring(s_xml)
                s_ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'

                rows_data = []
                max_cols = 0
                for row_el in s_tree.iter(f'{{{s_ns}}}row'):
                    row_vals = {}
                    for c in row_el.iter(f'{{{s_ns}}}c'):
                        ref = c.attrib.get('r', '')
                        t_type = c.attrib.get('t', '')
                        v_el = c.find(f'{{{s_ns}}}v')
                        val_str = ""
                        if v_el is not None and v_el.text:
                            if t_type == 's' and v_el.text.isdigit():
                                s_idx = int(v_el.text)
                                val_str = shared_strings[s_idx] if s_idx < len(shared_strings) else v_el.text
                            elif t_type == 'b':
                                val_str = "TRUE" if v_el.text == '1' else "FALSE"
                            else:
                                val_str = v_el.text
                        elif t_type == 'inlineStr':
                            is_el = c.find(f'{{{s_ns}}}is/{{{s_ns}}}t')
                            if is_el is not None and is_el.text:
                                val_str = is_el.text

                        col_letters = "".join(filter(str.isalpha, ref)).upper()
                        col_idx = 0
                        for char in col_letters:
                            col_idx = col_idx * 26 + (ord(char) - ord('A') + 1)
                        col_idx = max(0, col_idx - 1)
                        row_vals[col_idx] = val_str
                        if col_idx + 1 > max_cols:
                            max_cols = col_idx + 1

                    if row_vals:
                        rows_data.append(row_vals)

                if rows_data:
                    usable_cols = min(max_cols, 16)
                    formatted_table = []
                    for r_idx, r_dict in enumerate(rows_data[:200]):
                        row_cells = []
                        for c_idx in range(usable_cols):
                            cell_val = str(r_dict.get(c_idx, "")).strip()
                            st = header_cell_style if r_idx == 0 else cell_style
                            row_cells.append(Paragraph(escape(cell_val) or "-", st))
                        formatted_table.append(row_cells)

                    if formatted_table:
                        story.append(Paragraph(f"<b>📊 Lembar Kerja: {escape(sheet_name)}</b>", title_style))
                        story.append(Spacer(1, 4))

                        page_w = landscape(A4)[0] - 40
                        col_w = max(45, page_w / usable_cols)
                        t = Table(formatted_table, colWidths=[col_w] * usable_cols, repeatRows=1)
                        t.setStyle(TableStyle([
                            ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#1e3a8a')),
                            ('TEXTCOLOR', (0,0), (-1,0), colors.whitesmoke),
                            ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#cbd5e1')),
                            ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, colors.HexColor('#f8fafc')]),
                            ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
                        ]))
                        story.append(t)
                        story.append(Spacer(1, 14))
    except Exception as e:
        logger.error(f"Error parse XLSX XML: {e}")

    if not story:
        story.append(Paragraph(f"<b>Spreadsheet Excel:</b> {os.path.basename(input_path)}", title_style))
        story.append(Paragraph("<i>(Tidak ada data tabel yang dapat dibaca)</i>", cell_style))

    doc_pdf = SimpleDocTemplate(
        output_pdf_path,
        pagesize=landscape(A4),
        leftMargin=20,
        rightMargin=20,
        topMargin=20,
        bottomMargin=20,
    )
    doc_pdf.build(story)
    return output_pdf_path


def _pure_python_pptx_to_pdf(input_path: str, output_pdf_path: str) -> str:
    """Konversi .pptx ke PDF menggunakan pure Python (ReportLab Canvas) tanpa MS Office."""
    from reportlab.pdfgen import canvas
    from reportlab.lib import colors

    slide_w, slide_h = 720, 405  # Rasio 16:9
    c = canvas.Canvas(output_pdf_path, pagesize=(slide_w, slide_h))

    slides_found = 0
    try:
        with zipfile.ZipFile(input_path, 'r') as z:
            slide_files = [f for f in z.namelist() if f.startswith('ppt/slides/slide') and f.endswith('.xml')]
            slide_files.sort(key=lambda x: int("".join(filter(str.isdigit, x)) or "0"))

            for idx, s_file in enumerate(slide_files, 1):
                slides_found += 1
                xml_data = z.read(s_file)
                tree = ET.fromstring(xml_data)

                # Background slide
                c.setFillColor(colors.HexColor("#f8fafc"))
                c.rect(0, 0, slide_w, slide_h, fill=True, stroke=False)

                # Header bar
                c.setFillColor(colors.HexColor("#0f172a"))
                c.rect(0, slide_h - 48, slide_w, 48, fill=True, stroke=False)

                # Ekstrak paragraf
                paragraphs = []
                d_ns = 'http://schemas.openxmlformats.org/drawingml/2006/main'
                for p_el in tree.iter(f'{{{d_ns}}}p'):
                    p_txt = "".join(t.text for t in p_el.iter(f'{{{d_ns}}}t') if t.text).strip()
                    if p_txt:
                        paragraphs.append(p_txt)

                title = paragraphs[0] if paragraphs else f"Slide {idx}"
                body = paragraphs[1:] if len(paragraphs) > 1 else []

                # Render judul slide
                c.setFillColor(colors.white)
                c.setFont("Helvetica-Bold", 13)
                c.drawString(25, slide_h - 30, title[:70])

                # Render isi slide
                c.setFillColor(colors.HexColor("#334155"))
                c.setFont("Helvetica", 10.5)
                y_pos = slide_h - 75

                for b_text in body[:10]:
                    if y_pos < 50:
                        break
                    words = b_text.split()
                    line = "• "
                    for w in words:
                        if c.stringWidth(line + w + " ", "Helvetica", 10.5) > (slide_w - 60):
                            c.drawString(30, y_pos, line)
                            y_pos -= 15
                            line = "  " + w + " "
                        else:
                            line += w + " "
                    c.drawString(30, y_pos, line)
                    y_pos -= 18

                # Footer nomor slide
                c.setFont("Helvetica", 8.5)
                c.setFillColor(colors.HexColor("#94a3b8"))
                c.drawString(25, 14, f"{os.path.basename(input_path)}")
                c.drawRightString(slide_w - 25, 14, f"Slide {idx} dari {len(slide_files)}")

                c.showPage()
    except Exception as e:
        logger.error(f"Error parse PPTX XML: {e}")

    if slides_found == 0:
        c.drawString(50, slide_h / 2, "Presentasi PowerPoint kosong atau tidak terbaca.")
        c.showPage()

    c.save()
    return output_pdf_path


# ==============================================================
# ROUTER KONVERSI OFFICE KE PDF (HYBRID: COM -> PURE PYTHON)
# ==============================================================

def convert_word_to_pdf(input_path: str, output_pdf_path: str) -> str:
    """
    Konversi Word ke PDF:
    Mencoba COM Automation terlebih dahulu jika MS Office terinstall.
    Jika gagal atau tidak ada MS Office, otomatis menggunakan pure Python converter.
    """
    ext = os.path.splitext(input_path)[1].lower()
    # Coba COM jika Windows
    if os.name == 'nt':
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            word = None
            doc = None
            try:
                word = win32com.client.DispatchEx("Word.Application")
                word.Visible = False
                word.DisplayAlerts = False
                abs_in = os.path.abspath(input_path)
                abs_out = os.path.abspath(output_pdf_path)
                doc = word.Documents.Open(abs_in, ReadOnly=True)
                doc.SaveAs2(abs_out, FileFormat=17)
                logger.info(f"Word -> PDF via COM sukses: {os.path.basename(input_path)}")
                return abs_out
            finally:
                if doc:
                    try: doc.Close(SaveChanges=False)
                    except Exception: pass
                if word:
                    try: word.Quit()
                    except Exception: pass
                pythoncom.CoUninitialize()
        except Exception as e:
            logger.info(f"Word COM tidak tersedia ({e}), beralih ke pure Python converter.")

    # Pure Python converter (.docx)
    if ext == ".docx":
        return _pure_python_docx_to_pdf(input_path, output_pdf_path)
    else:
        # Jika .doc lama dan tanpa COM, coba pure python atau laporkan
        try:
            return _pure_python_docx_to_pdf(input_path, output_pdf_path)
        except Exception:
            raise RuntimeError(f"File {os.path.basename(input_path)} adalah format Word .doc lama. Harap simpan sebagai .docx.")


def convert_excel_to_pdf(input_path: str, output_pdf_path: str) -> str:
    """
    Konversi Excel ke PDF:
    Mencoba COM Automation terlebih dahulu jika MS Office terinstall.
    Jika gagal atau tidak ada MS Office, otomatis menggunakan pure Python converter.
    """
    ext = os.path.splitext(input_path)[1].lower()
    if os.name == 'nt':
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            excel = None
            wb = None
            try:
                excel = win32com.client.DispatchEx("Excel.Application")
                excel.Visible = False
                excel.DisplayAlerts = False
                abs_in = os.path.abspath(input_path)
                abs_out = os.path.abspath(output_pdf_path)
                wb = excel.Workbooks.Open(abs_in, ReadOnly=True)
                wb.ExportAsFixedFormat(Type=0, Filename=abs_out, Quality=0)
                logger.info(f"Excel -> PDF via COM sukses: {os.path.basename(input_path)}")
                return abs_out
            finally:
                if wb:
                    try: wb.Close(SaveChanges=False)
                    except Exception: pass
                if excel:
                    try: excel.Quit()
                    except Exception: pass
                pythoncom.CoUninitialize()
        except Exception as e:
            logger.info(f"Excel COM tidak tersedia ({e}), beralih ke pure Python converter.")

    if ext == ".xlsx":
        return _pure_python_xlsx_to_pdf(input_path, output_pdf_path)
    else:
        try:
            return _pure_python_xlsx_to_pdf(input_path, output_pdf_path)
        except Exception:
            raise RuntimeError(f"File {os.path.basename(input_path)} adalah format Excel .xls lama. Harap simpan sebagai .xlsx.")


def convert_powerpoint_to_pdf(input_path: str, output_pdf_path: str) -> str:
    """
    Konversi PowerPoint ke PDF:
    Mencoba COM Automation terlebih dahulu jika MS Office terinstall.
    Jika gagal atau tidak ada MS Office, otomatis menggunakan pure Python converter.
    """
    ext = os.path.splitext(input_path)[1].lower()
    if os.name == 'nt':
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            ppt = None
            presentation = None
            try:
                ppt = win32com.client.DispatchEx("PowerPoint.Application")
                abs_in = os.path.abspath(input_path)
                abs_out = os.path.abspath(output_pdf_path)
                presentation = ppt.Presentations.Open(abs_in, ReadOnly=True, WithWindow=False)
                presentation.SaveAs(abs_out, FileFormat=32)
                logger.info(f"PowerPoint -> PDF via COM sukses: {os.path.basename(input_path)}")
                return abs_out
            finally:
                if presentation:
                    try: presentation.Close()
                    except Exception: pass
                if ppt:
                    try: ppt.Quit()
                    except Exception: pass
                pythoncom.CoUninitialize()
        except Exception as e:
            logger.info(f"PowerPoint COM tidak tersedia ({e}), beralih ke pure Python converter.")

    if ext == ".pptx":
        return _pure_python_pptx_to_pdf(input_path, output_pdf_path)
    else:
        try:
            return _pure_python_pptx_to_pdf(input_path, output_pdf_path)
        except Exception:
            raise RuntimeError(f"File {os.path.basename(input_path)} adalah format PowerPoint .ppt lama. Harap simpan sebagai .pptx.")


def convert_office_to_pdf(input_path: str, output_pdf_path: str) -> Tuple[str, str]:
    """Router konversi dokumen Office."""
    ftype = get_file_type(input_path)
    if ftype == "WORD":
        result = convert_word_to_pdf(input_path, output_pdf_path)
        return result, "Dokumen MS Word"
    elif ftype == "EXCEL":
        result = convert_excel_to_pdf(input_path, output_pdf_path)
        return result, "Spreadsheet MS Excel"
    elif ftype == "POWERPOINT":
        result = convert_powerpoint_to_pdf(input_path, output_pdf_path)
        return result, "Presentasi MS PowerPoint"
    else:
        raise ValueError(f"File bukan tipe MS Office: {os.path.basename(input_path)}")


# ==============================================================
# PREVIEW / THUMBNAIL GENERATION
# ==============================================================

def generate_preview_image(
    pdf_path: str,
    output_image_path: str,
    page_index: int = 0,
    dpi: int = 150,
    max_pages: int = 2,
) -> Tuple[str, int]:
    """
    Membuat gambar preview (thumbnail) dari halaman-halaman awal file PDF menggunakan PyMuPDF.
    Jika file memiliki lebih dari 1 halaman, 2 halaman awal digabung untuk dilihat sekilas.

    Returns:
        (output_image_path, total_pages_in_pdf)
    """
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz

    os.makedirs(os.path.dirname(os.path.abspath(output_image_path)), exist_ok=True)
    doc = fitz.open(pdf_path)
    total_pages = len(doc)

    try:
        pages_to_render = min(max_pages, total_pages)
        images = []
        zoom = dpi / 72.0
        mat = fitz.Matrix(zoom, zoom)

        for i in range(page_index, page_index + pages_to_render):
            if i >= total_pages:
                break
            page = doc[i]
            pix = page.get_pixmap(matrix=mat, alpha=False)
            images.append(pix)

        if len(images) == 1:
            images[0].save(output_image_path)
        else:
            from PIL import Image
            pil_images = []
            for pix in images:
                img_data = pix.tobytes("png")
                pil_images.append(Image.open(io.BytesIO(img_data)))

            total_height = sum(img.height for img in pil_images) + (len(pil_images) - 1) * 10
            max_width = max(img.width for img in pil_images)
            combined = Image.new("RGB", (max_width, total_height), color=(220, 225, 230))

            y_offset = 0
            for img in pil_images:
                # Center horizontally
                x_offset = (max_width - img.width) // 2
                combined.paste(img, (x_offset, y_offset))
                y_offset += img.height + 10

            combined.save(output_image_path, "PNG")

        return output_image_path, total_pages
    finally:
        doc.close()


# ==============================================================
# RESIZE PDF KE UKURAN KERTAS TARGET
# ==============================================================

def resize_pdf_to_paper(
    input_pdf_path: str,
    output_pdf_path: str,
    paper_size_key: str = "F4",
    margin_mm: float = 6.0,
) -> Tuple[str, int]:
    """Menyesuaikan ukuran setiap halaman PDF ke target ukuran kertas menggunakan PyMuPDF."""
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

            if is_landscape:
                target_w = max(base_w_pt, base_h_pt)
                target_h = min(base_w_pt, base_h_pt)
            else:
                target_w = min(base_w_pt, base_h_pt)
                target_h = max(base_w_pt, base_h_pt)

            new_page = doc_out.new_page(width=target_w, height=target_h)
            printable_rect = fitz.Rect(
                margin_pt,
                margin_pt,
                target_w - margin_pt,
                target_h - margin_pt,
            )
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
    """Mengonversi file gambar ke PDF dengan ukuran kertas yang ditentukan."""
    from reportlab.pdfgen import canvas
    from reportlab.lib.utils import ImageReader

    spec = get_paper_spec(paper_size_key)
    base_w_pt = spec["width_pt"]
    base_h_pt = spec["length_pt"]
    margin_pt = margin_mm * MM_TO_PT

    img_reader = ImageReader(input_img_path)
    orig_w, orig_h = img_reader.getSize()

    is_landscape = orig_w > orig_h
    if is_landscape:
        page_w = max(base_w_pt, base_h_pt)
        page_h = min(base_w_pt, base_h_pt)
    else:
        page_w = min(base_w_pt, base_h_pt)
        page_h = max(base_w_pt, base_h_pt)

    avail_w = page_w - (2 * margin_pt)
    avail_h = page_h - (2 * margin_pt)
    scale = min(avail_w / orig_w, avail_h / orig_h)
    draw_w = orig_w * scale
    draw_h = orig_h * scale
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


# ==============================================================
# ALL-IN-ONE PREPARATION & CONVERSION
# ==============================================================

def prepare_document_for_print(
    input_file_path: str,
    output_pdf_path: str,
    paper_size_key: str = "A4",
) -> Tuple[str, int, str]:
    """
    Fungsi all-in-one untuk menyiapkan dokumen/gambar/office agar siap dicetak sesuai ukuran kertas.
    """
    os.makedirs(os.path.dirname(os.path.abspath(output_pdf_path)), exist_ok=True)
    file_type = get_file_type(input_file_path)

    if file_type == "PDF":
        out_path, pages = resize_pdf_to_paper(input_file_path, output_pdf_path, paper_size_key)
        return out_path, pages, "Dokumen PDF"

    elif file_type == "IMAGE":
        out_path, pages = convert_image_to_paper_pdf(input_file_path, output_pdf_path, paper_size_key)
        return out_path, pages, "File Gambar"

    elif file_type in ("WORD", "EXCEL", "POWERPOINT"):
        base_name = os.path.splitext(os.path.basename(output_pdf_path))[0]
        intermediate_dir = os.path.dirname(os.path.abspath(output_pdf_path))
        intermediate_pdf = os.path.join(intermediate_dir, f"_intermediate_{base_name}.pdf")

        try:
            pdf_result, type_desc = convert_office_to_pdf(input_file_path, intermediate_pdf)
            out_path, pages = resize_pdf_to_paper(intermediate_pdf, output_pdf_path, paper_size_key)
            return out_path, pages, type_desc
        finally:
            if os.path.isfile(intermediate_pdf):
                try: os.remove(intermediate_pdf)
                except Exception: pass

    else:
        raise ValueError(f"Tipe file tidak didukung: {os.path.basename(input_file_path)}")


def convert_to_pdf_only(input_file_path: str, output_pdf_path: str) -> Tuple[str, int, str]:
    """
    Konversi file apapun yang didukung ke PDF tanpa resize ke ukuran kertas printer.
    Digunakan untuk fitur /unduh dan /convert.
    """
    os.makedirs(os.path.dirname(os.path.abspath(output_pdf_path)), exist_ok=True)
    file_type = get_file_type(input_file_path)

    if file_type == "PDF":
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz
        import shutil

        doc = fitz.open(input_file_path)
        total_pages = len(doc)
        doc.close()

        if os.path.abspath(input_file_path) != os.path.abspath(output_pdf_path):
            shutil.copy2(input_file_path, output_pdf_path)
        return output_pdf_path, total_pages, "Dokumen PDF"

    elif file_type == "IMAGE":
        out_path, pages = convert_image_to_paper_pdf(input_file_path, output_pdf_path, "A4")
        return out_path, pages, "File Gambar"

    elif file_type in ("WORD", "EXCEL", "POWERPOINT"):
        pdf_result, type_desc = convert_office_to_pdf(input_file_path, output_pdf_path)
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz
        doc = fitz.open(pdf_result)
        total_pages = len(doc)
        doc.close()
        return pdf_result, total_pages, type_desc

    else:
        raise ValueError(f"Tipe file tidak didukung untuk konversi PDF: {os.path.basename(input_file_path)}")


def merge_multiple_files_to_pdf(
    input_file_paths: List[str],
    output_pdf_path: str,
    paper_size_key: str = "A4",
) -> Tuple[str, int]:
    """
    Menggabungkan beberapa file (gambar, dokumen PDF, atau Office) menjadi satu file PDF tunggal.
    Setiap file/gambar akan dijadikan halaman PDF berurutan.

    Returns:
        (output_pdf_path, total_pages)
    """
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz

    os.makedirs(os.path.dirname(os.path.abspath(output_pdf_path)), exist_ok=True)
    merged_doc = fitz.open()
    temp_pdfs = []

    try:
        for idx, file_path in enumerate(input_file_paths):
            if not os.path.isfile(file_path):
                continue
            ftype = get_file_type(file_path)
            
            # Buat temp PDF untuk masing-masing file
            temp_pdf = f"{output_pdf_path}_part_{idx}.pdf"
            temp_pdfs.append(temp_pdf)

            if ftype == "IMAGE":
                convert_image_to_paper_pdf(file_path, temp_pdf, paper_size_key=paper_size_key)
            elif ftype == "PDF":
                resize_pdf_to_paper(file_path, temp_pdf, paper_size_key=paper_size_key)
            else:
                prepare_document_for_print(file_path, temp_pdf, paper_size_key=paper_size_key)

            # Sisipkan ke merged_doc
            part_doc = fitz.open(temp_pdf)
            merged_doc.insert_pdf(part_doc)
            part_doc.close()

        total_pages = len(merged_doc)
        merged_doc.save(output_pdf_path)
        return output_pdf_path, total_pages
    finally:
        merged_doc.close()
        for t in temp_pdfs:
            if os.path.isfile(t):
                try:
                    os.remove(t)
                except Exception:
                    pass

