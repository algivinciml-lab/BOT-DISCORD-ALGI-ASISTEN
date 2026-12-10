"""
services/neptune_setup.py

Setup Neptune Server oleh ALGI ASISTEN (khusus Bos Algi).
File ini BERDIRI SENDIRI: tidak mengubah services/server_setup.py
(setup Gen Z Server tetap utuh), hanya meminjam helper-nya.

Yang dikerjakan:
  1. Channel welcome : embed sambutan + file GIF/banner (satu pesan)
  2. Channel rules   : embed Aturan Komunitas, Tentang Server, dan Help
  3. Category atas: VERIFIKASI (welcome), ANNOUNCEMENT, LOBBY
  4. Category BOT AREA (dibuat kalau belum ada), isinya channel bot,
     dan channel PALING ATAS = info-bot (fitur & cara pakai
     ALGI ASISTEN, Ciel, Jockie Music)

Perintah (khusus Bos Algi):
  #setupneptune            -> PREVIEW saja (tidak mengubah apa pun)
  #setupneptune jalankan   -> jalankan semuanya
  #setupneptune teks       -> kirim ulang semua teks/embed saja

Aman dijalankan berulang: channel yang sudah ada dipakai lagi dan
TIDAK diganti nama; yang dihapus hanya pesan lama milik BOT sendiri
di channel welcome, rules, dan info-bot. Tidak ada channel yang dihapus.

JANGAN jalankan #setupserver di Neptune Server: perintah itu khusus
Gen Z Server dan akan membuat category/role Gen Z di sini.
"""

import os
import re

import discord

from services.server_setup import (
    _cari_banner,
    _cari_kategori,
    _cari_role,
    _edit_aman,
    _kirim_laporan,
    _normal,
    _pastikan_bisa_kirim,
    _pecah,
)

try:
    from services.identity import DAILY_LIMIT_USER
except Exception:
    DAILY_LIMIT_USER = 10


# ==========================================
# KONFIGURASI (aman diedit)
# ==========================================

NAMA_SERVER = "Neptune Server"
TANGGAL_BERDIRI = "30 Juni 2021"
PENDIRI = "Haneev pukimay"

# Biru laut dalam, selaras dengan logo trisula.
WARNA_NEPTUNE = discord.Colour.from_rgb(52, 120, 200)

# False = "#setupneptune jalankan" TIDAK menyusun ulang category/channel
# (layout sudah kamu atur sendiri), hanya mengirim teks. Ubah ke True kalau
# ingin bot merapikan category lagi.
ATUR_STRUKTUR = False

# Category di bagian atas server, berurutan dari ATAS. Gaya nama mengikuti
# category 「 ✦ 📋 | ... ✦ 」 yang sudah ada.
# (nama category, [kunci pencocok category], [[kunci channel], ...])
# Category yang sudah ada dipakai lagi (nama TIDAK diubah); channel
# dipindah tanpa diganti nama dan izin khususnya tidak ditimpa.
GRUP_ATAS = [
    ("「 ✦ ✅ | VERIFIKASI ✦ 」", ["verifikasi", "verif"],
     [["welcome"]]),
    ("「 ✦ 📢 | ANNOUNCEMENT ✦ 」", ["announcement"],
     [["announcements"]]),
    ("「 ✦ 🏠 | LOBBY ✦ 」", ["lobby"],
     [["clipshighlights"], ["help"]]),
]

NAMA_KATEGORI_BOT = "BOT AREA"
KEY_KATEGORI_BOT = ["botarea"]

# (kunci, nama kalau dibuat baru, [nama lama yang dicocokkan], topik,
#  read-only?)
# Urutan di sini = urutan channel di category (info-bot paling atas).
# Channel yang SUDAH ada hanya dipindah ke BOT AREA, namanya tidak diubah.
BOT_CHANNELS = [
    ("info", "📖｜info-bot", ["infobot"],
     "Fitur dan cara memakai ALGI ASISTEN, Ciel, dan Jockie Music.", True),
    ("botchat", "🤖｜bot-chat", ["botchat", "algiasisten"],
     "Ngobrol dengan ALGI ASISTEN. Ketik # diikuti pertanyaanmu.", False),
    ("botlagu", "🎵｜bot-lagu", ["botlagu", "botmusic"],
     "Request dan putar musik lewat Jockie Music (m!p judul lagu).", False),
    ("botciel", "✨｜bot-ciel", ["botciel", "ciel"],
     "Pakai command Ciel di sini. Ketik /help untuk daftar command.", False),
    ("botprivate", "🔒｜bot-private", ["botprivate"],
     "Chat bot yang tidak mau dilihat ramai-ramai.", False),
]

# Kunci pencarian channel lain yang dipakai di teks / tombol.
KUNCI_CHANNEL = {
    "welcome": ["welcome"],
    "rules": ["rules"],
    "about": ["aboutserver"],
    "nobar": ["pengumumannobar"],
    "kuis": ["kuisbot"],
    "percakapan": ["percakapan"],
    "announcements": ["announcements"],
    "clips": ["clipshighlights"],
}

_FOLDER_PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Banner khusus Neptune dicari dulu; kalau tidak ada, pakai banner
# yang sama dengan server_setup (start_here.gif / start_here.png).
KANDIDAT_BANNER = [
    os.path.join(_FOLDER_PROJECT, "assets", "neptune_banner.gif"),
    os.path.join(_FOLDER_PROJECT, "assets", "neptune_banner.png"),
    os.path.join(_FOLDER_PROJECT, "neptune_banner.gif"),
    os.path.join(_FOLDER_PROJECT, "neptune_banner.png"),
]

IZIN_WAJIB = (
    "view_channel", "send_messages", "embed_links", "attach_files",
    "read_message_history", "manage_channels",
)

_SEDANG_SETUP = set()


# ==========================================
# HELPER
# ==========================================

def _cari_banner_neptune():
    for path in KANDIDAT_BANNER:
        if os.path.exists(path):
            return path
    return _cari_banner()


def _cari_teks(guild, keys, dipakai=None):
    for c in guild.text_channels:
        if _normal(c.name) in keys and (not dipakai or c.id not in dipakai):
            return c
    return None


def _peta(guild):
    peta = {k: _cari_teks(guild, v) for k, v in KUNCI_CHANNEL.items()}
    for kunci, _nama, keys, _topik, _ro in BOT_CHANNELS:
        peta[kunci] = _cari_teks(guild, keys)
    return peta


def _m(peta, kunci):
    ch = peta.get(kunci)
    return ch.mention if ch else f"#{kunci}"


def _izin_kurang(guild):
    p = guild.me.guild_permissions
    if p.administrator:
        return []
    return [i for i in IZIN_WAJIB if not getattr(p, i, False)]


def _view_link(guild, daftar):
    view = discord.ui.View(timeout=None)
    for label, emoji, ch in daftar:
        if ch is not None:
            view.add_item(discord.ui.Button(
                style=discord.ButtonStyle.link, label=label, emoji=emoji,
                url=f"https://discord.com/channels/{guild.id}/{ch.id}",
            ))
    return view if view.children else None


async def _hapus_pesan_bot(ch):
    """Hapus pesan lama milik BOT saja (pesan member tidak disentuh)."""
    try:
        await ch.purge(
            limit=100,
            check=lambda m: m.author.id == ch.guild.me.id,
            reason="ALGI ASISTEN: ganti teks lama",
        )
    except (discord.Forbidden, discord.HTTPException):
        pass


def _overwrites_info(guild):
    # Semua bisa melihat, hanya bot + owner/admin yang bisa kirim.
    ow = {
        guild.default_role: discord.PermissionOverwrite(
            view_channel=True, read_message_history=True,
            send_messages=False, add_reactions=True,
            create_public_threads=False, create_private_threads=False,
            send_messages_in_threads=False,
        ),
        guild.me: discord.PermissionOverwrite(
            view_channel=True, read_message_history=True,
            send_messages=True, embed_links=True, attach_files=True,
            add_reactions=True,
        ),
    }
    for nama in ("owner", "admin"):
        role = _cari_role(guild, nama, longgar=True)
        if role is not None:
            ow[role] = discord.PermissionOverwrite(
                send_messages=True, embed_links=True, attach_files=True,
            )
    return ow


# ==========================================
# EMBED: WELCOME & RULES CHANNEL
# ==========================================

def _embed_welcome(peta):
    e = discord.Embed(
        title=f"Selamat datang di {NAMA_SERVER}",
        description=(
            "Server komunitas untuk gamer dan teman nongkrong. "
            "Luangkan satu menit untuk tiga langkah di bawah sebelum mulai."
        ),
        colour=WARNA_NEPTUNE,
    )
    e.add_field(
        name="Mulai dari sini",
        value=(
            f"**1.** Baca peraturan di {_m(peta, 'rules')}\n"
            f"**2.** Kenali server di {_m(peta, 'about')}\n"
            f"**3.** Perkenalkan dirimu di {_m(peta, 'percakapan')}"
        ), inline=False)
    e.add_field(
        name="Bot di server",
        value=(
            f"{_m(peta, 'botchat')}: tanya jawab dengan ALGI ASISTEN\n"
            f"{_m(peta, 'botlagu')}: putar musik\n"
            f"{_m(peta, 'info')}: panduan semua bot"
        ), inline=False)
    e.set_footer(text=f"{NAMA_SERVER} • Sejak 2021")
    return e


def _embed_rules(peta):
    e = discord.Embed(
        title=f"Peraturan {NAMA_SERVER}",
        description=(
            "Berlaku di semua channel teks dan voice. Dengan tetap berada "
            "di server ini, kamu dianggap menyetujui seluruh peraturan di "
            "bawah."
        ),
        colour=WARNA_NEPTUNE,
    )
    aturan = [
        ("1. Tidak spam",
         "Jangan mengirim pesan berulang, membanjiri channel, atau "
         "mention berlebihan. Pakai command bot hanya di channel bot."),
        ("2. Tidak ada jual beli",
         "Dilarang berjualan, menawarkan jasa berbayar, atau menjadi "
         "perantara transaksi dalam bentuk apa pun. Komunitas tidak "
         "menanggung dan tidak menjamin transaksi antar-member; segala "
         "risikonya menjadi tanggung jawab masing-masing."),
        ("3. Tidak ada konten dewasa",
         "Dilarang membagikan pornografi atau konten NSFW, baik berupa "
         "gambar, video, teks, maupun link."),
        ("4. Tidak membagikan link server lain",
         "Dilarang mengirim invite server Discord lain atau "
         "mempromosikan komunitas lain, termasuk lewat DM ke member."),
        ("5. Saling menghormati",
         "Tidak ada bullying, ujaran kebencian, atau pelecehan. Berbeda "
         "pendapat boleh, menyerang pribadi tidak."),
        ("6. Jaga privasi",
         "Dilarang menyebarkan data pribadi orang lain atau mengancam "
         "member lain."),
        ("7. Voice channel",
         "Jangan berteriak, memutar suara yang mengganggu, atau memakai "
         "soundboard berlebihan. Biarkan orang yang sedang bicara "
         "menyelesaikan kalimatnya."),
        ("8. Gunakan channel sesuai fungsinya",
         f"Obrolan umum di {_m(peta, 'percakapan')}, bot di channel bot. "
         "Ikuti juga Terms of Service dan Community Guidelines Discord."),
    ]
    for judul, isi in aturan:
        e.add_field(name=judul, value=isi, inline=False)
    e.add_field(
        name="Sanksi dan laporan",
        value=(
            "Pelanggaran dapat berujung peringatan, mute, kick, atau ban "
            "sesuai tingkat pelanggarannya. Keputusan Owner dan Admin "
            "bersifat final.\n"
            "Ada pelanggaran atau masalah? Hubungi Owner atau Admin lewat "
            "DM, jangan dibalas dengan memancing keributan."
        ), inline=False)
    e.set_footer(text=f"{NAMA_SERVER} • Peraturan dapat diperbarui sewaktu-waktu")
    return e


def _embed_about(peta):
    e = discord.Embed(
        title=f"Tentang {NAMA_SERVER}",
        description=(
            f"**{NAMA_SERVER}** adalah server komunitas untuk para gamer, "
            "teman, dan siapa saja yang ingin ngobrol dan main bareng dalam "
            "suasana santai."
        ),
        colour=WARNA_NEPTUNE,
    )
    e.add_field(name="Berdiri", value=TANGGAL_BERDIRI, inline=True)
    e.add_field(name="Pendiri", value=PENDIRI, inline=True)
    e.add_field(name="\u200b", value="\u200b", inline=True)
    e.add_field(
        name="Isi server",
        value=(
            f"{_m(peta, 'announcements')}: pengumuman server\n"
            f"{_m(peta, 'nobar')}: jadwal dan info nobar\n"
            f"{_m(peta, 'percakapan')}: ngobrol santai\n"
            f"{_m(peta, 'kuis')}: kuis bareng ALGI ASISTEN\n"
            "Voice channel: tersedia ruang untuk Mobile Legend, Roblox, "
            "Deep Talk, dan Tournament / Scrim"
        ), inline=False)
    e.add_field(
        name="Bot",
        value=(
            "**ALGI ASISTEN** (AI), **Jockie Music**, dan **Ciel**. "
            f"Cara pakainya ada di {_m(peta, 'info')}."
        ), inline=False)
    e.add_field(
        name="Butuh bantuan?",
        value=(
            "Hubungi Owner atau Admin. Peraturan lengkap ada di "
            f"{_m(peta, 'rules')}."
        ), inline=False)
    e.set_footer(text=f"{NAMA_SERVER} • Sejak 2021")
    return e


# ==========================================
# EMBED: INFO-BOT
# ==========================================

def _embed_info_algi(peta):
    e = discord.Embed(
        title="🤖 ALGI ASISTEN",
        description=(
            "Asisten pribadi berbasis AI: tanya jawab, bantu belajar, "
            "dan fitur server."
        ),
        colour=WARNA_NEPTUNE,
    )
    e.add_field(
        name="🔐 Cara mulai",
        value=(
            "1. Kirim **DM** ke ALGI ASISTEN berisi password akses "
            "(tanya Owner/Admin).\n"
            f"2. Setelah terverifikasi, ketik `#` + pertanyaan di "
            f"{_m(peta, 'botchat')}.\n"
            "Contoh: `# jelaskan apa itu API`\n"
            f"User dibatasi **{DAILY_LIMIT_USER} chat/hari** (reset tiap hari)."
        ), inline=False)
    e.add_field(
        name="💬 Chat AI",
        value=(
            "`# pertanyaan` : dijawab AI. Bisa juga membaca link/berita "
            "yang di-forward ke bot."
        ), inline=False)
    e.add_field(
        name="📝 Kuis",
        value=(
            "`/kuis` : kuis pilihan ganda tentang materi pilihanmu\n"
            "`/kuislogika` : kuis soal cerita untuk melatih logika"
        ), inline=False)
    e.add_field(
        name="🎙️ Voice",
        value=(
            "`/voice_start` : panggil Algi ke voice-mu (kamu harus sedang "
            "di voice dan sudah terverifikasi)\n"
            "`/voice_stop` : hentikan sesi voice"
        ), inline=False)
    e.add_field(
        name="👤 Cek member",
        value="`#member @user` atau `#cek @user` : lihat profil member.",
        inline=False)
    e.add_field(
        name="👑 Khusus Bos Algi",
        value="`#jadwalkan`, `#jadwal list`, `#tag`, `#kick`, `#status`",
        inline=False)
    e.set_footer(text=f"{NAMA_SERVER} • Panduan bot")
    return e


def _embed_info_ciel(peta):
    e = discord.Embed(
        title="✨ Ciel",
        description="Bot serbaguna dengan slash command.",
        colour=discord.Colour.from_rgb(86, 156, 255),
    )
    e.add_field(
        name="Cara pakai",
        value=(
            "Ketik `/` lalu pilih command Ciel, atau ketik `/help` untuk "
            "melihat semua command yang tersedia."
        ), inline=False)
    e.set_footer(text=f"{NAMA_SERVER} • Panduan bot")
    return e


def _embed_info_jockie(peta):
    e = discord.Embed(
        title="🎵 Jockie Music",
        description="Bot pemutar musik untuk voice channel.",
        colour=discord.Colour.from_rgb(237, 66, 69),
    )
    e.add_field(
        name="Cara pakai",
        value=(
            f"Masuk ke voice channel, lalu ketik command di "
            f"{_m(peta, 'botlagu')}:\n"
            "`m!p judul lagu / link` : putar lagu\n"
            "`m!queue` : lihat antrian\n"
            "`m!skip` : lewati lagu\n"
            "`m!stop` : berhenti\n"
            "Daftar lengkap: `m!help`"
        ), inline=False)
    e.set_footer(text=f"{NAMA_SERVER} • Panduan bot")
    return e


# ==========================================
# LANGKAH: CATEGORY LOBBY
# ==========================================

async def _langkah_lobby(guild, laporan):
    urutan = []

    for nama_kat, keys_kat, daftar in GRUP_ATAS:
        cat = _cari_kategori(guild, keys_kat)

        if cat is None:
            cat = await guild.create_category(
                nama_kat, reason="ALGI ASISTEN: setup Neptune Server")
            laporan.append(f"＋ Category **{nama_kat}** dibuat")
        else:
            laporan.append(f"✔ Category **{cat.name}** sudah ada, dipakai lagi")
        urutan.append(cat)

        dipindah, hilang = [], []
        for keys in daftar:
            ch = _cari_teks(guild, keys)
            if ch is None:
                hilang.append(keys[0])
                continue
            if ch.category_id != cat.id:
                dipindah.append(ch.name)
            await ch.move(end=True, category=cat, sync_permissions=False,
                          reason="ALGI ASISTEN: rapikan category atas")

        if dipindah:
            laporan.append(
                f"↪ Ke {cat.name} (nama channel tidak diubah): "
                + ", ".join(f"**{n}**" for n in dipindah)
            )
        if hilang:
            laporan.append(
                "⚠️ Channel tidak ditemukan, dilewati: " + ", ".join(hilang)
            )

    # Tiga category ini di paling atas sesuai urutan; yang lain
    # tetap pada urutan relatifnya.
    for i, cat in enumerate(urutan):
        await cat.edit(position=i, reason="ALGI ASISTEN: urutkan category atas")

    laporan.append(
        "✔ Urutan atas: " + " → ".join(f"**{c.name}**" for c in urutan)
    )


# ==========================================
# LANGKAH: CATEGORY BOT AREA
# ==========================================

async def _langkah_bot_area(guild, laporan):
    cat = _cari_kategori(guild, KEY_KATEGORI_BOT)

    if cat is None:
        cat = await guild.create_category(
            NAMA_KATEGORI_BOT, reason="ALGI ASISTEN: setup Neptune Server")
        laporan.append(f"＋ Category **{NAMA_KATEGORI_BOT}** dibuat")
    else:
        laporan.append(f"✔ Category **{cat.name}** sudah ada, dipakai lagi")

    dipakai, dibuat, dipindah = set(), [], []

    for kunci, nama, keys, topik, readonly in BOT_CHANNELS:
        ch = _cari_teks(guild, keys, dipakai)

        if ch is None:
            kw = dict(category=cat, topic=topik,
                      reason="ALGI ASISTEN: setup Neptune Server")
            if readonly:
                kw["overwrites"] = _overwrites_info(guild)
            ch = await guild.create_text_channel(nama, **kw)
            dibuat.append(nama)
        else:
            if ch.category_id != cat.id:
                dipindah.append(ch.name)
            if topik and not ch.topic:
                await ch.edit(topic=topik, reason="ALGI ASISTEN: isi topik")

        dipakai.add(ch.id)
        # sync_permissions=False: izin khusus channel (mis. bot-private)
        # tidak ditimpa. move(end=True) berurutan = urutan sesuai daftar.
        await ch.move(end=True, category=cat, sync_permissions=False,
                      reason="ALGI ASISTEN: rapikan BOT AREA")

    if dibuat:
        laporan.append("＋ Channel dibuat: " + ", ".join(f"**{n}**" for n in dibuat))
    if dipindah:
        laporan.append(
            "↪ Dipindah ke BOT AREA (nama tidak diubah): "
            + ", ".join(f"**{n}**" for n in dipindah)
        )
    laporan.append("✔ Urutan BOT AREA: info-bot paling atas, lalu channel bot")


# ==========================================
# LANGKAH: KIRIM TEKS
# ==========================================

async def _kirim_teks(guild, laporan):
    peta = _peta(guild)
    senyap = discord.AllowedMentions.none()

    async def jalankan(ch, nama_tampil, fungsi):
        if ch is None:
            laporan.append(f"⚠️ Channel untuk {nama_tampil} tidak ditemukan, dilewati")
            return
        try:
            await _pastikan_bisa_kirim(guild, ch, laporan)
            await _hapus_pesan_bot(ch)
            await fungsi(ch)
            laporan.append(f"✅ {nama_tampil} dikirim ke {ch.mention}")
        except discord.Forbidden:
            laporan.append(
                f"❌ {nama_tampil}: bot tidak punya izin mengirim di {ch.mention}. "
                "Beri role bot izin View Channel, Send Messages, Embed Links, "
                "Attach Files di channel itu, lalu `#setupneptune teks`."
            )
        except discord.HTTPException as error:
            laporan.append(f"❌ {nama_tampil} di {ch.mention}: {error}")

    # --- WELCOME: embed + GIF dalam satu pesan ---
    async def kirim_welcome(ch):
        embed = _embed_welcome(peta)
        kw = {}
        banner = _cari_banner_neptune()
        if banner:
            nama_file = "neptune_welcome" + os.path.splitext(banner)[1].lower()
            kw["file"] = discord.File(banner, filename=nama_file)
            embed.set_image(url=f"attachment://{nama_file}")
        else:
            laporan.append(
                "⚠️ GIF/banner tidak ditemukan, embed dikirim tanpa gambar. "
                "Taruh neptune_banner.gif di folder project atau assets/."
            )
        view = _view_link(guild, [
            ("Rules", None, peta.get("rules")),
            ("About", None, peta.get("about")),
            ("Percakapan", None, peta.get("percakapan")),
            ("Info Bot", None, peta.get("info")),
        ])
        if view is not None:
            kw["view"] = view
        await ch.send(embed=embed, allowed_mentions=senyap, **kw)

    await jalankan(peta.get("welcome"), "Sambutan + GIF", kirim_welcome)

    # --- RULES ---
    async def kirim_rules(ch):
        await ch.send(embed=_embed_rules(peta), allowed_mentions=senyap)

    await jalankan(peta.get("rules"), "Peraturan", kirim_rules)

    # --- ABOUT SERVER ---
    async def kirim_about(ch):
        await ch.send(embed=_embed_about(peta), allowed_mentions=senyap,
                      view=_view_link(guild, [
                          ("Rules", None, peta.get("rules")),
                          ("Info Bot", None, peta.get("info")),
                      ]))

    await jalankan(peta.get("about"), "Tentang server", kirim_about)

    # --- INFO-BOT: ALGI ASISTEN, Ciel, Jockie ---
    async def kirim_info(ch):
        await ch.send(embed=_embed_info_algi(peta), allowed_mentions=senyap)
        await ch.send(embed=_embed_info_ciel(peta), allowed_mentions=senyap)
        await ch.send(embed=_embed_info_jockie(peta), allowed_mentions=senyap)

    await jalankan(peta.get("info"), "Panduan bot (ALGI, Ciel, Jockie)", kirim_info)

    return {c.id for c in (peta.get("welcome"), peta.get("rules"),
                           peta.get("about"), peta.get("info")) if c}


# ==========================================
# PREVIEW
# ==========================================

def _teks_preview(guild):
    peta = _peta(guild)
    baris = ["**🔍 PREVIEW SETUP NEPTUNE SERVER** (belum ada yang diubah)\n"]

    kurang = _izin_kurang(guild)
    if kurang:
        baris.append("❌ Bot belum punya izin: " + ", ".join(f"`{i}`" for i in kurang) + "\n")
    else:
        baris.append("✅ Izin bot cukup.\n")

    baris.append("**Teks yang akan dikirim**")
    for kunci, label in (("welcome", "embed sambutan + GIF"),
                         ("rules", "peraturan"),
                         ("about", "tentang server"),
                         ("info", "panduan ALGI ASISTEN, Ciel, Jockie")):
        ch = peta.get(kunci)
        baris.append(f"• {ch.mention if ch else '(channel ' + kunci + ' tidak ditemukan)'}: {label}")
    banner = _cari_banner_neptune()
    baris.append(
        "• GIF/banner: " + (f"`{os.path.basename(banner)}`" if banner
                            else "TIDAK ditemukan (embed tanpa gambar)")
    )

    if ATUR_STRUKTUR:
        baris.append("\n**Category atas (berurutan dari paling atas)**")
        for nama_kat, keys_kat, daftar in GRUP_ATAS:
            c = _cari_kategori(guild, keys_kat)
            baris.append(f"__{c.name if c else nama_kat}__ "
                         + ("(sudah ada)" if c else "(akan dibuat)"))
            for keys in daftar:
                ch = _cari_teks(guild, keys)
                baris.append(f"• {ch.mention} (dipindah, nama tidak diubah)" if ch
                             else f"• (tidak ditemukan) {keys[0]}")

        cat = _cari_kategori(guild, KEY_KATEGORI_BOT)
        baris.append(f"\n**Category {NAMA_KATEGORI_BOT}** "
                     + ("(sudah ada)" if cat else "(akan dibuat)"))
        dipakai = set()
        for kunci, nama, keys, topik, ro in BOT_CHANNELS:
            ch = _cari_teks(guild, keys, dipakai)
            if ch:
                dipakai.add(ch.id)
                baris.append(f"• {ch.mention} (dipakai, nama tidak diubah)")
            else:
                baris.append(f"• ＋ baru: **{nama}**" + (" (read-only)" if ro else ""))

    baris.append("\nYang dihapus hanya pesan lama milik BOT di welcome, rules, about-server, info-bot.")
    baris.append("Tidak ada channel atau category yang dihapus.")
    if not ATUR_STRUKTUR:
        baris.append("Susunan category/channel TIDAK diubah (hanya teks).")
    baris.append("\nLanjut? Ketik `#setupneptune teks`")
    return "\n".join(baris)


# ==========================================
# PINTU UTAMA
# ==========================================

_POLA = re.compile(r"^#\s*(?:tolong\s+)?setup\s*neptune\b(.*)$",
                   re.IGNORECASE | re.DOTALL)


async def proses_perintah(bot, message, is_bos):
    """Return True kalau pesan ini perintah setupneptune (sudah ditangani)."""
    cocok = _POLA.match((message.content or "").strip())
    if not cocok:
        return False

    args = cocok.group(1).lower().split()

    if args and args[0] not in ("jalankan", "teks"):
        return False

    if not message.guild:
        await message.channel.send("❌ Perintah ini hanya bisa dipakai di server.")
        return True

    if not is_bos:
        await message.channel.send("❌ Maaf, cuma Bos Algi yang bisa setup server.")
        return True

    guild = message.guild

    if not args:
        for bagian in _pecah(_teks_preview(guild)):
            await message.channel.send(bagian)
        return True

    if guild.id in _SEDANG_SETUP:
        await message.channel.send("⏳ Setup masih berjalan, tunggu sampai selesai.")
        return True

    kurang = _izin_kurang(guild)
    if kurang and args[0] == "jalankan":
        await message.channel.send(
            "❌ Bot belum punya izin: " + ", ".join(f"`{i}`" for i in kurang)
            + "\nBeri izin itu ke role bot dulu. Tidak ada yang diubah."
        )
        return True

    _SEDANG_SETUP.add(guild.id)
    laporan, ids = [], set()
    status = await message.channel.send("⏳ Setup Neptune Server dimulai ...")

    try:
        if args[0] == "jalankan" and ATUR_STRUKTUR:
            try:
                await _edit_aman(status, "⏳ Merapikan category atas ...")
                await _langkah_lobby(guild, laporan)
            except discord.Forbidden as error:
                laporan.append(f"❌ Category atas: Discord menolak ({error.text or 'izin kurang'})")
            except discord.HTTPException as error:
                laporan.append(f"❌ Category atas: {error.text or error}")

            try:
                await _edit_aman(status, "⏳ Merapikan category BOT AREA ...")
                await _langkah_bot_area(guild, laporan)
            except discord.Forbidden as error:
                laporan.append(f"❌ BOT AREA: Discord menolak ({error.text or 'izin kurang'})")
            except discord.HTTPException as error:
                laporan.append(f"❌ BOT AREA: {error.text or error}")

        await _edit_aman(status, "⏳ Mengirim embed ...")
        ids = await _kirim_teks(guild, laporan)
    except Exception as error:
        print(f"[NEPTUNE SETUP] Error: {error!r}")
        laporan.append(f"❌ Error tak terduga: {error!r}")
    finally:
        _SEDANG_SETUP.discard(guild.id)

    await _edit_aman(status, "✅ Selesai, laporan di bawah.")
    await _kirim_laporan(
        message, _pecah("**✅ Setup Neptune Server**\n\n" + "\n".join(laporan)), ids
    )
    return True