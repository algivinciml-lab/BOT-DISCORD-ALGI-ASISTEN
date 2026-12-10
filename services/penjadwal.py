"""
ALGI ASISTEN
Penjadwal Pesan (pesan terjadwal + tag user)

File:
services/penjadwal.py

Fungsi:
- Membaca perintah jadwal bahasa sehari-hari, contoh:
      #yaudah gini aja, di jam 19.33 lu chat di server gini
      tag user dengan id 859716848077504522 lalu chat "Haneev login sekarang"
      #jadwalkan besok jam 7 pagi tag @Anis "jangan telat"
      #jadwalkan 10 menit lagi tag 859716848077504522 "cek DM ya"
- Menyimpan jadwal di SQLite (tabel jadwal_pesan), jadi TIDAK hilang
  kalau bot restart.
- Menyediakan fungsi untuk loop pengirim di main.py.

Semua waktu dibaca sebagai WIB (Asia/Jakarta) dan disimpan sebagai UTC.
File ini tidak mengimpor discord; pengiriman pesan dikerjakan main.py.
"""

from __future__ import annotations

import re
from datetime import datetime, time, timedelta, timezone

from database.database import get_connection
from services.waktu import BULAN, HARI, WIB


# ============================================================
# KONFIGURASI
# ============================================================

MAKS_PESAN = 1900            # panjang teks pesan terjadwal
MAKS_PENDING = 20           # jadwal menunggu per server
TARGET_ALL = "__EVERYONE__"   # penanda internal untuk tag @everyone
MAKS_HARI_KE_DEPAN = 30
TOLERANSI_TERLAMBAT_MENIT = 10   # lewat dari ini -> "terlewat", tidak dikirim


class JadwalError(Exception):
    """Pesan error yang aman ditampilkan langsung ke user."""


CONTOH_FORMAT = (
    "Contoh:\n"
    "`#jadwalkan jam 19.33 tag 859716848077504522 \"Haneev login sekarang\"`\n"
    "`#jadwalkan besok jam 7 pagi tag @nama \"jangan telat\"`\n"
    "`#jadwalkan 10 menit lagi \"halo semua\"`\n"
    "`#jadwalkan jam 23.33 channel 1529495146515660953 \"Selamat malam\"`\n"
    "`#jadwalkan jam 23.33 <#1529495146515660953> \"Selamat malam\"`\n"
    "`#jadwalkan jam 23.33 channel 1529495146515660953 tag all \"Penting untuk semua\"`\n"
    "Lihat daftar: `#jadwal list`  |  Batalkan: `#jadwal batal 3`"
)


# ============================================================
# TABEL
# ============================================================

def siapkan_tabel():

    koneksi = get_connection()

    koneksi.execute("""
        CREATE TABLE IF NOT EXISTS jadwal_pesan (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id TEXT NOT NULL,
            channel_id TEXT NOT NULL,
            target_id TEXT,
            target_label TEXT,
            pesan TEXT NOT NULL,
            kirim_pada TEXT NOT NULL,
            dibuat_oleh TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            catatan TEXT,
            dibuat_pada TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    koneksi.execute("""
        CREATE INDEX IF NOT EXISTS idx_jadwal_status_waktu
        ON jadwal_pesan (status, kirim_pada)
    """)

    koneksi.commit()
    koneksi.close()


def _utc_str(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _dari_utc_str(teks):
    return datetime.strptime(teks, "%Y-%m-%d %H:%M:%S").replace(
        tzinfo=timezone.utc
    )


# ============================================================
# PARSER PERINTAH
# ============================================================

_RE_JAM = re.compile(
    r"\b(?:jam|pukul|pkl)\s*(\d{1,2})(?:\s*[.:]\s*(\d{2}))?"
    r"(?:\s*(pagi|siang|sore|malam))?\b",
    re.IGNORECASE,
)

_RE_KOLON = re.compile(r"\b(\d{1,2}):(\d{2})\b")

_RE_RELATIF = re.compile(
    r"\b(?:(\d+)\s*jam)?\s*(?:(\d+)\s*menit)?\s*lagi\b",
    re.IGNORECASE,
)

_RE_KUTIP = re.compile(r'["“”]([^"“”]{1,2000})["“”]')

_RE_MENTION = re.compile(r"<@!?(\d{15,25})>")
_RE_ID = re.compile(r"(?<!\d)(\d{17,20})(?!\d)")

# Server bisa ditulis eksplisit: Server <ID>, Guild <ID>, atau Server ID <ID>.
_RE_GUILD = re.compile(
    r"\b(?:server|guild)(?:\s+id)?\s*[:=]?\s*(\d{17,20})(?!\d)",
    re.IGNORECASE,
)

# Channel bisa ditulis sebagai mention Discord atau channel/kanal ID.
_RE_CHANNEL = re.compile(
    r"<#(\d{15,25})>|\b(?:channel|kanal)(?:\s+id)?\s*[:=]?\s*(\d{17,20})(?!\d)",
    re.IGNORECASE,
)

_RE_AKSI = re.compile(
    r"\b(tag|chat|kirim|kirimkan|bilang|bilangin|tulis|ketik|ingatkan|"
    r"remind|jadwalkan)\b",
    re.IGNORECASE,
)

_RE_NAMA_TARGET = re.compile(
    r"\btag\w*\s+(?:user\s+)?(?:bernama\s+|dengan\s+(?:nama\s+)?)?"
    r"(?:id\s+)?(@?[^\s\"“”<]+)",
    re.IGNORECASE,
)

_KATA_BUKAN_NAMA = {
    "user", "lalu", "dan", "di", "ke", "semua", "all", "everyone",
    "here", "orang", "dengan", "id", "nama", "bernama",
}


def _cari_relatif(teks):

    for m in _RE_RELATIF.finditer(teks):

        jam, menit = m.group(1), m.group(2)

        if jam or menit:
            return int(jam or 0), int(menit or 0)

    return None


def _sesuaikan_periode(jam, periode):

    periode = (periode or "").lower()

    if periode == "pagi":
        return 0 if jam == 12 else jam

    if periode == "siang":
        return jam + 12 if 1 <= jam <= 6 else jam

    if periode == "sore":
        return jam + 12 if jam < 12 else jam

    if periode == "malam":
        if jam == 12:
            return 0
        if 5 <= jam <= 11:
            return jam + 12
        return jam

    return jam


def mirip_jadwal(teks):
    """
    True kalau teks tampak seperti perintah jadwal pesan: ada waktu,
    ada kata aksi (tag/chat/kirim/...), dan ada isi (teks dalam kutip
    atau target ID/mention).
    """

    if not teks:
        return False

    ada_waktu = bool(
        _RE_JAM.search(teks)
        or _RE_KOLON.search(teks)
        or _cari_relatif(teks)
    )

    if not ada_waktu or not _RE_AKSI.search(teks):
        return False

    return bool(
        _RE_KUTIP.search(teks)
        or _RE_MENTION.search(teks)
        or _RE_ID.search(teks)
    )


def _tentukan_waktu(teks, sekarang):

    relatif = _cari_relatif(teks)

    if relatif:

        jam, menit = relatif

        return (sekarang + timedelta(hours=jam, minutes=menit)).replace(
            second=0, microsecond=0
        )

    cocok = _RE_JAM.search(teks)

    if cocok:
        jam = int(cocok.group(1))
        menit = int(cocok.group(2) or 0)
        jam = _sesuaikan_periode(jam, cocok.group(3))

    else:
        cocok = _RE_KOLON.search(teks)

        if not cocok:
            raise JadwalError(
                "Jamnya belum ketemu. Tulis misalnya `jam 19.33` atau "
                "`10 menit lagi`.\n" + CONTOH_FORMAT
            )

        jam = int(cocok.group(1))
        menit = int(cocok.group(2))

    if not (0 <= jam <= 23 and 0 <= menit <= 59):
        raise JadwalError(
            f"Jam `{cocok.group(0).strip()}` tidak valid (jam 0-23, menit 0-59)."
        )

    t = teks.lower()

    if re.search(r"\blusa\b", t):
        selisih_hari = 2
    elif re.search(r"\bbesok\b", t):
        selisih_hari = 1
    else:
        selisih_hari = 0

    tanggal = sekarang.date() + timedelta(days=selisih_hari)

    waktu = datetime.combine(tanggal, time(jam, menit), tzinfo=WIB)

    if waktu <= sekarang:

        if selisih_hari == 0:
            raise JadwalError(
                f"Jam {jam:02d}.{menit:02d} WIB hari ini sudah lewat "
                f"(sekarang {sekarang:%H.%M} WIB). Tambahkan kata `besok` "
                "kalau maksudnya besok."
            )

        raise JadwalError("Waktu yang dipilih sudah lewat.")

    return waktu


def parse_jadwal(teks, sekarang=None):
    """
    Return dict:
      {"waktu": datetime(WIB), "guild_id": int|None,
       "target_id": int|None, "target_nama": str|None,
       "pesan": str, "channel_id": int|None}
    Raise JadwalError (pesan ramah) kalau perintah kurang jelas.
    """

    sekarang = sekarang or datetime.now(WIB)

    teks = (teks or "").strip()

    # 1. Isi pesan: teks dalam tanda kutip. Dipisah dulu supaya ID/kata
    #    "tag" di dalam isi pesan tidak dikira target.
    kutip = _RE_KUTIP.search(teks)

    if kutip:
        pesan = kutip.group(1).strip()
        sisa = teks.replace(kutip.group(0), " ", 1)

    else:
        ke = list(re.finditer(
            r"\b(?:chat|bilang|bilangin|kirim|tulis|ketik)\s+(.+)$",
            teks, re.IGNORECASE | re.DOTALL,
        ))

        pesan = ke[-1].group(1).strip(" .!") if ke else ""
        sisa = teks[:ke[-1].start()] if ke else teks

        if (
            not pesan
            or _RE_ID.search(pesan)
            or _RE_MENTION.search(pesan)
            or re.search(r"\btag\b", pesan, re.IGNORECASE)
        ):
            raise JadwalError(
                "Isi pesannya belum jelas. Tulis isi pesan di dalam tanda "
                "kutip.\n" + CONTOH_FORMAT
            )

    if not pesan:
        raise JadwalError("Isi pesan kosong.\n" + CONTOH_FORMAT)

    if len(pesan) > MAKS_PESAN:
        raise JadwalError(f"Pesan terlalu panjang (maksimal {MAKS_PESAN} karakter).")

    # 2. Waktu
    waktu = _tentukan_waktu(sisa, sekarang)

    if waktu - sekarang > timedelta(days=MAKS_HARI_KE_DEPAN):
        raise JadwalError(
            f"Maksimal penjadwalan {MAKS_HARI_KE_DEPAN} hari ke depan."
        )

    # 3. Server tujuan. Hapus dulu agar ID server tidak dianggap ID member.
    guild_id = None
    sisa_target = sisa

    g = _RE_GUILD.search(sisa)
    if g:
        guild_id = int(g.group(1))
        sisa_target = sisa[:g.start()] + " " + sisa[g.end():]

    # 4. Channel tujuan. Hapus dulu agar ID channel tidak dianggap ID member.
    channel_id = None
    c = _RE_CHANNEL.search(sisa_target)
    if c:
        channel_id = int(c.group(1) or c.group(2))
        sisa_target = sisa_target[:c.start()] + " " + sisa_target[c.end():]

    # 5. Target tag-all atau target member.
    # `tag all`, `tag everyone`, dan `tag semua` berarti @everyone.
    target_id = None
    target_nama = None
    tag_all_re = re.compile(
        r"\btag\s+(?:all|everyone|semua)\b|\btag\s+@everyone\b",
        re.IGNORECASE,
    )
    tag_all = tag_all_re.search(sisa_target)

    if tag_all:
        target_nama = TARGET_ALL
        sisa_target = sisa_target[:tag_all.start()] + " " + sisa_target[tag_all.end():]
    else:
        m = _RE_MENTION.search(sisa_target)
        if m:
            target_id = int(m.group(1))
        else:
            m = _RE_ID.search(sisa_target)
            if m:
                target_id = int(m.group(1))
            else:
                m = _RE_NAMA_TARGET.search(sisa_target)
                if m:
                    kandidat = m.group(1).lstrip("@").strip(".,!?" )
                    if kandidat and kandidat.lower() not in _KATA_BUKAN_NAMA:
                        target_nama = kandidat

    return {
        "waktu": waktu,
        "guild_id": guild_id,
        "target_id": target_id,
        "target_nama": target_nama,
        "pesan": pesan,
        "channel_id": channel_id,
    }


# ============================================================
# DATABASE
# ============================================================

def hitung_pending(guild_id):

    koneksi = get_connection()

    n = koneksi.execute(
        "SELECT COUNT(*) FROM jadwal_pesan "
        "WHERE guild_id = ? AND status = 'pending'",
        (str(guild_id),),
    ).fetchone()[0]

    koneksi.close()

    return n


def tambah_jadwal(guild_id, channel_id, target_id, target_label,
                  pesan, waktu, dibuat_oleh):

    koneksi = get_connection()

    kursor = koneksi.execute(
        """
        INSERT INTO jadwal_pesan (
            guild_id, channel_id, target_id, target_label,
            pesan, kirim_pada, dibuat_oleh
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(guild_id), str(channel_id),
            str(target_id) if target_id else None,
            target_label, pesan, _utc_str(waktu), str(dibuat_oleh),
        ),
    )

    jadwal_id = kursor.lastrowid

    koneksi.commit()
    koneksi.close()

    return jadwal_id


def ambil_jatuh_tempo(sekarang_utc=None):
    """Jadwal berstatus pending yang waktunya sudah tiba (urut waktu)."""

    sekarang_utc = sekarang_utc or datetime.now(timezone.utc)

    koneksi = get_connection()

    baris = koneksi.execute(
        """
        SELECT * FROM jadwal_pesan
        WHERE status = 'pending' AND kirim_pada <= ?
        ORDER BY kirim_pada ASC, id ASC
        LIMIT 20
        """,
        (_utc_str(sekarang_utc),),
    ).fetchall()

    koneksi.close()

    return baris


def klaim_jadwal(jadwal_id):
    """
    Ubah pending -> proses. True hanya untuk SATU pemanggil, jadi satu
    jadwal tidak mungkin terkirim dua kali.
    """

    koneksi = get_connection()

    kursor = koneksi.execute(
        "UPDATE jadwal_pesan SET status = 'proses' "
        "WHERE id = ? AND status = 'pending'",
        (jadwal_id,),
    )

    berhasil = kursor.rowcount == 1

    koneksi.commit()
    koneksi.close()

    return berhasil


def tandai_jadwal(jadwal_id, status, catatan=None):

    koneksi = get_connection()

    koneksi.execute(
        "UPDATE jadwal_pesan SET status = ?, catatan = ? WHERE id = ?",
        (status, catatan, jadwal_id),
    )

    koneksi.commit()
    koneksi.close()


def pulihkan_jadwal_menggantung():
    """
    Jadwal berstatus 'proses' yang tertinggal karena bot mati di tengah
    pengiriman dikembalikan ke 'pending' (nanti dicek toleransi
    keterlambatannya seperti biasa).
    """

    koneksi = get_connection()

    koneksi.execute(
        "UPDATE jadwal_pesan SET status = 'pending' WHERE status = 'proses'"
    )

    koneksi.commit()
    koneksi.close()


def daftar_pending(guild_id, batas=10):

    koneksi = get_connection()

    baris = koneksi.execute(
        """
        SELECT * FROM jadwal_pesan
        WHERE guild_id = ? AND status = 'pending'
        ORDER BY kirim_pada ASC, id ASC
        LIMIT ?
        """,
        (str(guild_id), batas),
    ).fetchall()

    koneksi.close()

    return baris


def batalkan_jadwal(jadwal_id, guild_id):
    """True kalau ada jadwal pending milik server itu yang dibatalkan."""

    koneksi = get_connection()

    kursor = koneksi.execute(
        "UPDATE jadwal_pesan SET status = 'dibatalkan' "
        "WHERE id = ? AND guild_id = ? AND status = 'pending'",
        (jadwal_id, str(guild_id)),
    )

    berhasil = kursor.rowcount == 1

    koneksi.commit()
    koneksi.close()

    return berhasil


# ============================================================
# FORMAT TAMPILAN
# ============================================================

def format_waktu(dt):

    d = dt.astimezone(WIB)

    return (
        f"{HARI[d.weekday()]}, {d.day} {BULAN[d.month]} {d.year} "
        f"pukul {d:%H:%M} WIB"
    )


def waktu_baris(baris):
    """datetime(WIB) dari baris database."""

    return _dari_utc_str(baris["kirim_pada"]).astimezone(WIB)


def terlambat_menit(baris, sekarang_utc=None):

    sekarang_utc = sekarang_utc or datetime.now(timezone.utc)

    return (sekarang_utc - _dari_utc_str(baris["kirim_pada"])).total_seconds() / 60


def sisa_waktu_teks(waktu, sekarang=None):

    sekarang = sekarang or datetime.now(WIB)

    detik = max(0, int((waktu - sekarang).total_seconds()))

    menit, _ = divmod(detik, 60)
    jam, menit = divmod(menit, 60)
    hari, jam = divmod(jam, 24)

    bagian = []

    if hari:
        bagian.append(f"{hari} hari")
    if jam:
        bagian.append(f"{jam} jam")
    if menit or not bagian:
        bagian.append(f"{menit} menit")

    return " ".join(bagian) + " lagi"