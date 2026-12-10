"""
services/lirik_jockie.py
ALGI ASISTEN - Lirik otomatis untuk bot musik Jockie Music dan Lara.

Cara kerja:
- Jockie Music : embed "Started playing [Judul by Artis](link)"
- Lara         : embed "Song Added to Queue #1", "Now Playing", atau
                 "MUSIC PANEL" berisi `Artis - Judul (Official Video)`
                 dan durasi lagu.
  (Lara "Added to Queue #2" dst hanya antrean, jadi dilewati. Lagu itu
   diproses saat panelnya muncul ketika giliran diputar.)
- Pesan "Stopped playing" mereset ingatan lagu, jadi lagu yang sama
  bisa tampil lagi kalau diputar ulang setelah stop.

Berjalan di channel mana pun tempat bot musik mengirim pesan lagu, tanpa
perlu daftar channel. Sumber lirik: LRCLIB (https://lrclib.net), gratis
tanpa API key. Durasi dan kemiripan judul/artis dipakai supaya tidak
salah lagu.

PENGATURAN (.env), semuanya OPSIONAL:
  LIRIK_BARIS_CUPLIKAN=4
      Kosong/0 = tampilkan lirik penuh (default).
      Isi 1-8 = hanya cuplikan sekian baris + tombol "Lirik lengkap".
  LIRIK_CHANNEL_IDS=id1,id2
      Kosong = semua channel (default). Diisi = hanya channel itu.
  JOCKIE_BOT_IDS= / LARA_BOT_IDS=
      ID bot musik (pisah koma). Kosong = dikenali dari namanya
      (kata utuh "jockie" / "lara").

main.py:
  if await lirik_jockie.handle_message(message): return
  @bot.event
  async def on_message_edit(before, after):
      await lirik_jockie.handle_message_edit(before, after)
"""

from __future__ import annotations

import asyncio
import difflib
import os
import re
import time
from collections import OrderedDict, deque
from typing import NamedTuple
from urllib.parse import quote_plus

import aiohttp
import discord


# ==========================================
# KONSTANTA
# ==========================================

LRCLIB_GET = "https://lrclib.net/api/get"
LRCLIB_SEARCH = "https://lrclib.net/api/search"
HEADER_HTTP = {"User-Agent": "ALGI-ASISTEN/1.0 (Discord bot)"}

TIMEOUT_DETIK = 10
TOLERANSI_DURASI = 20          # detik
MIN_MIRIP_JUDUL = 0.6
MIN_MIRIP_ARTIS = 0.5
TTL_DEDUP_DETIK = 15 * 60
TTL_CACHE_ADA = 6 * 60 * 60
TTL_CACHE_KOSONG = 2 * 60
MAKS_CACHE = 200
JEDA_CARI_LAGI_DETIK = 10
MAKS_KARAKTER = 3800           # per embed (limit Discord 4096)
MAKS_EMBED = 5                 # batas pesan per lagu (jaga-jaga data aneh)


# ==========================================
# STATE SEMENTARA (tanpa database)
# ==========================================

_lagu_terakhir: dict[int, tuple[str, float]] = {}
_riwayat: dict[int, deque] = {}
_cache: "OrderedDict[str, tuple[float, dict | None]]" = OrderedDict()
_sesi_http: aiohttp.ClientSession | None = None


class Lagu(NamedTuple):
    judul: str
    artis: str
    durasi: int | None


_lagu_sekarang: dict[int, Lagu] = {}


def lagu_sekarang(guild_id):
    """Lagu yang terakhir diputar bot musik di server ini (None kalau sudah Stop)."""
    return _lagu_sekarang.get(guild_id)


# ==========================================
# KONFIGURASI (.env dibaca saat dipakai)
# ==========================================

def _baris_cuplikan():
    """0 = lirik penuh. 1-8 = mode cuplikan."""
    try:
        n = int(os.getenv("LIRIK_BARIS_CUPLIKAN", "0") or 0)
    except ValueError:
        return 0
    return 0 if n <= 0 else min(n, 8)


def _id_env(nama):
    return {int(x) for x in re.findall(r"\d+", os.getenv(nama, ""))}


# ==========================================
# PEMBERSIH TEKS
# ==========================================

_KATA_NOISE = re.compile(
    r"\b(official\s+music\s+video|official\s+video|official\s+audio|"
    r"official\s+lyric\s+video|music\s+video|lyric\s+video|lyrics?|"
    r"lirik|video\s+klip|4k)\b",
    re.IGNORECASE,
)

# Emoji kustom Discord <:nama:123> / <a:nama:123> dan shortcode :nama:
_POLA_EMOJI = re.compile(
    r"<a?:\w+:\d+>|:[A-Za-z_][A-Za-z0-9_]{1,31}:"
)


def _bersihkan_markdown(teks):
    teks = _POLA_EMOJI.sub(" ", teks or "")
    teks = re.sub(r"[*_`~]", "", teks)
    return re.sub(r"\s+", " ", teks).strip()


def _bersihkan_judul(judul):
    """Buang bagian setelah '|', isi (...) / [...], dan kata noise YouTube."""
    judul = (judul or "").split("|")[0]
    judul = re.sub(r"\s*[\(\[].*?[\)\]]", "", judul)
    hasil = re.sub(r"\s+", " ", _KATA_NOISE.sub("", judul)).strip(" -–—")
    if not hasil:
        hasil = re.sub(r"\s+", " ", judul).strip(" -–—")
    return hasil


def _aman(teks):
    return discord.utils.escape_markdown(discord.utils.escape_mentions(teks or ""))


# ==========================================
# PENGENAL BOT MUSIK
# ==========================================

_POLA_JOCKIE = re.compile(r"\bjockie\b", re.IGNORECASE)
_POLA_LARA = re.compile(r"\blara\b", re.IGNORECASE)


def _bot_cocok(message, pola, nama_env):
    ids = _id_env(nama_env)
    if ids:
        return message.author.id in ids
    nama = f"{message.author.name} {getattr(message.author, 'display_name', '')}"
    return bool(pola.search(nama))


def _teks_pesan(message):
    teks = [message.content or ""]
    for embed in message.embeds:
        teks.append(embed.description or "")
        teks.append(embed.title or "")
        if embed.author and embed.author.name:
            teks.append(embed.author.name)
    return teks


# ==========================================
# JOCKIE MUSIC
# ==========================================

def baca_lagu_jockie(message):
    """Return Lagu kalau ini pesan 'Started playing' Jockie, kalau bukan None."""
    for teks in _teks_pesan(message):
        if "started playing" not in teks.lower():
            continue

        cocok = re.search(
            r"started playing\s+\[(.+?)\]\(", teks, re.IGNORECASE | re.DOTALL
        )
        if not cocok:
            cocok = re.search(r"started playing\s+(.+)", teks, re.IGNORECASE)
        if not cocok:
            continue

        info = _bersihkan_markdown(cocok.group(1))
        if " by " in info:
            judul, artis = info.rsplit(" by ", 1)
        else:
            judul, artis = info, ""

        judul, artis = judul.strip(), artis.strip()
        if judul:
            return Lagu(judul, artis, None)

    return None


# ==========================================
# LARA
# ==========================================

_PENANDA_LARA = (
    "song added to queue", "now playing", "started playing", "music panel"
)
_POLA_POSISI = re.compile(r"#\s*(\d+)")
_POLA_DURASI = re.compile(
    r"\[\s*(?:(\d+)\s*h\s*)?(?:(\d+)\s*m\s*)?(\d+)\s*s\s*\]\s*$",
    re.IGNORECASE,
)


def _durasi_teks(teks):
    """'4m 4s' / '1h 2m 3s' -> detik. None kalau bukan durasi."""
    m = re.fullmatch(
        r"\s*`?\s*(?:(\d+)\s*h\s*)?(?:(\d+)\s*m\s*)?(?:(\d+)\s*s)?\s*`?\s*",
        teks or "",
        re.IGNORECASE,
    )
    if not m or not any(m.groups()):
        return None
    jam, menit, detik = (int(x or 0) for x in m.groups())
    return (jam * 3600 + menit * 60 + detik) or None


def baca_lagu_lara(message):
    """
    Return Lagu kalau ini pesan lagu yang SEDANG diputar Lara, kalau bukan None.
    Judul berasal dari judul video YouTube, biasanya 'Artis - Judul (Official Video)'.
    """
    for embed in message.embeds:
        penanda = " ".join([
            embed.title or "",
            (embed.author.name if embed.author and embed.author.name else ""),
        ]).lower()

        if not any(p in penanda for p in _PENANDA_LARA):
            continue

        # "Added to Queue #2" dst = antrean saja, bukan yang sedang diputar.
        if "added to queue" in penanda:
            posisi = _POLA_POSISI.search(penanda)
            if posisi and int(posisi.group(1)) > 1:
                continue

        # Emoji kustom di depan judul (panel Lara) dibuang dulu.
        teks = _POLA_EMOJI.sub(" ", (embed.description or "").replace("`", ""))
        teks = re.sub(r"\s+", " ", teks).strip()

        durasi = None
        m = _POLA_DURASI.search(teks)
        if m:
            jam, menit, detik = (int(x or 0) for x in m.groups())
            durasi = (jam * 3600 + menit * 60 + detik) or None
            teks = teks[:m.start()].strip()

        # MUSIC PANEL menaruh durasi di field "Music Duration".
        if not durasi:
            for f in getattr(embed, "fields", []):
                if "duration" in (f.name or "").lower():
                    durasi = _durasi_teks(f.value)
                    break

        # Link markdown: [Judul](https://...) -> Judul
        teks = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", teks)
        teks = _bersihkan_markdown(teks)

        judul_bersih = _bersihkan_judul(teks)
        if not judul_bersih:
            continue

        bagian = re.split(r"\s+[-–—]\s+", judul_bersih, maxsplit=1)
        if len(bagian) == 2:
            artis, judul = bagian
        else:
            artis, judul = "", judul_bersih

        judul, artis = judul.strip(), artis.strip()
        if judul:
            return Lagu(judul, artis, durasi)

    return None


# ==========================================
# DETEKSI STOP
# ==========================================

_POLA_STOP = re.compile(r"stopped playing", re.IGNORECASE)


def _pesan_stop(message):
    return any(_POLA_STOP.search(t) for t in _teks_pesan(message))


# ==========================================
# PENCARIAN LIRIK (LRCLIB)
# ==========================================

async def _sesi():
    global _sesi_http
    if _sesi_http is None or _sesi_http.closed:
        _sesi_http = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=TIMEOUT_DETIK),
            headers=HEADER_HTTP,
        )
    return _sesi_http


async def tutup():
    """Panggil saat bot dimatikan (opsional)."""
    global _sesi_http
    if _sesi_http is not None and not _sesi_http.closed:
        await _sesi_http.close()
    _sesi_http = None


async def _ambil(sesi, url, params):
    try:
        async with sesi.get(url, params=params) as resp:
            if resp.status != 200:
                return []
            data = await resp.json(content_type=None)
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
        return []

    if isinstance(data, dict):
        return [data]
    if isinstance(data, list):
        return [d for d in data if isinstance(d, dict)]
    return []


def _norm(teks):
    return re.sub(r"[^a-z0-9]", "", (teks or "").lower())


def _mirip(a, b):
    """Skor kemiripan 0-1 antara dua teks (abaikan simbol/huruf besar)."""
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    pendek, panjang = sorted((a, b), key=len)
    if len(pendek) >= 3 and pendek in panjang and len(pendek) / len(panjang) >= 0.5:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def _pilih(items, lagu_judul, lagu_artis, durasi):
    """
    Pilih item berlirik yang BENAR-BENAR lagu yang dimaksud:
    judul (dan artis) harus mirip, durasi harus dekat kalau diketahui.
    """
    terbaik, selisih_terbaik = None, None

    for item in items:
        lirik = item.get("plainLyrics")
        if not isinstance(lirik, str) or not lirik.strip() or item.get("instrumental"):
            continue

        track = item.get("trackName") or item.get("name") or ""
        artist = item.get("artistName") or ""

        normal = (
            _mirip(track, lagu_judul) >= MIN_MIRIP_JUDUL
            and (not lagu_artis or _mirip(artist, lagu_artis) >= MIN_MIRIP_ARTIS)
        )
        terbalik = bool(lagu_artis) and (
            _mirip(track, lagu_artis) >= MIN_MIRIP_JUDUL
            and _mirip(artist, lagu_judul) >= MIN_MIRIP_ARTIS
        )

        if not (normal or terbalik):
            continue

        dur = item.get("duration")

        if durasi and isinstance(dur, (int, float)):
            selisih = abs(dur - durasi)
            if selisih > TOLERANSI_DURASI:
                continue
        elif durasi:
            selisih = TOLERANSI_DURASI
        else:
            selisih = 0

        if terbaik is None or selisih < selisih_terbaik:
            terbaik, selisih_terbaik = item, selisih

    return terbaik


_KATA_ID = frozenset(
    "yang dan aku kamu tak tidak di ini itu dengan untuk kau ku mu dia akan ada "
    "pada bukan saat hanya apa cinta hati kita sayang masih dalam sudah jangan "
    "ke dari juga bisa karena tapi kalau seperti tanpa selalu".split()
)
_KATA_EN = frozenset(
    "the you and i me my to love your in it is be we that of this on with for "
    "are just like know baby when what she he they her his was but not all "
    "got can yeah oh don't i'm you're it's one time want need".split()
)


def _deteksi_bahasa(lirik):
    """Konservatif: kalau ragu, tidak menulis bahasa sama sekali."""
    kata = re.findall(r"[a-zA-Z']+", lirik.lower())
    id_skor = sum(1 for k in kata if k in _KATA_ID)
    en_skor = sum(1 for k in kata if k in _KATA_EN)

    if id_skor + en_skor < 8:
        return None
    if id_skor >= en_skor * 1.5:
        return "Indonesia"
    if en_skor >= id_skor * 1.5:
        return "Inggris"
    return None


def _kunci_cache(lagu):
    return f"{_norm(lagu.artis)}|{_norm(lagu.judul)}"


async def cari_lirik(lagu, paksa=False):
    """
    Return dict {"lirik", "bahasa"} atau None kalau tidak ketemu.
    Tidak pernah melempar exception jaringan.
    """
    kunci = _kunci_cache(lagu)
    sekarang = time.monotonic()

    if not paksa and kunci in _cache:
        waktu, hasil = _cache[kunci]
        ttl = TTL_CACHE_ADA if hasil else TTL_CACHE_KOSONG
        if sekarang - waktu < ttl:
            _cache.move_to_end(kunci)
            return hasil

    judul = _bersihkan_judul(lagu.judul)
    artis = lagu.artis.strip()
    if not judul:
        return None

    percobaan = []
    if artis and lagu.durasi:
        percobaan.append((LRCLIB_GET, {
            "track_name": judul, "artist_name": artis, "duration": lagu.durasi
        }))
    if artis:
        percobaan.append((LRCLIB_SEARCH, {"track_name": judul, "artist_name": artis}))
        percobaan.append((LRCLIB_SEARCH, {"track_name": artis, "artist_name": judul}))
    percobaan.append((LRCLIB_SEARCH, {"q": f"{artis} {judul}".strip()}))
    if artis:
        percobaan.append((LRCLIB_SEARCH, {"q": judul}))

    hasil = None
    sesi = await _sesi()

    for url, params in percobaan:
        item = _pilih(await _ambil(sesi, url, params), judul, artis, lagu.durasi)
        if item:
            lirik = item["plainLyrics"].strip()
            hasil = {"lirik": lirik, "bahasa": _deteksi_bahasa(lirik)}
            break

    _cache[kunci] = (sekarang, hasil)
    _cache.move_to_end(kunci)
    while len(_cache) > MAKS_CACHE:
        _cache.popitem(last=False)

    return hasil


# ==========================================
# TAMPILAN
# ==========================================

def _nama_lagu(lagu):
    return lagu.judul + (f" — {lagu.artis}" if lagu.artis else "")


def _cuplikan(lirik, maks_baris):
    """Ambil beberapa baris pertama (bait tetap terpisah). Return (teks, terpotong)."""
    hasil, hitung = [], 0

    for baris in lirik.splitlines():
        baris = baris.strip()
        if baris:
            if hitung >= maks_baris:
                return "\n".join(hasil).rstrip(), True
            hasil.append(baris)
            hitung += 1
        elif hasil and hasil[-1] != "":
            hasil.append("")

    return "\n".join(hasil).rstrip(), False


def _potong_lirik(lirik):
    """Pecah lirik panjang jadi beberapa bagian, dipotong di batas baris."""
    bagian, sekarang = [], ""

    for baris in lirik.splitlines():
        baris = baris[:MAKS_KARAKTER]
        if len(sekarang) + len(baris) + 1 > MAKS_KARAKTER:
            bagian.append(sekarang.strip())
            sekarang = ""
        sekarang += baris + "\n"

    if sekarang.strip():
        bagian.append(sekarang.strip())

    return [b for b in bagian if b]


def _embeds_lirik(lagu, hasil):
    """Daftar embed lirik: penuh (default) atau cuplikan kalau diatur di .env."""
    judul = f"🎵 {_aman(_nama_lagu(lagu))}"[:256]
    n = _baris_cuplikan()

    if n:
        potongan, terpotong = _cuplikan(hasil["lirik"], n)
        isi = "\n".join(f"> {b}" if b else ">" for b in potongan.splitlines())
        if terpotong:
            isi += "\n> …"
        bagian = [isi]
    else:
        bagian = _potong_lirik(hasil["lirik"])[:MAKS_EMBED] or [hasil["lirik"][:MAKS_KARAKTER]]

    embeds = [
        discord.Embed(
            title=judul if i == 0 else None,
            description=b[:4000],
            color=discord.Color.blurple(),
        )
        for i, b in enumerate(bagian)
    ]

    footer = "Lirik dari LRCLIB"
    if hasil.get("bahasa"):
        footer += f" • {hasil['bahasa']}"
    footer += " • ALGI ASISTEN"
    embeds[-1].set_footer(text=footer)

    return embeds


def _embed_tidak_ketemu(lagu):
    return discord.Embed(
        title=f"🎵 {_aman(_nama_lagu(lagu))}"[:256],
        description=(
            "Lirik lagu ini belum ketemu. Coba tombol **Cari lagi**, "
            "atau cari manual lewat tombol **Lirik lengkap**."
        ),
        color=discord.Color.orange(),
    )


# ==========================================
# TOMBOL (hanya untuk "tidak ketemu" dan mode cuplikan)
# ==========================================

class LirikView(discord.ui.View):

    def __init__(self, lagu, guild_id):
        super().__init__(timeout=600)
        self.lagu = lagu
        self.guild_id = guild_id
        self.pesan = None
        self._terakhir = 0.0

        kueri = quote_plus(f"{lagu.artis} {lagu.judul} lirik".strip())
        self.add_item(discord.ui.Button(
            label="Lirik lengkap",
            emoji="🔗",
            style=discord.ButtonStyle.link,
            url=f"https://www.google.com/search?q={kueri}"[:512],
        ))

    @discord.ui.button(label="Cari lagi", emoji="🔄", style=discord.ButtonStyle.secondary)
    async def cari_lagi(self, interaction: discord.Interaction, button: discord.ui.Button):
        sekarang = time.monotonic()
        if sekarang - self._terakhir < JEDA_CARI_LAGI_DETIK:
            await interaction.response.send_message(
                "Tunggu sebentar sebelum cari lagi.", ephemeral=True
            )
            return
        self._terakhir = sekarang

        await interaction.response.defer(ephemeral=True, thinking=True)

        try:
            hasil = await cari_lirik(self.lagu, paksa=True)
        except Exception as err:
            print(f"[LIRIK] Cari lagi gagal: {type(err).__name__}: {err}")
            hasil = None

        if not hasil:
            await interaction.followup.send(
                "Masih belum ketemu liriknya.", ephemeral=True
            )
            return

        for embed in _embeds_lirik(self.lagu, hasil):
            await interaction.followup.send(embed=embed, ephemeral=True)

    @discord.ui.button(label="Riwayat", emoji="🕘", style=discord.ButtonStyle.secondary)
    async def riwayat(self, interaction: discord.Interaction, button: discord.ui.Button):
        data = list(_riwayat.get(self.guild_id, []))

        if not data:
            await interaction.response.send_message(
                "Belum ada riwayat pencarian.", ephemeral=True
            )
            return

        baris = [
            f"{i}. {_aman(nama)} — {status}"
            for i, (nama, status) in enumerate(reversed(data), start=1)
        ]
        await interaction.response.send_message(
            "**🕘 Pencarian lirik terakhir:**\n" + "\n".join(baris),
            ephemeral=True,
        )

    async def on_timeout(self):
        try:
            self.remove_item(self.cari_lagi)
            self.remove_item(self.riwayat)
            if self.pesan is not None:
                await self.pesan.edit(view=self)
        except (discord.HTTPException, AttributeError):
            pass


# ==========================================
# PEMROSES UTAMA
# ==========================================

def _kanal_boleh(channel):
    """Kosong = semua channel. Diisi di .env = hanya channel itu."""
    ids = _id_env("LIRIK_CHANNEL_IDS")

    if not ids:
        return True

    return channel.id in ids or getattr(channel, "parent_id", None) in ids


async def _proses(message, dari_edit=False):

    if not message.author.bot or message.guild is None:
        return False

    saya = message.guild.me
    if saya is not None and message.author.id == saya.id:
        return False

    dari_jockie = _bot_cocok(message, _POLA_JOCKIE, "JOCKIE_BOT_IDS")
    dari_lara = _bot_cocok(message, _POLA_LARA, "LARA_BOT_IDS")

    if not (dari_jockie or dari_lara):
        return False

    if not _kanal_boleh(message.channel):
        return True

    id_server = message.guild.id

    if _pesan_stop(message):
        _lagu_terakhir.pop(id_server, None)
        _lagu_sekarang.pop(id_server, None)
        return True

    lagu = None
    if dari_jockie:
        lagu = baca_lagu_jockie(message)
    if lagu is None and dari_lara:
        lagu = baca_lagu_lara(message)
    if lagu is None:
        return False

    # Deduplikasi (cek dan set tanpa await di antaranya, jadi aman dari race).
    kunci = _kunci_cache(lagu)
    sekarang = time.monotonic()
    sebelumnya = _lagu_terakhir.get(id_server)

    if sebelumnya and sebelumnya[0] == kunci and sekarang - sebelumnya[1] < TTL_DEDUP_DETIK:
        return True

    # Hasil EDIT hanya dianggap "ganti lagu" kalau sebelumnya sudah ada lagu
    # berjalan (mencegah lirik muncul lagi akibat edit panel setelah Stop).
    if dari_edit and sebelumnya is None:
        return True

    _lagu_terakhir[id_server] = (kunci, sekarang)
    _lagu_sekarang[id_server] = lagu

    if saya is not None:
        izin = message.channel.permissions_for(saya)
        if not (izin.send_messages and izin.embed_links):
            print(
                f"[LIRIK] Tidak ada izin Send Messages/Embed Links di "
                f"#{getattr(message.channel, 'name', message.channel.id)}."
            )
            return True

    try:
        hasil = await cari_lirik(lagu)
    except Exception as err:
        print(f"[LIRIK] Pencarian gagal: {type(err).__name__}: {err}")
        hasil = None

    _riwayat.setdefault(id_server, deque(maxlen=5)).append(
        (_nama_lagu(lagu), "ketemu" if hasil else "tidak ketemu")
    )

    if hasil:
        embeds = _embeds_lirik(lagu, hasil)
        pakai_tombol = _baris_cuplikan() > 0
    else:
        embeds = [_embed_tidak_ketemu(lagu)]
        pakai_tombol = True

    view = LirikView(lagu, id_server) if pakai_tombol else None

    for i, embed in enumerate(embeds):
        kwargs = {
            "embed": embed,
            "allowed_mentions": discord.AllowedMentions.none(),
        }
        terakhir = i == len(embeds) - 1
        if view is not None and terakhir:
            kwargs["view"] = view

        try:
            pesan = await message.channel.send(**kwargs)
        except discord.HTTPException as err:
            print(f"[LIRIK] Gagal kirim pesan: {err}")
            break

        if view is not None and terakhir:
            view.pesan = pesan

    return True


async def handle_message(message, dari_edit=False):
    """
    Panggil di awal on_message (sebelum pengecekan 'abaikan bot').
    True kalau pesan itu pesan bot musik yang ditangani. Tidak pernah
    melempar exception.
    """
    try:
        return await _proses(message, dari_edit)
    except Exception as err:
        print(f"[LIRIK] Error tak terduga: {type(err).__name__}: {err}")
        return False


async def handle_message_edit(before, after):
    """Untuk on_message_edit: proses panel/embed bot musik yang berubah (ganti lagu)."""
    try:
        if not after.embeds:
            return False
        if [e.to_dict() for e in before.embeds] == [e.to_dict() for e in after.embeds]:
            return False
        return await handle_message(after, dari_edit=True)
    except Exception as err:
        print(f"[LIRIK] Error edit: {type(err).__name__}: {err}")
        return False