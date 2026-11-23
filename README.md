# 🏷️ Bot Stiker Tanggal Produksi & Cetak Dokumen Otomatis

Bot Telegram untuk otomasi cetak stiker tanggal produksi (kertas F4, 72 label per lembar) dan **pencetakan berbagai jenis file dokumen (PDF, Gambar, serta Dokumen MS Office: Word, Excel, PowerPoint)** langsung ke printer default dengan pengaturan ukuran kertas dinamis, sistem penggabungan album, serta sistem logging dan riwayat lengkap.

---

## 📋 Fitur Utama

- **Integrasi Langsung ke Printer (`win32print`)**: File otomatis diproses dan dikirim ke Windows Print Spooler untuk dieksekusi seketika ke Default Printer tanpa harus dibuka manual.
- **Deteksi Otomatis & Diagnostik Printer**: Jika cetak gagal, bot memberikan informasi detail penyebabnya (misal: kertas di tray habis, tinta/toner habis, paper jam/kertas macet, cover terbuka, printer offline/mati).
- **Cetak File Dokumen, Gambar & Format Office**: Kirim file dokumen (**PDF**), gambar (**JPG, JPEG, PNG, WEBP, BMP**), atau dokumen **MS Office** (**Word** `.docx`/`.doc`, **Excel** `.xlsx`/`.xls`, **PowerPoint** `.pptx`/`.ppt`) langsung ke bot.
- **Pengaturan Ukuran Dokumen Dinamis**:
  - Pilihan ukuran kertas didukung langsung: **F4 (Folio 215,9 × 330,2 mm)**, **A4 (210,0 × 297,0 mm)**, **Letter**, **Legal**, **A5**, dan **A3**.
  - Dilengkapi antarmuka tombol interaktif (*Inline Keyboard*) untuk memilih ukuran dan jumlah copy dalam 1 klik.
  - Dukungan caption cepat saat kirim file (contoh: caption `A4` atau `F4 2` langsung mencetak 2 lembar F4).
- **Sistem Logging & Database Riwayat**:
  - **History Input Telegram**: Mencatat setiap perintah, teks, upload file, dan callback button dari pengguna (`logs/telegram_inputs.log`).
  - **History File yang Diprint**: Mencatat detail setiap pencetakan (nama file, tipe dokumen, ukuran kertas, jumlah copy, nama printer, status sukses/gagal, dan pesan error) (`logs/print_history.log`).
  - **Database Riwayat Terstruktur**: Menyimpan indeks riwayat, metadata, dan status dokumen dalam format JSON (`logs/print_history.json`).
  - **Penyimpanan Salinan Dokumen**: Menyimpan file PDF hasil konversi/cetak di folder `output/history/` agar siap dicetak ulang sewaktu-waktu.
  - **History Error Aplikasi**: Mencatat semua exception, kegagalan sensor printer, dan error sistem dengan stack trace lengkap (`logs/app_errors.log`).
  - Perintah langsung di Telegram untuk memantau log: `/riwayat`, `/logerror`, dan `/exportlogs`.
- **Cetak Dokumen Terakhir Tanpa Upload Ulang (`/printlatest`)**: Jika proses pencetakan terakhir gagal (misal printer mati, offline, atau kehabisan kertas), pengguna dapat mencetak ulang dokumen tersebut kapan saja tanpa perlu mengunggah ulang file. Bot juga menyertakan tombol interaktif `[🔁 Cetak Ulang Dokumen Terakhir]` pada pesan error.
- **Riwayat File Dokumen (`/filehistory`)**: Menampilkan daftar nama file dan waktu cetak secara rapi. Pengguna dapat langsung mencetak ulang file apapun dari riwayat cukup dengan menekan tombol nomor urutan dokumen atau mengetik `/printfile <nomor>`.
- **Pembersihan Riwayat (`/clearhistory`)**:
  - **Otomatis**: Seluruh riwayat dan file fisik yang berusia lebih dari batas retensi (default: 7 hari) otomatis dibersihkan oleh background task secara berkala setiap jam.
  - **By Input (Manual)**: Pengguna dapat menghapus riwayat berdasarkan nomor urutan (order), contoh: `/clearhistory 1`, range `/clearhistory 1-10`, daftar `/clearhistory 1, 3, 5`, atau seluruhnya `/clearhistory all`. File fisik dokumen terkait di server langsung dihapus dari disk.
- **Penggabungan Media Group / Album ke PDF**: Mengirim banyak file sekaligus (album) dapat digabungkan langsung menjadi 1 file PDF terpadu dengan urutan halaman yang presisi atau diproses cetak sekaligus.
- **Pratinjau (Preview) Excel & PowerPoint**: File spreadsheet dan presentasi otomatis dibuatkan gambar pratinjau lembar kerja sebelum dikirim ke mesin cetak fisik.
- **Cetak Stiker Tanggal Produksi**:
  - Ukuran kertas F4 (Folio), 3 kolom × 24 baris = 72 stiker/lembar (ukuran label: 6,8 cm × 1,3 cm).
  - Format: `TGL PRODUKSI : DD MMM YYYY` dan `EXPIRED DATE  : DD MMM YYYY`.
  - Tanggal expired otomatis persis 1 tahun setelah tanggal produksi (handling kabisat 29 Feb).
- **Pemisahan Kredensial & Stage**: Stage Testing vs Production dikontrol via boolean di `config.py` dan data sensitif di `credentials/.env`.

---

## 📁 Struktur Sistem Logging & Penyimpanan Riwayat

Sistem pencatatan log menggunakan rotasi otomatis (*RotatingFileHandler*, maks 5 MB per file), sedangkan riwayat dokumen disimpan terstruktur:

| File / Folder | Deskripsi Catatan & Penyimpanan |
|---|---|
| `logs/telegram_inputs.log` | Seluruh aktivitas input user (command, teks, angka, dokumen, callback menu, status otorisasi) |
| `logs/print_history.log` | Log teks audit seluruh pencetakan (stiker maupun file luar, ukuran kertas, copy, hasil cetak) |
| `logs/print_history.json` | Database JSON riwayat cetak terstruktur untuk fitur `/printlatest`, `/filehistory`, dan `/printfile` |
| `logs/app_errors.log` | Catatan error teknis aplikasi, exception, kendala spooler, atau printer offline |
| `logs/app.log` | Log umum debug aplikasi |
| `output/history/` | Direktori penyimpanan fisik salinan file PDF riwayat yang siap dicetak ulang |
| `output/uploads/` | Direktori penampungan sementara (*staging*) file yang diunggah pengguna |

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

## ⚙️ Pengaturan di `config.py` & Kredensial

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

# 4. Batas Retensi Riwayat Dokumen (Hari)
HISTORY_RETENTION_DAYS = 7
```

Kredensial dan data sensitif diatur terpisah pada file [credentials/.env](file:///f:/Google%20Antigravity/tes-job-pdf/credentials/.env):
```env
# Token Bot Telegram (Testing & Production)
TEST_BOT_TOKEN=YOUR_TEST_BOT_TOKEN_HERE
PROD_BOT_TOKEN=YOUR_PROD_BOT_TOKEN_HERE

# Whitelist Akun Telegram yang Berhak Mengakses Bot
AUTHORIZED_USER_IDS=123456789,987654321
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

## 📑 Konversi Dokumen, Pratinjau (Preview) & Penggabungan Album

1. **Konversi ke Format PDF (`/convert` atau `/unduh`)**:
   - Mendukung konversi dokumen **MS Word** (`.docx`, `.doc`), **MS Excel** (`.xlsx`, `.xls`), **MS PowerPoint** (`.pptx`, `.ppt`), dan **Gambar** (`.jpg`, `.png`, `.webp`, `.bmp`) menjadi format `.pdf`.
   - **Mekanisme Dual-Engine**:
     - *Prioritas 1 (COM Automation)*: Menggunakan Microsoft Office otomatis via Windows jika terpasang di sistem.
     - *Prioritas 2 (Pure Python Fallback)*: Berjalan 100% menggunakan pustaka bawaan & ReportLab/ZipFile/XML sehingga tetap berfungsi normal pada sistem Windows **tanpa instalasi Microsoft Office**.
   - Cara pakai: Balas (*reply*) file dokumen dengan `/convert` atau `/unduh`, kirim dengan caption `/convert`, atau klik tombol `[ 📄 Convert ke PDF ]`.

2. **Pratinjau Dokumen (Preview) & Persetujuan Cetak**:
   - File di luar gambar, PDF, dan MS Word (khususnya spreadsheet **Excel** dan slide **PowerPoint**) otomatis menampilkan gambar pratinjau lembar kerja awal ke chat Telegram sebelum dikirim ke mesin cetak fisik.
   - Bot menunggu persetujuan pengguna dengan tombol interaktif:
     - `[ ✅ Setuju & Cetak ]`: Melanjutkan pencetakan file ke printer fisik.
     - `[ 📄 Unduh PDF ]`: Mengunduh dokumen hasil konversi dalam bentuk file PDF.
     - `[ ❌ Batalkan ]`: Membatalkan proses pencetakan dan membersihkan file sementara.

3. **Dukungan Media Group (Album Telegram) & Gabung ke 1 PDF (*Merge*)**:
   - **Kirim Banyak File Sekaligus**: Bot mendeteksi pengiriman album foto/dokumen dan menampungnya secara berurutan sesuai timestamp dan urutan pesan.
   - **Menu Interaktif Album**:
     - `[ 📑 Gabung Jadi 1 PDF ]`: Menggabungkan seluruh file dalam album menjadi satu file PDF tunggal (format nama: `album_YYYYMMDD_HHMMSS.pdf`) secara urut.
     - `[ 📄 Konversi Terpisah per File ]`: Mengonversi tiap dokumen/gambar menjadi file PDF tersendiri secara individual.
     - `[ ❌ Batalkan ]`: Membatalkan antrean album dan menghapus file sementara.
   - **Cetak Album Langsung**: Jika album dikirimkan dengan caption ukuran kertas (contoh: `A4` atau `F4 2`), seluruh dokumen di dalam album otomatis dikirim langsung ke printer secara berurutan.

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
