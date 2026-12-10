"""
ALGI ASISTEN
Member Lookup (cek profil anggota server + bantu tag)

File:
services/member_lookup.py

Fungsi:
- Mencari member server dari nama / @mention / ID.
- Membuat laporan profil dari data yang BISA dibaca bot lewat API Discord
  (username, display name, nickname, ID, tanggal akun dibuat, tanggal
  join, role, avatar, status bot/admin/pemilik).
- Menandai kemungkinan peniruan (nama mirip Bos tapi ID bukan resmi).

ATURAN PENTING:
- Identitas sistem (BOS_ALGI / USER_BIASA) TETAP hanya dari Discord ID
  (services/identity.py). Data profil di sini cuma informasi tambahan
  dan TIDAK PERNAH memberi privilege apa pun.
- Bio ("About Me"), akun tersambung, email, dan data privat TIDAK bisa
  dibaca bot lewat API Discord, jadi tidak ditampilkan.
"""

from __future__ import annotations

import difflib
import re
from datetime import datetime, timezone

import discord

from services.identity import BOS_ALGI_IDS, DAILY_LIMIT_USER, is_bos_algi
from services.waktu import BULAN, WIB


# Kata kunci nama Bos. Dipakai HANYA untuk memberi peringatan peniruan,
# bukan untuk menentukan identitas.
NAMA_BOS_KATA_KUNCI = ("algi",)

MAKS_ROLE_DITAMPILKAN = 10
MAKS_HASIL_PENCARIAN = 5


# ============================================================
# HELPER NAMA
# ============================================================

def normalisasi(teks):
    return re.sub(r"[^a-z0-9]", "", (teks or "").lower())


def _nama_member(member):
    daftar = (
        getattr(member, "name", None),
        getattr(member, "global_name", None),
        getattr(member, "display_name", None),
        getattr(member, "nick", None),
    )

    unik = []

    for nama in daftar:
        if nama and nama not in unik:
            unik.append(nama)

    return unik


# ============================================================
# CARI MEMBER
# ============================================================

def _skor_member(member, kueri):

    ql = kueri.lower()
    qn = normalisasi(kueri)

    terbaik = 0

    for nama in _nama_member(member):

        nl = nama.lower()
        nn = normalisasi(nama)

        if nl == ql or (qn and nn == qn):
            terbaik = max(terbaik, 100)

        elif qn and nn.startswith(qn):
            terbaik = max(terbaik, 80)

        elif qn and qn in nn:
            terbaik = max(terbaik, 60)

        elif qn and nn:
            rasio = difflib.SequenceMatcher(None, qn, nn).ratio()

            if rasio >= 0.75:
                terbaik = max(terbaik, int(rasio * 50))

    return terbaik


async def cari_member(guild, kueri, batas=MAKS_HASIL_PENCARIAN):
    """
    Return list [(skor, member), ...] urut skor tertinggi.
    Skor: 100 persis, 80 awalan, 60 mengandung, <50 mirip (fuzzy).
    """

    q = (kueri or "").strip().lstrip("@").strip()

    if not q:
        return []

    # Pencarian lewat ID numerik
    if q.isdigit():

        member = guild.get_member(int(q))

        if member is None:
            try:
                member = await guild.fetch_member(int(q))
            except (discord.NotFound, discord.HTTPException):
                member = None

        return [(100, member)] if member else []

    kandidat = {m.id: m for m in guild.members}

    # Cadangan untuk server besar yang cache member-nya belum lengkap
    try:
        dari_api = await guild.query_members(query=q, limit=batas)

        for m in dari_api:
            kandidat.setdefault(m.id, m)

    except Exception:
        pass

    hasil = []

    for member in kandidat.values():
        skor = _skor_member(member, q)

        if skor > 0:
            hasil.append((skor, member))

    hasil.sort(key=lambda item: item[0], reverse=True)

    return hasil[:batas]


# ============================================================
# DETEKSI PENIRUAN
# ============================================================

def cek_peniruan(member):
    """
    Return list peringatan. Kosong kalau tidak ada indikasi.
    Akun Bos resmi (Discord ID) tidak pernah diberi peringatan.
    """

    if is_bos_algi(member.id):
        return []

    kata_kunci = set(NAMA_BOS_KATA_KUNCI)

    guild = getattr(member, "guild", None)

    if guild is not None:

        for bos_id in BOS_ALGI_IDS:

            bos = guild.get_member(bos_id)

            if bos is None:
                continue

            for nama in _nama_member(bos):

                nn = normalisasi(nama)

                if len(nn) >= 4:
                    kata_kunci.add(nn)

    nama_target = [normalisasi(n) for n in _nama_member(member)]

    for kata in sorted(kata_kunci):
        for nama in nama_target:

            if nama and kata and kata in nama:

                return [
                    "Nama/nickname akun ini mirip nama Bos Algi, tetapi "
                    "Discord ID-nya BUKAN akun resmi Bos. Perlakukan "
                    "sebagai USER_BIASA."
                ]

    return []


# ============================================================
# FORMAT
# ============================================================

def _fmt_waktu(dt):

    if dt is None:
        return "-"

    d = dt.astimezone(WIB)

    return f"{d.day} {BULAN[d.month]} {d.year} pukul {d:%H:%M} WIB"


def _umur_hari(dt):

    if dt is None:
        return None

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)

    return (datetime.now(timezone.utc) - dt).days


def _status_identitas(member):

    if getattr(member, "bot", False):
        return "🤖 Akun bot"

    if is_bos_algi(member.id):
        return "👑 BOS_ALGI (akun resmi, dicek dari Discord ID)"

    return "👤 USER_BIASA"


def _info_server(member):

    guild = member.guild

    if guild.owner_id == member.id:
        return "Pemilik server"

    if member.guild_permissions.administrator:
        return "Administrator"

    return "Anggota"


# ============================================================
# LAPORAN
# ============================================================

def buat_laporan(member, viewer_is_bos=False, info_bot=None, catatan=None):
    """
    Susun laporan profil sebagai dict:
      {"judul", "deskripsi", "fields": [(nama, nilai, inline)],
       "thumbnail", "footer"}

    info_bot (hanya ditampilkan ke Bos):
      {"terdaftar": bool, "verified": bool, "chat_hari_ini": int}
    """

    fields = []

    fields.append(("Identitas sistem", _status_identitas(member), False))

    nama_baris = [f"Username: `{member.name}`"]

    global_name = getattr(member, "global_name", None)

    if global_name:
        nama_baris.append(f"Nama tampilan: {global_name}")

    nick = getattr(member, "nick", None)

    if nick:
        nama_baris.append(f"Nickname server: {nick}")

    fields.append(("Nama", "\n".join(nama_baris), False))

    fields.append(("Discord ID", f"`{member.id}`", True))

    umur = _umur_hari(member.created_at)
    teks_dibuat = _fmt_waktu(member.created_at)

    if umur is not None:
        teks_dibuat += f" ({umur} hari lalu)"

    fields.append(("Akun dibuat", teks_dibuat, False))

    fields.append(("Bergabung ke server", _fmt_waktu(member.joined_at), False))

    role_list = [r.name for r in reversed(member.roles) if not r.is_default()]

    if role_list:

        tampil = role_list[:MAKS_ROLE_DITAMPILKAN]
        teks_role = ", ".join(tampil)

        if len(role_list) > MAKS_ROLE_DITAMPILKAN:
            teks_role += f" (+{len(role_list) - MAKS_ROLE_DITAMPILKAN} lainnya)"

    else:
        teks_role = "Tidak ada role"

    fields.append(("Role", teks_role[:1000], False))

    fields.append(("Posisi di server", _info_server(member), True))

    peringatan = cek_peniruan(member)

    if peringatan:
        fields.append(("⚠️ Peringatan", "\n".join(peringatan), False))

    if viewer_is_bos and info_bot is not None:

        if not info_bot.get("terdaftar"):
            status_bot = "Belum pernah memakai bot"

        else:
            verif = "terverifikasi" if info_bot.get("verified") else "belum verifikasi"

            if is_bos_algi(member.id):
                kuota = "unlimited"
            else:
                kuota = f"{info_bot.get('chat_hari_ini', 0)}/{DAILY_LIMIT_USER} chat hari ini"

            status_bot = f"{verif}, {kuota}"

        fields.append(("Status di ALGI ASISTEN (khusus Bos)", status_bot, False))

    avatar = getattr(member, "display_avatar", None)

    return {
        "judul": f"Profil: {member.display_name}",
        "deskripsi": catatan or "",
        "fields": fields,
        "thumbnail": avatar.url if avatar else None,
        "footer": (
            "Identitas ditentukan dari Discord ID, bukan dari nama/profil. "
            "Bio dan data privat tidak bisa dibaca bot."
        ),
    }


def laporan_ke_embed(laporan, warna=0x5865F2):

    embed = discord.Embed(
        title=laporan["judul"],
        description=laporan["deskripsi"] or None,
        color=warna,
    )

    for nama, nilai, inline in laporan["fields"]:
        embed.add_field(name=nama, value=nilai, inline=inline)

    if laporan.get("thumbnail"):
        embed.set_thumbnail(url=laporan["thumbnail"])

    embed.set_footer(text=laporan["footer"])

    return embed


def laporan_ke_teks(laporan):

    baris = [f"**{laporan['judul']}**"]

    if laporan["deskripsi"]:
        baris.append(laporan["deskripsi"])

    for nama, nilai, _ in laporan["fields"]:
        baris.append(f"**{nama}:** {nilai}")

    baris.append(f"_{laporan['footer']}_")

    return "\n".join(baris)[:1990]