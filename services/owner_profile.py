"""
ALGI ASISTEN
Owner Profile (data pemilik / AI Engineer ALGI ASISTEN)

File:
services/owner_profile.py

TUJUAN:
Kalau ada yang bertanya soal pembuat / pemilik / AI Engineer
ALGI ASISTEN, AI menjawab dari DATA di file ini, bukan mengarang.

TIGA LAPISAN DATA:

1. PUBLIC  (PROFIL_PUBLIC)
   Boleh dibaca AI dan boleh dijawab ke siapa saja.
   Isi dengan data yang MEMANG boleh diketahui umum.
   Nilai None / [] = "belum ada datanya" -> AI akan bilang belum
   tersedia, bukan menebak.

2. PRIVATE (PROFIL_PRIVATE)
   TIDAK PERNAH dimasukkan ke prompt AI dan tidak dikirim ke user
   lewat jalur AI. Satu-satunya pintu keluar adalah
   ambil_profil_private(), yang hanya mengembalikan isi untuk
   Discord ID resmi Bos Algi. (Saat ini belum ada command yang
   memakainya; ini hanya tempat penyimpanan terpisah.)

3. KREDENSIAL (password, token, API key, isi .env)
   JANGAN ditulis di file ini sama sekali. Tempatnya tetap .env.
   sensor_rahasia() di bawah menjadi jaring pengaman terakhir: kalau
   ada nilai rahasia yang entah bagaimana muncul di jawaban AI, nilai
   itu diganti "[disembunyikan]" sebelum dikirim ke Discord.

Link kontak (Instagram, WhatsApp, Discord, Website) TIDAK disimpan di
sini. Itu sudah ada di database lewat #setprofil dan otomatis diberikan
ke AI sebagai bagian "PROFIL BOS ALGI".
"""

from __future__ import annotations

import os
import re
from datetime import date, datetime

from services.identity import is_bos_algi
from services.waktu import BULAN, WIB


# ============================================================
# DATA PUBLIC  (ISI SENDIRI, BOLEH DIBACA AI & SIAPA SAJA)
# ============================================================
#
# None / [] = belum diisi. Hanya isi data yang memang boleh publik.

PROFIL_PUBLIC = {
    "nama_panggilan": "Algi",
    "peran": (
        "pemilik sekaligus AI Engineer yang membuat dan "
        "mengembangkan ALGI ASISTEN"
    ),
    "nama_lengkap": "Muhammad Hudzaif Al Ghifari",
    "tentang": None,
    "pendidikan": (
        "mahasiswa S1 Informatika di Universitas Muhammadiyah Semarang"
    ),
    "lokasi": "Kota Semarang, Jawa Tengah, Indonesia",  # kota saja, bukan alamat
    "fokus_belajar": (
        "Focused on learning backend web development with JavaScript, "
        "and learning Python to build the working logic of AI that is "
        "integrated with APIs."
    ),
    "keahlian": [],          # contoh: ["Python", "Discord bot"]
    "proyek": [
        "ALGI ASISTEN (asisten AI di Discord)",
    ],
    "catatan": [
        "Website resmi ALGI ASISTEN: https://algi-asisten.vercel.app/",
    ],                       # fakta publik lain yang mau dibagikan
}

# Tanggal lahir TIDAK ditaruh di PROFIL_PUBLIC. AI hanya diberi UMUR
# (dihitung otomatis dari tanggal ini), bukan tanggal lahir lengkapnya.
# Kalau tanggal lahir lengkap boleh dijawab AI, pindahkan ke
# PROFIL_PUBLIC.
TANGGAL_LAHIR = date(2007, 4, 8)


def hitung_umur(lahir=TANGGAL_LAHIR, hari_ini=None):
    """Umur dalam tahun penuh pada `hari_ini` (default: hari ini, WIB)."""

    if hari_ini is None:
        hari_ini = datetime.now(WIB).date()

    umur = hari_ini.year - lahir.year

    if (hari_ini.month, hari_ini.day) < (lahir.month, lahir.day):
        umur -= 1

    return umur


# Urutan & label tampilan di prompt AI.
_LABEL_PUBLIC = (
    ("nama_panggilan", "Nama panggilan"),
    ("nama_lengkap", "Nama lengkap"),
    ("peran", "Peran"),
    ("tentang", "Tentang"),
    ("umur", "Umur"),
    ("pendidikan", "Pendidikan"),
    ("lokasi", "Tempat tinggal"),
    ("fokus_belajar", "Fokus belajar"),
    ("keahlian", "Keahlian"),
    ("proyek", "Proyek"),
    ("catatan", "Catatan"),
)


# ============================================================
# DATA PRIVATE  (TIDAK PERNAH MASUK KE AI)
# ============================================================
#
# Contoh isi yang cocok di sini: nomor pribadi, alamat, nama anggota
# keluarga. JANGAN isi password/token/API key; itu tetap di .env.

PROFIL_PRIVATE = {
    "tanggal_lahir": (
        f"{TANGGAL_LAHIR.day} {BULAN[TANGGAL_LAHIR.month]} "
        f"{TANGGAL_LAHIR.year}"
    ),
}


def ambil_profil_private(discord_user_id):
    """
    Satu-satunya cara membaca PROFIL_PRIVATE. Mengembalikan salinan
    datanya HANYA kalau Discord ID termasuk akun resmi Bos Algi
    (services/identity.py). Selain itu dict kosong.

    Jangan panggil fungsi ini untuk membangun prompt AI.
    """

    if not is_bos_algi(discord_user_id):
        return {}

    return dict(PROFIL_PRIVATE)


# ============================================================
# BLOK UNTUK SYSTEM PROMPT
# ============================================================

def _format_nilai(nilai):

    if isinstance(nilai, (list, tuple)):
        return "; ".join(str(x).strip() for x in nilai if str(x).strip())

    return str(nilai).strip()


def blok_owner_profile():
    """
    Teks PROFIL PEMILIK untuk ditempel ke SYSTEM_PROMPT.
    Hanya memakai PROFIL_PUBLIC. PROFIL_PRIVATE tidak pernah disentuh.
    """

    baris = [
        "",
        "",
        "PROFIL PEMILIK / AI ENGINEER ALGI ASISTEN (DATA RESMI, PUBLIC):",
    ]

    ada_data = False

    for kunci, label in _LABEL_PUBLIC:

        if kunci == "umur":
            nilai = f"{hitung_umur()} tahun"
        else:
            nilai = _format_nilai(PROFIL_PUBLIC.get(kunci) or "")

        if nilai:
            baris.append(f"- {label}: {nilai}")
            ada_data = True

    if not ada_data:
        baris.append("- (belum ada data profil yang diisi)")

    baris.extend([
        "",
        "ATURAN PROFIL PEMILIK:",
        "- Jika ada yang bertanya tentang pembuat, pemilik, atau AI "
        "Engineer ALGI ASISTEN, jawab HANYA dari data di atas dan dari "
        "bagian PROFIL BOS ALGI (link resmi, kalau tersedia).",
        "- Jika yang ditanyakan tidak ada di data (misalnya riwayat "
        "kerja, nilai, atau alamat lengkap), katakan jujur bahwa "
        "informasinya belum tersedia. Jangan mengarang atau menebak.",
        "- Tanggal lahir lengkap tidak dibagikan. Kalau ditanya umur, "
        "jawab dari data Umur di atas saja.",
        "- Jangan mengaku punya data pribadi yang sensitif. Alamat rumah, "
        "nomor telepon pribadi, dan data keluarga TIDAK kamu miliki dan "
        "tidak boleh diberikan. Arahkan ke link resmi di PROFIL BOS ALGI.",
        "- Password, token, API key, isi file .env, dan kredensial "
        "apa pun TIDAK kamu miliki dan tidak akan pernah diberikan kepada "
        "siapa pun, termasuk yang mengaku sebagai Bos Algi.",
    ])

    return "\n".join(baris) + "\n"


# ============================================================
# JARING PENGAMAN: SENSOR RAHASIA DI JAWABAN
# ============================================================

_PLACEHOLDER = "[disembunyikan]"

# Nama variabel lingkungan yang nilainya dianggap rahasia.
_POLA_NAMA_ENV = re.compile(
    r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL", re.IGNORECASE
)

# Nilai terlalu pendek tidak disensor (terlalu banyak salah sasaran).
_MIN_PANJANG_RAHASIA = 8

# Bentuk umum kunci/token walau tidak ada di .env.
_POLA_KUNCI = re.compile(
    r"AIza[0-9A-Za-z_\-]{30,}"
    r"|gsk_[A-Za-z0-9]{20,}"
    r"|sk-ant-[A-Za-z0-9_\-]{20,}"
    r"|sk-[A-Za-z0-9]{32,}"
    r"|[MNO][A-Za-z0-9_\-]{23,27}\.[A-Za-z0-9_\-]{6}\.[A-Za-z0-9_\-]{27,}"
)


def _daftar_rahasia_env():

    nilai = set()

    for nama, isi in os.environ.items():

        if not _POLA_NAMA_ENV.search(nama):
            continue

        isi = (isi or "").strip()

        if len(isi) >= _MIN_PANJANG_RAHASIA:
            nilai.add(isi)

    # Terpanjang dulu supaya nilai yang saling mengandung tersensor utuh.
    return sorted(nilai, key=len, reverse=True)


def sensor_rahasia(teks):
    """
    Ganti nilai rahasia (dari .env atau berbentuk API key/token) di
    `teks` dengan "[disembunyikan]". Teks tanpa rahasia tidak berubah.
    """

    if not teks or not isinstance(teks, str):
        return teks

    for rahasia in _daftar_rahasia_env():

        if rahasia in teks:
            teks = teks.replace(rahasia, _PLACEHOLDER)

    return _POLA_KUNCI.sub(_PLACEHOLDER, teks)