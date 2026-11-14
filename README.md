# 🏷️ Bot Stiker Tanggal Produksi

Bot Telegram untuk otomasi cetak stiker tanggal produksi dan expired date pada kertas F4 (72 label stiker per lembar).

---

## 📋 Fitur Utama

- **Font**: Arial Bold, 12pt (area stiker dimaksimalkan, minimal whitespace).
- **Format Penanggalan**: `DD MMM YYYY` (contoh: `27 DEC 2026`).
- **Expired Date**: Otomatis 1 tahun dari tanggal produksi (termasuk penanganan tahun kabisat 29 Feb → 28 Feb).
- **Spesifikasi Kertas**: F4 (21,59 × 33,02 cm), 3 kolom × 24 baris = 72 stiker/lembar (ukuran per label: 6,8 cm × 1,3 cm).
- **Toggle Environment Aman**: Menggunakan nilai `Boolean` (`True` / `False`) pada `config.py` untuk menghindari typo.
- **Pemisahan Kredensial**: Token dan data sensitif dipisahkan di folder `credentials/.env` dan dilindungi oleh `.gitignore`.
- **Fitur Hardcode Tanggal**: Tanggal produksi dapat dikunci via konfigurasi maupun via perintah bot Telegram.
- **Otorisasi**: Akses terbatas hanya untuk akun Telegram yang terdaftar.

---

## 🔒 Manajemen Kredensial & Keamanan (`credentials/.env`)

Data sensitif disimpan terpisah pada file:
- `credentials/.env` *(Sudah di-ignore oleh `.gitignore`, aman dari repository git)*
- Template tersedia di `credentials/.env.example`

Isi file `credentials/.env`:
```env
# 1. Telegram Bot Token untuk stage TESTING (debugging)
TEST_BOT_TOKEN=YOUR_TEST_BOT_TOKEN_HERE

# 2. Telegram Bot Token untuk stage PRODUCTION (operasional)
PROD_BOT_TOKEN=YOUR_PROD_BOT_TOKEN_HERE

# 3. User ID Telegram yang Diizinkan (pisahkan dengan koma)
AUTHORIZED_USER_IDS=123456789,987654321
```

---

## ⚙️ Toggle Stage: Testing vs Production

Buka file [config.py](file:///d:/Google%20AntiGravity/tes-job-pdf/config.py):

```python
# Cukup ubah nilai boolean di bawah:
IS_PRODUCTION = False  # True = Production 🚀 | False = Testing 🧪
```

### Perbedaan Otomatis Berdasarkan Nilai Boolean:

| Pengaturan | `IS_PRODUCTION = False` (Testing 🧪) | `IS_PRODUCTION = True` (Production 🚀) |
|---|---|---|
| **Token yang Dipakai** | `TEST_BOT_TOKEN` dari `credentials/.env` | `PROD_BOT_TOKEN` dari `credentials/.env` |
| **Folder Output PDF** | `./output/testing/` | `./output/` |
| **Auto Delete PDF** | `False` *(PDF disimpan untuk debugging)* | `True` *(otomatis dibersihkan)* |
| **Log Level** | `DEBUG` (lengkap untuk tracing) | `INFO` |
| **Bypass Auth** | Opsi `BYPASS_AUTH = True/False` | `False` (wajib akun terdaftar) |

---

## 📅 Fitur Hardcode Tanggal Produksi

### 1. Hardcode di [config.py](file:///d:/Google%20AntiGravity/tes-job-pdf/config.py)
```python
MANUAL_PRODUCTION_DATE = "2026-12-27"  # Format DD-MM-YYYY atau YYYY-MM-DD
MANUAL_EXPIRED_DATE = "2027-12-27"     # Bisa diisi spesifik atau None (otomatis +1 thn)
```
> *Set kembali ke `None` jika ingin otomatis menggunakan tanggal real-time hari ini.*

### 2. Langsung dari Chat Telegram (Debugging)
- `/settanggal 25-12-2026` : Mengunci tanggal produksi ke `25 DEC 2026` untuk seluruh cetakan sesi berjalan.
- `/resettanggal` : Melepas hardcode dan kembali ke tanggal otomatis (real-time).

### 3. Per Cetak (Ad-hoc)
- `/cetak 5 20-11-2026` : Langsung mencetak 5 lembar dengan tanggal produksi `20 NOV 2026` tanpa mengubah pengaturan umum.

---

## 📱 Daftar Perintah Bot Telegram

| Perintah | Deskripsi |
|---|---|
| `/start` | Membuka menu utama & menampilkan status tanggal serta stage |
| `/info` | Melihat detail konfigurasi, folder output, status hardcode, dan jam server |
| `/cetak <jumlah>` | Cetak stiker (contoh: `/cetak 5`) |
| `/cetak <jumlah> <tgl>` | Cetak stiker dengan tanggal tertentu (contoh: `/cetak 5 20-11-2026`) |
| `5` *(angka langsung)* | Shortcut cepat untuk mencetak lembar sesuai angka |
| `/settanggal <tgl>` | Hardcode tanggal sementara untuk keperluan testing |
| `/resettanggal` | Menghapus override tanggal dan kembali ke otomatis |
| `/help` | Panduan lengkap penggunaan |

---

## 📁 Struktur File Workspace

```
tes-job-pdf/
├── credentials/
│   ├── .env.example          # Template kredensial (dapat di-commit ke Git)
│   └── .env                  # Kredensial rahasia (diabaikan oleh Git)
├── output/                   # Folder output PDF hasil cetak
│   └── testing/              # Khusus output PDF saat mode testing
├── .gitignore                # Whitelist/ignore untuk file rahasia & build
├── bot.py                    # Aplikasi Telegram Bot
├── pdf_generator.py          # Generator PDF F4 (72 label stiker)
├── config.py                 # Konfigurasi aplikasi & toggle boolean
├── authorized_users.md       # Daftar manual user ID yang diizinkan
├── requirements.txt          # Daftar dependensi library Python
└── README.md                 # Dokumentasi ini
```
