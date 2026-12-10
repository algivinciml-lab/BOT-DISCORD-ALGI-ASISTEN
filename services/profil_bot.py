"""
ALGI ASISTEN
Profil Bot (terpisah dari Profil Bos Algi)

File:
services/profil_bot.py

Fungsi:
- tanya_profil_bot(sisa)  -> True kalau yang ditanyakan adalah profil BOT
                             (mengandung kata "asisten" atau "bot"),
                             False kalau profil BOS.
- teks_profil_bot(...)    -> teks profil bot siap kirim ke Discord.

Profil Bos Algi tetap diambil dari database (#setprofil), tidak
diubah oleh file ini.
"""

from __future__ import annotations

import re

from services.identity import DAILY_LIMIT_USER


# ============================================================
# DATA PROFIL BOT (edit di sini kalau ada yang berubah)
# ============================================================

NAMA_BOT = "ALGI ASISTEN"

DESKRIPSI_BOT = (
    "asisten AI di Discord buatan @Gicrates. Bisa diajak ngobrol, "
    "bantu belajar, coding, matematika, cari info terkini, sampai "
    "analisis gambar."
)

LINK_WEBSITE_BOT = "https://algi-asisten.vercel.app/"


LINK_DISCORD_ALGI_ASISTEN = "https://discord.com/users/1536240480181031054"

# Link invite bot sengaja TIDAK ditampilkan di profil.


# ============================================================
# DETEKSI: PERTANYAAN PROFIL BOT ATAU PROFIL BOS?
# ============================================================

_POLA_TANYA_BOT = re.compile(r"\b(asisten|bot)\b", re.IGNORECASE)


def tanya_profil_bot(sisa):
    """
    `sisa` = teks setelah trigger (#profil / #profile / #kontak).

    "#profile ALGI ASISTEN" -> sisa "e algi asisten" -> True (bot)
    "#profil bot"           -> True (bot)
    "#profil"               -> False (Bos)
    "#profil bos algi"      -> False (Bos)
    """

    if not sisa:
        return False

    return bool(_POLA_TANYA_BOT.search(sisa))


# ============================================================
# TEKS PROFIL BOT
# ============================================================

def teks_profil_bot(link_server=None):
    """
    `link_server` dipertahankan supaya pemanggil lama di main.py tetap
    jalan, tapi diabaikan: link server selalu dari LINK_SERVER_DISCORD.

    Link server dibungkus <...> agar Discord tidak membuat kotak invite
    di chat. Link website dibiarkan polos supaya preview logo tampil.
    """

    baris = [
        f"**🤖 Profil {NAMA_BOT}:**",
        "",
        f"{NAMA_BOT} adalah {DESKRIPSI_BOT}",
        "",
        f"🌐 **Website** : {LINK_WEBSITE_BOT}",
        f"🤖 **Discord bot** : <{LINK_DISCORD_ALGI_ASISTEN}>",
        "",
        "**✨ Cara pakai:**",
        "• Verifikasi dulu lewat DM bot pakai password.",
        "• Chat sama gue pakai `#` di awal pesan.",
        f"• User biasa dapat {DAILY_LIMIT_USER} chat per hari, "
        "Bos Algi unlimited.",
        "• Simpan hal penting: `#ingat ...`, lihat `#memori`, "
        "hapus `#lupa <nomor>`.",
        "• Mau lihat kontak Bos? Ketik `#profil`.",
    ]

    return "\n".join(baris)