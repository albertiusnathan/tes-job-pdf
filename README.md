# 🏷️ Bot Stiker Tanggal Produksi & Cetak Dokumen Otomatis

Bot Telegram untuk otomasi cetak stiker tanggal produksi (kertas F4, 72 label per lembar) dan **pencetakan berbagai jenis file dokumen lain (PDF, Gambar)** langsung ke printer default dengan pengaturan ukuran kertas dinamis serta sistem logging lengkap.

---

## 📋 Fitur Utama

- **Integrasi Langsung ke Printer (`win32print`)**: File otomatis diproses dan dikirim ke Windows Print Spooler untuk dieksekusi seketika ke Default Printer tanpa harus dibuka manual.
- **Deteksi Otomatis & Diagnostik Printer**: Jika cetak gagal, bot memberikan informasi detail penyebabnya (misal: kertas di tray habis, tinta/toner habis, paper jam/kertas macet, cover terbuka, printer offline/mati).
- **Cetak File Lain Selain Stiker**: Kirim file dokumen (**PDF**) atau gambar (**JPG, JPEG, PNG, WEBP, BMP**) langsung ke bot.
- **Pengaturan Ukuran Dokumen Dinamis**:
  - Pilihan ukuran kertas didukung langsung: **F4 (Folio 215,9 × 330,2 mm)**, **A4 (210,0 × 297,0 mm)**, **Letter**, **Legal**, **A5**, dan **A3**.
  - Dilengkapi antarmuka tombol interaktif (*Inline Keyboard*) untuk memilih ukuran dan jumlah copy dalam 1 klik.
  - Dukungan caption cepat saat kirim file (contoh: caption `A4` atau `F4 2` langsung mencetak 2 lembar F4).
- **Sistem Logging Terstruktur**:
  - **History Input Telegram**: Mencatat setiap perintah, teks, upload file, dan callback button dari pengguna (`logs/telegram_inputs.log`).
  - **History File yang Diprint**: Mencatat detail setiap pencetakan (nama file, tipe dokumen, ukuran kertas, jumlah copy, nama printer, status sukses/gagal, dan pesan error) (`logs/print_history.log`).
  - **History Error Aplikasi**: Mencatat semua exception, kegagalan sensor printer, dan error sistem dengan stack trace lengkap (`logs/app_errors.log`).
  - Perintah langsung di Telegram untuk memantau log: `/riwayat`, `/logerror`, dan `/exportlogs`.
- **Cetak Dokumen Terakhir Tanpa Upload Ulang (`/printlatest`)**: Jika proses pencetakan terakhir gagal (misal printer mati, offline, atau kehabisan kertas), pengguna dapat mencetak ulang dokumen tersebut kapan saja tanpa perlu mengunggah ulang file. Bot juga menyertakan tombol interaktif `[🔁 Cetak Ulang Dokumen Terakhir]` pada pesan error.
- **Riwayat File Dokumen (`/filehistory`)**: Menampilkan daftar nama file dan waktu cetak secara rapi. Pengguna dapat langsung mencetak ulang file apapun dari riwayat cukup dengan menekan tombol nomor urutan dokumen atau mengetik `/printfile <nomor>`.
- **Pembersihan Riwayat (`/clearhistory`)**:
  - **Otomatis**: Seluruh riwayat dan file fisik yang berusia lebih dari 7 hari otomatis dibersihkan oleh sistem sesuai urutan kronologis untuk menjaga ruang penyimpanan tetap bersih.
  - **By Input (Manual)**: Pengguna dapat menghapus riwayat berdasarkan nomor urutan (order), contoh: `/clearhistory 1`, range `/clearhistory 1-10`, daftar `/clearhistory 1, 3, 5`, atau seluruhnya `/clearhistory all`. File fisik dokumen terkait di server langsung dihapus dari disk.
- **Cetak Stiker Tanggal Produksi**:
  - Ukuran kertas F4 (Folio), 3 kolom × 24 baris = 72 stiker/lembar (ukuran label: 6,8 cm × 1,3 cm).
  - Format: `TGL PRODUKSI : DD MMM YYYY` dan `EXPIRED DATE  : DD MMM YYYY`.
  - Tanggal expired otomatis persis 1 tahun setelah tanggal produksi (handling kabisat 29 Feb).
- **Pemisahan Kredensial & Stage**: Stage Testing vs Production dikontrol via boolean di `config.py`.

---

## 📁 Struktur Sistem Logging (`logs/`)

Sistem pencatatan terpusat menggunakan file berotasi otomatis (*RotatingFileHandler*, maks 5 MB per file):

| File Log | Deskripsi Catatan |
|---|---|
| `logs/telegram_inputs.log` | Seluruh aktivitas input user (command, teks, angka, dokumen, callback menu, status otorisasi) |
| `logs/print_history.log` | Riwayat seluruh file yang dikirim ke printer (stiker maupun file luar, ukuran kertas, jumlah copy, hasil cetak) |
| `logs/app_errors.log` | Catatan error teknis aplikasi, exception, kendala spooler, atau printer offline |
| `logs/app.log` | Log umum debug aplikasi |

---

## 📄 Cara Mencetak File Lain Selain Stiker

1. **Cara 1: Lewat Menu Interaktif (Mudah & Visual)**
   - Kirim file PDF atau foto dokumen ke chat Telegram.
   - Bot otomatis memunculkan tombol pilihan ukuran kertas:
     ```
     [ F4 (Folio) ]   [ A4 (Standar) ]
     [ Letter ]       [ Legal ]
     [ A5 ]           [ A3 ]
     [ ➖ ]  1 Copy  [ ➕ ]
     [ 🖨️ Cetak Sekarang ]  [ ❌ Batalkan ]
     ```
   - Pilih ukuran yang diinginkan, atur copy, dan klik **Cetak Sekarang**.

2. **Cara 2: Lewat Caption Cepat**
   - Kirim file dengan caption nama ukuran kertas:
     - `A4` $\rightarrow$ langsung dicetak ukuran A4 (1 copy).
     - `F4 2` $\rightarrow$ langsung dicetak ukuran F4 (2 copy).
     - `Legal 3` $\rightarrow$ langsung dicetak ukuran Legal (3 copy).

---

## ⚙️ Pengaturan di `config.py`

Buka file [config.py](file:///f:/Google%20Antigravity/tes-job-pdf/config.py):

```python
# 1. Toggle Environment (True = Production | False = Testing)
IS_PRODUCTION = False

# 2. Toggle Mode Penanggalan Stiker
# True  = Gunakan tanggal manual di bawah
# False = Otomatis real-time (hari ini & +1 tahun ke depan)
IsDateOverride = False

MANUAL_PRODUCTION_DATE = "2026-12-25"
MANUAL_EXPIRED_DATE = "2027-12-26"

# 3. Printer Tujuan (Set None untuk menggunakan Default Printer Windows)
PRINTER_NAME = None
```

---

## 📱 Daftar Perintah Bot Telegram

| Perintah | Fungsi |
|---|---|
| `5` *(angka langsung)* | **Langsung cetak 5 lembar stiker ke printer** |
| `/cetak <jumlah>` | Cetak jumlah lembar stiker ke printer (contoh: `/cetak 5`) |
| `/cetak <jumlah> <tgl>` | Cetak stiker dengan tanggal kustom (contoh: `/cetak 5 12-12-2012`) |
| `/cetakfile` | Panduan mencetak dokumen / gambar lain & pilihan ukuran |
| `/convert` | **Konversi file ke PDF** (reply dokumen / kirim dengan caption `/convert`) |
| `/unduh <jumlah> [tgl]` | Unduh PDF stiker atau konversi attachment file ke PDF via reply |
| `/printlatest` | **Cetak ulang dokumen terakhir tanpa perlu upload file** |
| `/filehistory` | **Tampilkan riwayat file & cetak file dari history** |
| `/printfile <nomor>` | **Cetak file tertentu dari history (contoh: `/printfile 1`)** |
| `/clearhistory <urutan>` | **Hapus riwayat file (contoh: `/clearhistory 1-10` atau `all`)** |
| `/riwayat [n]` | Lihat riwayat log pencetakan teknis |
| `/logerror [n]` | Lihat catatan error sistem aplikasi terbaru |
| `/exportlogs` | Ekspor dan unduh semua file log (.log) ke chat |
| `/info` | Periksa status koneksi printer, stage, dan tanggal aktif |
| `/settanggal <tgl>` | Kunci tanggal sementara saat sesi debugging |
| `/resettanggal` | Lepas kunci tanggal dan kembali ke otomatis |
| `/help` | Panduan lengkap seluruh fitur |

---

## 📑 Konversi Dokumen & Pratinjau (Preview)

1. **Konversi ke Format PDF (`/convert` atau `/unduh`)**:
   - Mendukung konversi dokumen **MS Word** (`.docx`, `.doc`), **MS Excel** (`.xlsx`, `.xls`), **MS PowerPoint** (`.pptx`, `.ppt`), dan **Gambar** (`.jpg`, `.png`, `.webp`, `.bmp`) menjadi format `.pdf`.
   - Menggunakan mesin *Pure Python* (ReportLab, ZipFile, XML parser) sehingga bekerja 100% pada sistem Windows **tanpa memerlukan instalasi Microsoft Office**.
   - Cara pakai: Balas (reply) file yang dikirim dengan `/convert` atau `/unduh`, kirim dengan caption `/convert`, atau klik tombol `[ 📄 Convert ke PDF ]`.

2. **Pratinjau Dokumen (Preview) & Persetujuan Cetak**:
   - File di luar gambar, PDF, dan MS Word (yaitu **Excel** dan **PowerPoint**) otomatis menampilkan gambar pratinjau (preview multi-halaman awal) ke chat Telegram sebelum dikirim ke printer fisik.
   - Bot menunggu persetujuan pengguna dengan tombol interaktif:
     - `[ ✅ Setuju & Cetak ]`: Melanjutkan pencetakan file ke printer fisik.
     - `[ 📄 Unduh PDF ]`: Mengunduh dokumen hasil konversi dalam bentuk file PDF.
     - `[ ❌ Batalkan ]`: Membatalkan proses pencetakan dan membersihkan file sementara.

3. **Dukungan Media Group (Album Telegram)**:
   - Pengguna dapat mengirim banyak file sekaligus dalam satu album/grup.
   - Perintah pada caption album (seperti `/unduh`, `/convert`, atau `/cetak A4`) otomatis diterapkan ke seluruh file di dalam grup tersebut.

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
