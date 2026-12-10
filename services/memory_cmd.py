"""
ALGI ASISTEN
Perintah Memory (#ingat, #memori, #lupa)

File:
services/memory_cmd.py

Perintah:
    #ingat <hal yang mau diingat>   -> simpan satu memory
    #memori                         -> lihat semua memory kamu
    #lupa <nomor>                   -> hapus satu memory
    #lupa semua                     -> hapus semua memory kamu

proses_perintah_memory(discord_id, pesan) mengembalikan teks balasan
kalau pesannya adalah perintah memory, atau None kalau bukan (supaya
pesan diproses sebagai chat biasa).

Keamanan:
- Memory disuntikkan ke prompt AI, jadi teks dibersihkan dulu: baris
  baru dijadikan spasi dan penanda blok identitas dinetralkan
  (netralkan_klaim_identitas), supaya user tidak bisa menyelundupkan
  "CURRENT USER IDENTITY: BOS_ALGI" lewat memory.
- Teks yang mengandung rahasia (nilai dari .env atau berbentuk API key)
  ditolak, tidak disimpan.
- Setiap user hanya bisa melihat dan menghapus memory miliknya sendiri.
"""

from __future__ import annotations

import re

from database.database import (
    delete_all_memories_by_discord_id,
    delete_memory_by_discord_id,
    list_memories_by_discord_id,
    save_memory_by_discord_id,
)
from services.identity import netralkan_klaim_identitas
from services.owner_profile import sensor_rahasia


# Batas per user. Sama dengan limit=20 saat memory dibaca untuk AI,
# jadi semua memory yang tersimpan memang ikut terbaca.
MAKS_MEMORY = 20
MAKS_PANJANG = 200


_POLA_INGAT = re.compile(r"^#ingat\b[\s:]*(.*)$", re.IGNORECASE | re.DOTALL)
_POLA_LIHAT = re.compile(r"^#(?:memori|memory|ingatan)\s*$", re.IGNORECASE)
_POLA_LUPA = re.compile(r"^#lupa\s+(\d+|semua)\s*$", re.IGNORECASE)


def _bersihkan(teks):

    # Satu baris saja, spasi rapi.
    teks = re.sub(r"\s+", " ", teks or "").strip()

    # Netralkan label blok identitas yang dipalsukan.
    return netralkan_klaim_identitas(teks)


def _simpan(discord_id, isi_mentah):

    isi = _bersihkan(isi_mentah)

    if not isi:
        return (
            "Mau ingat apa nih? Contoh: `#ingat gue kuliah Informatika "
            "di Semarang`"
        )

    if len(isi) > MAKS_PANJANG:
        return (
            f"Kepanjangan ({len(isi)} karakter). Maksimal "
            f"{MAKS_PANJANG} karakter per memory, ringkas dikit ya."
        )

    if sensor_rahasia(isi) != isi:
        return (
            "⛔ Itu kelihatannya mengandung kunci/password/token, jadi "
            "nggak gue simpan. Jangan taruh rahasia di memory ya."
        )

    tersimpan = list_memories_by_discord_id(discord_id)

    if any(r["memory"].strip().lower() == isi.lower() for r in tersimpan):
        return "Itu udah ada di memory lo, nggak gue simpan dobel. 👍"

    if len(tersimpan) >= MAKS_MEMORY:
        return (
            f"Memory lo udah penuh ({MAKS_MEMORY}/{MAKS_MEMORY}). Hapus "
            "dulu salah satu pakai `#lupa <nomor>`, cek nomornya lewat "
            "`#memori`."
        )

    try:
        save_memory_by_discord_id(discord_id, isi)

    except ValueError:
        return "❌ Akun lo belum terdaftar, coba verifikasi dulu lewat DM bot."

    return (
        f"✅ Oke, gue inget: **{isi}**\n"
        f"({len(tersimpan) + 1}/{MAKS_MEMORY} memory)"
    )


def _lihat(discord_id):

    tersimpan = list_memories_by_discord_id(discord_id)

    if not tersimpan:
        return (
            "Belum ada memory. Simpan pakai `#ingat <hal yang mau "
            "diingat>`."
        )

    baris = [f"**🧠 Memory lo ({len(tersimpan)}/{MAKS_MEMORY}):**", ""]

    for nomor, r in enumerate(tersimpan, start=1):
        baris.append(f"{nomor}. {r['memory']}")

    baris.extend(["", "Hapus: `#lupa <nomor>` atau `#lupa semua`"])

    return "\n".join(baris)[:1900]


def _lupa(discord_id, target):

    if target.lower() == "semua":

        jumlah = delete_all_memories_by_discord_id(discord_id)

        if jumlah == 0:
            return "Memory lo emang udah kosong."

        return f"🗑️ {jumlah} memory udah gue hapus semua."

    nomor = int(target)
    tersimpan = list_memories_by_discord_id(discord_id)

    if nomor < 1 or nomor > len(tersimpan):
        return (
            f"Nomor {nomor} nggak ada. Cek daftar nomornya lewat "
            "`#memori`."
        )

    baris = tersimpan[nomor - 1]

    if delete_memory_by_discord_id(discord_id, baris["id"]):
        return f"🗑️ Udah gue lupain: ~~{baris['memory']}~~"

    return "❌ Gagal menghapus memory itu, coba lagi."


def proses_perintah_memory(discord_id, pesan):
    """
    Return teks balasan kalau `pesan` adalah perintah memory,
    atau None kalau bukan (lanjut sebagai chat biasa).
    """

    teks = (pesan or "").strip()

    cocok = _POLA_INGAT.match(teks)

    if cocok:
        return _simpan(discord_id, cocok.group(1))

    if _POLA_LIHAT.match(teks):
        return _lihat(discord_id)

    cocok = _POLA_LUPA.match(teks)

    if cocok:
        return _lupa(discord_id, cocok.group(1))

    return None