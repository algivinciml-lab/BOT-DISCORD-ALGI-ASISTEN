"""
ALGI ASISTEN
Profil Bos Algi (data link kontak / sosial media)

File:
services/profil_bos.py

Sumber data profil Bos sekarang FILE INI, bukan database.

- "#profil" / "#kontak" menampilkan isi PROFIL_BOS di bawah.
- Isi yang sama dikirim ke AI sebagai bagian "PROFIL BOS ALGI",
  jadi pertanyaan soal kontak Bos dijawab dari data ini.
- Untuk mengubah link: edit PROFIL_BOS, simpan, lalu restart bot.
- Platform yang link-nya kosong ("" atau None) tidak ditampilkan.

JANGAN isi password, token, atau API key di sini. Itu tempatnya .env.
"""

from __future__ import annotations


# Deskripsi singkat yang tampil di atas link pada "#profil".
# Kosongkan ("") kalau tidak mau menampilkan deskripsi.
DESKRIPSI_BOS = (
    "Bos Algi adalah AI Engineer di balik ALGI ASISTEN. Ia merancang "
    "arsitektur aplikasi bot berbasis Discord yang dilengkapi LLM "
    "(Large Language Model), sehingga ALGI ASISTEN punya kemampuan "
    "kecerdasan buatan (Artificial Intelligence)."
)


# Urutan di sini = urutan tampil di "#profil".
PROFIL_BOS = {
    "discord": "https://discord.com/users/1504177590959738943",
    "whatsapp": "https://wa.me/6281252340475",
    "instagram": "https://www.instagram.com/zfalgiz_",
    "website": "https://algi-web.vercel.app/",
}


def get_profil_bos():
    """
    Return dict {platform: link} untuk platform yang link-nya terisi.
    Dict baru setiap dipanggil, jadi aman dimodifikasi pemanggil.
    """

    hasil = {}

    for platform, link in PROFIL_BOS.items():

        platform = str(platform).strip().lower()
        link = str(link or "").strip()

        if platform and link:
            hasil[platform] = link

    return hasil


def get_deskripsi_bos():
    """Return deskripsi Bos (string), atau "" kalau dikosongkan."""

    return str(DESKRIPSI_BOS or "").strip()