# 🏷️ Bot Stiker Tanggal Produksi & Cetak Otomatis

Bot Telegram untuk otomasi cetak stiker tanggal produksi dan expired date langsung ke printer default (kertas F4, 72 label per lembar).

---

## 📋 Fitur Utama

- **Integrasi Langsung ke Printer**: Menggunakan library resmi Windows `win32print`. File tidak perlu dikirim ke chat Telegram, melainkan langsung dicetak ke Default Printer.
- **Deteksi Otomatis & Diagnostik Printer**: Jika cetak gagal, bot memberikan informasi detail penyebabnya (misal: kertas di tray habis, tinta/toner habis, paper jam/kertas macet, cover terbuka, printer offline/mati).
- **Ukuran Kertas F4 (Folio)**: Diatur langsung ke ukuran 21,59 × 33,02 cm (`DMPAPER_FOLIO = 14`), 3 kolom × 24 baris = 72 stiker/lembar (ukuran label: 6,8 cm × 1,3 cm).
- **Format Label**:
  - `TGL PRODUKSI : DD MMM YYYY`
  - `EXPIRED DATE  : DD MMM YYYY` (2 spasi sebelum titik dua)
- **Perhitungan Tanggal Otomatis & Kustom**:
  - Tanggal expired otomatis dihitung **persis 1 tahun setelah tanggal produksi** (termasuk handling kabisat 29 Feb → 28 Feb).
  - Contoh: Jika input tanggal `12-12-2012`, tanggal expired otomatis menjadi `12-12-2013`.
- **Toggle Manual / Otomatis**: Dikontrol melalui variabel boolean `IsDateOverride` di `config.py`.
- **Toggle Environment**: Boolean `IS_PRODUCTION = True/False` untuk memisahkan stage Testing dan Production.
- **Pemisahan Kredensial**: Token bot disimpan aman di `credentials/.env` dan dilindungi oleh `.gitignore`.

---

## 🖨️ Cara Kerja Integrasi Printer (`win32print`)

1. **Pre-check Kondisi Printer**: Bot memeriksa antrean dan sensor printer sebelum mencetak.
2. **Pengaturan DevMode F4**: Printer dikonfigurasikan secara otomatis untuk mencetak dalam ukuran F4 (Folio).
3. **Eksekusi Cetak Langsung**: File diteruskan ke Windows Print Spooler untuk dieksekusi secara instan.
4. **Post-check & Pelaporan**:
   - Jika berhasil: Bot mengirimkan konfirmasi nama printer, ukuran kertas F4, dan jumlah stiker.
   - Jika gagal: Bot melaporkan kendala fisik (kertas habis, tinta habis, dll.) beserta langkah perbaikannya.

---

## ⚙️ Pengaturan di `config.py`

Buka file [config.py](file:///d:/Google%20AntiGravity/tes-job-pdf/config.py):

```python
# 1. Toggle Environment (True = Production | False = Testing)
IS_PRODUCTION = False

# 2. Toggle Mode Penanggalan
# True  = Gunakan tanggal manual di bawah
# False = Otomatis real-time (hari ini & +1 tahun ke depan)
IsDateOverride = True

MANUAL_PRODUCTION_DATE = "2026-12-25"
MANUAL_EXPIRED_DATE = "2027-12-26"

# 3. Printer Tujuan (Set None untuk menggunakan Default Printer Windows)
PRINTER_NAME = None
```

---

## 📱 Daftar Perintah Bot Telegram

| Perintah | Fungsi |
|---|---|
| `5` *(angka langsung)* | **Langsung cetak 5 lembar ke printer** |
| `/cetak <jumlah>` | Cetak jumlah lembar ke printer (contoh: `/cetak 5`) |
| `/cetak <jumlah> <tgl>` | Cetak dengan tanggal produksi kustom (contoh: `/cetak 5 12-12-2012` $\rightarrow$ Expired: `12-12-2013`) |
| `/unduh <jumlah> [tgl]` | Unduh file PDF ke chat Telegram (hanya jika ingin simpan file tanpa mencetak) |
| `/info` | Periksa status koneksi printer (kertas/tinta/offline), stage, dan tanggal aktif |
| `/settanggal <tgl>` | Kunci tanggal sementara saat sesi debugging |
| `/resettanggal` | Lepas kunci tanggal dan kembali ke otomatis |
| `/help` | Panduan lengkap |

---

## 🚀 Menjalankan Bot

Pastikan dependensi terpasang:
```bash
pip install -r requirements.txt
```

Jalankan bot:
```bash
python bot.py
```
