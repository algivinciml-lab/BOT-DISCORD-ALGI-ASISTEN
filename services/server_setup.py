"""
services/server_setup.py

Setup server Gen Z Server oleh ALGI ASISTEN (khusus Bos Algi):

  - role Gen Z (hijau), Mobile Legends (ungu), Growtopia (pink),
    Akademi (oranye), dan Roblox (biru)
  - category + channel yang rapi (gaya "📜｜rules")
  - permission category (Gen Z, Mobile Legends, Staff, Get Started)
  - rapikan permission role owner / admin / bot
  - pesan sambutan START HERE + tombol pilih role (persisten, tetap
    jalan walaupun bot restart), rules, dan about-server

Perintah (semua khusus Bos Algi):
  #setupserver            -> PREVIEW saja (tidak mengubah apa pun)
  #setupserver jalankan   -> jalankan semuanya
  #setupserver jalankan tanpa-member
                          -> sama, tapi member lama TIDAK otomatis
                             diberi role Gen Z
  #setupserver teks       -> kirim ulang teks welcome/rules/about saja

Aman dijalankan berulang: yang sudah ada dipakai lagi (dicocokkan
lewat nama, emoji dan tanda pemisah diabaikan), tidak membuat
duplikat, dan tidak ada channel/category/role yang dihapus.
"""

import asyncio
import json
import os
import re

import discord

try:
    from services.identity import DAILY_LIMIT_USER
except Exception:
    DAILY_LIMIT_USER = 10


# ==========================================
# KONFIGURASI (aman diedit)
# ==========================================

NAMA_SERVER = "Gen Z Server"

ROLE_GENZ = "Gen Z"
ROLE_ML = "Mobile Legends"

WARNA_GENZ = discord.Colour.from_rgb(46, 204, 113)    # hijau
WARNA_ML = discord.Colour.from_rgb(155, 89, 182)      # ungu

ROLE_GT = "Growtopia"
ROLE_AKADEMI = "Akademi"
WARNA_GT = discord.Colour.from_rgb(255, 105, 180)     # pink
WARNA_AKADEMI = discord.Colour.from_rgb(243, 156, 18)  # oranye

ROLE_ROBLOX = "Roblox"
WARNA_ROBLOX = discord.Colour.from_rgb(0, 162, 255)   # biru

# Role member beserta warnanya.
DAFTAR_ROLE = (
    (ROLE_GENZ, WARNA_GENZ),
    (ROLE_ML, WARNA_ML),
    (ROLE_GT, WARNA_GT),
    (ROLE_AKADEMI, WARNA_AKADEMI),
    (ROLE_ROBLOX, WARNA_ROBLOX),
)

# Urutan dari BAWAH ke ATAS. Warna nama member = warna role TERTINGGI
# miliknya, jadi Gen Z sengaja paling bawah (bukan warna prioritas).
URUTAN_ROLE_BAWAH_KE_ATAS = (
    ROLE_GENZ, ROLE_AKADEMI, ROLE_GT, ROLE_ROBLOX, ROLE_ML,
)

# kunci internal -> nama role
NAMA_ROLE_KUNCI = {
    "genz": ROLE_GENZ, "ml": ROLE_ML, "gt": ROLE_GT, "akademi": ROLE_AKADEMI,
    "rb": ROLE_ROBLOX,
}
_KUNCI_ROLE_MEMBER = ("genz", "ml", "gt", "akademi", "rb")
WARNA_EMBED = discord.Colour.from_rgb(124, 92, 255)

# Nama role yang SUDAH ada di server
NAMA_ROLE_OWNER = "owner"
NAMA_ROLE_ADMIN = "admin"
NAMA_ROLE_BOT = "bot"

_FOLDER_PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Banner dicari berurutan (GIF animasi lebih dulu). Idealnya di folder
# assets/, tapi file di folder project (sejajar main.py) juga ditemukan.
KANDIDAT_BANNER = [
    os.path.join(_FOLDER_PROJECT, "assets", "start_here.gif"),
    os.path.join(_FOLDER_PROJECT, "start_here.gif"),
    os.path.join(_FOLDER_PROJECT, "assets", "start_here.png"),
    os.path.join(_FOLDER_PROJECT, "start_here.png"),
]


def _cari_banner():
    for path in KANDIDAT_BANNER:
        if os.path.exists(path):
            return path
    return None


FILE_STATE = os.path.join(_FOLDER_PROJECT, "server_setup_state.json")

# Daftar aturan. Edit sesuka hati, lalu jalankan "#setupserver teks".
ATURAN_SERVER = [
    ("🔞 1. Konten Dewasa (NSFW)", [
        "Dilarang keras mengirim, membagikan, atau membahas konten "
        "pornografi dan konten dewasa lainnya dalam bentuk apa pun.",
    ]),
    ("🚫 2. Spam & Flood", [
        "Mengirim chat berulang-ulang (spam)",
        "Mengirim link tidak jelas",
        "Mention berlebihan tanpa alasan",
        "Menggunakan bot/spam text",
    ]),
    ("⚠️ 3. Ancaman & Teror", [
        "Ancaman kekerasan",
        "Intimidasi",
        "Ujaran yang mengarah pada tindakan kriminal atau teror",
    ]),
    ("🤝 4. Saling Menghormati", [
        "Hormati sesama member, tidak ada bullying atau ujaran kebencian.",
        "Gunakan channel sesuai fungsinya.",
    ]),
    ("📢 5. Promosi", [
        "Promosi atau jualan hanya dengan izin Owner/Admin.",
    ]),
    ("🛡️ 6. Ketentuan Discord", [
        "Ikuti Discord Terms of Service dan Community Guidelines.",
    ]),
]


# ==========================================
# STRUKTUR CATEGORY & CHANNEL
# ==========================================
#
# Setiap channel: (jenis, nama tampilan, [kunci pencocok], topik)
# Kunci pencocok = nama lama yang dibersihkan (huruf/angka kecil saja),
# supaya channel yang SUDAH ada dipindah + diganti nama, bukan dibuat
# ulang. Kunci pertama dipakai sebagai id internal channel.
#
# akses: lobby = semua orang bisa lihat tapi hanya staff yang boleh kirim;
#        genz = semua role member; gated = category berkunci: SEMUA role
#        member bisa MELIHAT, tapi hanya role pemiliknya (kunci "role")
#        yang bisa membuka isinya; staff = owner/admin/bot.
#
# jenis: text / voice dibuat kalau belum ada. news (pengumuman), forum,
#        stage hanya dicocokkan dengan yang sudah ada (tidak dibuat).
#
# Nama/emoji channel yang sudah kamu ganti sendiri (mengandung "｜")
# TIDAK diubah; yang dirapikan hanya urutan dan izinnya.

STRUKTUR = [
    {
        "nama": "────── Get Started ──────",
        "keys": ["getstarted"],
        "akses": "lobby",
        "isi": [
            ("text", "👋｜welcome", ["welcome"],
             "Mulai di sini: pilih jalurmu."),
            ("text", "📜｜rules", ["rules"],
             "Aturan server. Baca dulu sebelum ngobrol."),
            ("text", "💡｜about-server", ["aboutserver"],
             "Tentang server dan cara memakai bot."),
        ],
    },
    {
        "nama": "────── Official Server's ──────",
        "keys": ["officialservers"],
        "akses": "lobby",
        "isi": [
            ("news", "📢｜community-update", ["communityupdate"], None),
            ("news", "🔊｜nobar-announcement", ["nobarannouncement"], None),
        ],
    },
    {
        "nama": "────── Gen Z ──────",
        "keys": ["genz"],
        "akses": "genz",
        "isi": [
            ("forum", "🧠｜diskusi-all-topik", ["diskusialltopik"], None),
            ("text", "💬｜chat-public", ["chatpublic"],
             "Tempat nongkrong dan ngobrol santai sesama member."),
            ("text", "🟢｜genz-lounge", ["genzlounge"],
             "Ruang santai khusus komunitas Gen Z."),
            ("text", "🤖｜chat-bot-ai", ["chatbotai"],
             "Ngobrol dengan ALGI ASISTEN. Ketik # diikuti pertanyaanmu."),
            ("text", "📝｜kuis-bot", ["kuisbot", "kuis"],
             "Kuis seru bareng ALGI ASISTEN."),
            ("text", "🎵｜bot-music", ["botmusic"],
             "Request dan putar musik lewat Jockie Music."),
            ("voice", "🎮｜Gaming Room", ["gamingroom"], None),
            ("stage", "▶️｜Game", ["game"], None),
            ("voice", "☕｜Chill & Coffee", ["chillcoffee", "chillcoffe"], None),
            ("voice", "💭｜Diskusi", ["diskusi"], None),
        ],
    },
    {
        "nama": "────── Mobile Legends ──────",
        "keys": ["mobilelegends"],
        "akses": "gated",
        "role": "ml",
        "isi": [
            ("text", "🎯｜ml-cari-party", ["mlcariparty", "mlmabar"],
             "Cari teman mabar, atur jadwal, dan tukar strategi."),
            ("text", "🔥｜ml-chat", ["mlchat"],
             "Ngobrol santai sesama pemain Mobile Legends."),
            ("text", "🎶｜bot-music", ["mlbotmusic", "botmusic"],
             "Musik untuk teman-teman Mobile Legends."),
            ("voice", "🖥️｜Nobar MPL", ["nobarmpl"], None),
            ("voice", "🎮｜ML Squad 1", ["mlsquad1"], None),
            ("voice", "🎮｜ML Squad 2", ["mlsquad2"], None),
        ],
    },
    {
        "nama": "────── Growtopia ──────",
        "keys": ["growtopia"],
        "akses": "gated",
        "role": "gt",
        "isi": [
            ("text", "🌱｜gt-chat", ["gtchat"],
             "Ngobrol santai sesama pemain Growtopia."),
            ("text", "💎｜gt-trade", ["gttrade"],
             "Jual beli dan tukar item Growtopia. Waspada penipuan."),
            ("text", "🔎｜gt-cari-teman", ["gtcariteman"],
             "Cari teman main, world, dan event Growtopia."),
            ("voice", "🎧｜GT Voice 1", ["gtvoice1"], None),
            ("voice", "🎧｜GT Voice 2", ["gtvoice2"], None),
        ],
    },
    {
        "nama": "────── Akademi ──────",
        "keys": ["akademi"],
        "akses": "gated",
        "role": "akademi",
        "isi": [
            ("text", "📣｜akademi-info", ["akademiinfo"],
             "Info kelas, jadwal, dan pengumuman Akademi."),
            ("text", "📚｜materi", ["materi"],
             "Bagikan dan cari materi belajar dari semua bidang."),
            ("text", "💬｜diskusi-belajar", ["diskusibelajar"],
             "Diskusi materi bareng-bareng."),
            ("text", "❓｜tanya-jawab", ["tanyajawab"],
             "Tanya apa saja soal materi, dibantu bareng-bareng."),
            ("text", "📝｜latihan-soal", ["latihansoal"],
             "Latihan soal dan tantangan belajar."),
            ("voice", "🎓｜Kelas Belajar", ["kelasbelajar"], None),
            ("voice", "🎓｜Belajar Bareng", ["belajarbareng"], None),
        ],
    },
    {
        "nama": "────── Roblox Area ──────",
        "keys": ["robloxarea"],
        "akses": "gated",
        "role": "rb",
        "isi": [
            ("text", "🧱｜rb-chat", ["rbchat"],
             "Ngobrol santai sesama pemain Roblox."),
            ("text", "🛒｜rb-trade", ["rbtrade"],
             "Jual beli dan tukar item Roblox. Waspada penipuan."),
            ("text", "🔎｜rb-cari-teman", ["rbcariteman"],
             "Cari teman main, game, dan event Roblox."),
            ("text", "🎶｜rb-music-bot", ["rbmusicbot"],
             "Musik untuk teman-teman Roblox."),
            ("voice", "🎧｜RB Voice 1", ["rbvoice1"], None),
            ("voice", "🎧｜RB Voice 2", ["rbvoice2"], None),
        ],
    },
    {
        "nama": "────── Staff ──────",
        "keys": ["staff"],
        "akses": "staff",
        "isi": [
            ("text", "🛠｜moderator-only", ["moderatoronly"],
             "Khusus moderator."),
            ("text", "🔒｜owner-chat", ["ownerchat"],
             "Khusus Owner dan Admin."),
            ("text", "🧪｜testing-engine-ai", ["testingengineai", "testing"],
             "Uji coba ALGI ASISTEN."),
            ("voice", "👑｜Moderator Room", ["moderatorroom"], None),
        ],
    },
]


# ==========================================
# PERMISSION ROLE
# ==========================================

# Izin dasar anggota biasa (dipakai role Gen Z dan Mobile Legends)
_IZIN_UMUM = dict(
    view_channel=True, send_messages=True, send_messages_in_threads=True,
    create_public_threads=True, embed_links=True, attach_files=True,
    add_reactions=True, external_emojis=True, external_stickers=True,
    read_message_history=True, connect=True, speak=True,
    use_voice_activation=True, stream=True, use_application_commands=True,
    change_nickname=True,
)

# Izin moderasi
_IZIN_MODERASI = dict(
    manage_messages=True, manage_nicknames=True, manage_threads=True,
    kick_members=True, ban_members=True, moderate_members=True,
    view_audit_log=True,
)

# Owner: kelola server penuh, TAPI bukan Administrator.
IZIN_OWNER = dict(
    _IZIN_UMUM, **_IZIN_MODERASI,
    manage_channels=True, manage_roles=True, manage_guild=True,
    mention_everyone=True,
    create_instant_invite=True, move_members=True, mute_members=True,
    deafen_members=True, priority_speaker=True,
)

# Admin: izin di atas hanya DITAMBAH kalau kurang (tidak pernah dikurangi).
IZIN_ADMIN_MINIMAL = dict(
    _IZIN_UMUM, **_IZIN_MODERASI,
    move_members=True, mute_members=True, mention_everyone=True,
)

# Bot: secukupnya untuk fitur ALGI ASISTEN (chat, kick, hapus chat,
# beri role lewat tombol, setup server) dan bot musik.
IZIN_BOT = dict(
    view_channel=True, send_messages=True, send_messages_in_threads=True,
    embed_links=True, attach_files=True, add_reactions=True,
    external_emojis=True, external_stickers=True, read_message_history=True,
    connect=True, speak=True, use_voice_activation=True,
    use_application_commands=True, change_nickname=True,
    manage_messages=True, manage_roles=True, manage_channels=True,
    kick_members=True,
)

# Izin yang wajib dimiliki bot supaya setup bisa jalan
IZIN_WAJIB_SETUP = (
    "view_channel", "send_messages", "embed_links", "attach_files",
    "read_message_history", "manage_roles", "manage_channels",
)

# Pemilik akses (dan staff) di category berkunci.
IZIN_AKSES_PENUH = dict(
    view_channel=True, read_message_history=True, send_messages=True,
    send_messages_in_threads=True, add_reactions=True, attach_files=True,
    embed_links=True, use_application_commands=True, connect=True,
    speak=True, use_voice_activation=True,
)

# Role lain di category berkunci: nama category dan channel TERLIHAT
# (view_channel), tapi tidak bisa membuka isi, mengetik, atau masuk voice.
IZIN_HANYA_INTIP = dict(
    view_channel=True, read_message_history=False, send_messages=False,
    send_messages_in_threads=False, add_reactions=False, attach_files=False,
    embed_links=False, use_application_commands=False, connect=False,
    speak=False, use_voice_activation=False,
)

_SEDANG_SETUP = set()


# ==========================================
# HELPER
# ==========================================

def _normal(teks):
    # Huruf kecil, hanya huruf/angka: emoji, spasi, "｜" dan "-" hilang.
    return re.sub(r"[^a-z0-9]", "", (teks or "").lower())


def _pecah(teks, batas=1900):
    bagian, sekarang = [], ""
    for baris in teks.split("\n"):
        if len(sekarang) + len(baris) + 1 > batas:
            bagian.append(sekarang)
            sekarang = ""
        sekarang += baris + "\n"
    if sekarang.strip():
        bagian.append(sekarang)
    return bagian


def _cari_role(guild, nama, longgar=False):
    target = _normal(nama)
    for r in guild.roles:
        if r.is_default():
            continue
        if _normal(r.name) == target:
            return r
    if longgar:
        for r in guild.roles:
            if not r.is_default() and not r.managed \
                    and _normal(r.name).startswith(target):
                return r
    return None


def _cari_kategori(guild, keys):
    for c in guild.categories:
        if _normal(c.name) in keys:
            return c
    return None


def _cari_channel(guild, keys, dipakai, cat=None):
    """
    Cari channel (jenis apa pun) lewat nama yang dibersihkan. Kalau ada
    beberapa yang namanya sama (mis. dua "bot-music"), pilih yang sudah
    berada di category `cat`.
    """
    kelas = (discord.TextChannel, discord.VoiceChannel,
             discord.StageChannel, discord.ForumChannel)
    kandidat = [
        c for c in guild.channels
        if isinstance(c, kelas) and c.id not in dipakai
        and _normal(c.name) in keys
    ]
    if cat is not None:
        for c in kandidat:
            if c.category_id == cat.id:
                return c
    return kandidat[0] if kandidat else None


def _boleh(guild, flags):
    """Buang izin yang bot sendiri tidak punya (Discord menolaknya)."""
    p = guild.me.guild_permissions
    if p.administrator:
        return dict(flags)
    return {k: v for k, v in flags.items() if getattr(p, k, False)}


def _izin_kurang(guild):
    p = guild.me.guild_permissions
    if p.administrator:
        return []
    return [i for i in IZIN_WAJIB_SETUP if not getattr(p, i, False)]


def _role_target(guild):
    r = {k: _cari_role(guild, nama) for k, nama in NAMA_ROLE_KUNCI.items()}
    r["owner"] = _cari_role(guild, NAMA_ROLE_OWNER, longgar=True)
    r["admin"] = _cari_role(guild, NAMA_ROLE_ADMIN, longgar=True)
    r["bot"] = _cari_role(guild, NAMA_ROLE_BOT)
    return r


def _bisa_edit(guild, role):
    return role is not None and role < guild.me.top_role


def _overwrites_kategori(guild, akses, r, kunci=None):
    ow = {}

    def pasang(target, **flags):
        f = _boleh(guild, flags)
        if target is not None and f:
            ow[target] = discord.PermissionOverwrite(**f)

    staff = [x for x in (r["owner"], r["admin"], r["bot"]) if x]
    me = guild.me
    role_member = [r[k] for k in _KUNCI_ROLE_MEMBER if r.get(k)]
    izin_bot = dict(
        view_channel=True, send_messages=True, embed_links=True,
        attach_files=True, add_reactions=True, read_message_history=True,
        connect=True, speak=True,
    )

    def bot_lain():
        # Bot lain (Jockie, Zaif, dll) tetap bisa masuk channel musik
        for m in guild.members:
            if m.bot and m.id != me.id:
                pasang(m, **izin_bot)

    if akses == "lobby":
        pasang(guild.default_role, view_channel=True,
               read_message_history=True, send_messages=False,
               add_reactions=False, create_public_threads=False,
               create_private_threads=False, send_messages_in_threads=False)
        for s_ in staff:
            pasang(s_, send_messages=True, embed_links=True,
                   attach_files=True, add_reactions=True)
        pasang(me, **izin_bot)

    elif akses == "genz":
        pasang(guild.default_role, view_channel=False)
        for t in (*role_member, *staff):
            pasang(t, view_channel=True, read_message_history=True)
        pasang(me, **izin_bot)
        bot_lain()

    elif akses == "gated":
        # Orang tanpa role member tidak melihat apa-apa. Role member
        # lain boleh MELIHAT saja. Pemilik role (dan staff) akses penuh.
        # Izin "allow" menang atas "deny" kalau member punya dua role.
        pasang(guild.default_role, view_channel=False)
        for k in _KUNCI_ROLE_MEMBER:
            role = r.get(k)
            if role is not None and k != kunci:
                pasang(role, **IZIN_HANYA_INTIP)
        pasang(r.get(kunci), **IZIN_AKSES_PENUH)
        for s_ in staff:
            pasang(s_, **IZIN_AKSES_PENUH)
        pasang(me, **izin_bot)
        bot_lain()

    else:  # staff
        pasang(guild.default_role, view_channel=False)
        for t in staff:
            pasang(t, view_channel=True, read_message_history=True)
        pasang(me, **izin_bot)

    return ow


def _muat_state():
    try:
        with open(FILE_STATE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _simpan_state(state):
    try:
        with open(FILE_STATE, "w", encoding="utf-8") as f:
            json.dump(state, f)
    except Exception as error:
        print(f"[SETUP] Gagal menyimpan state: {error}")


# ==========================================
# TOMBOL PILIH ROLE (PERSISTEN)
# ==========================================

async def _pilih_role(interaction, nama_role, toggle):
    guild = interaction.guild
    member = interaction.user

    if guild is None or not isinstance(member, discord.Member):
        await interaction.response.send_message(
            "Tombol ini hanya bisa dipakai di server.", ephemeral=True
        )
        return

    role = _cari_role(guild, nama_role)

    if role is None:
        await interaction.response.send_message(
            f"Role **{nama_role}** belum dibuat. Minta Bos Algi "
            "menjalankan `#setupserver jalankan`.", ephemeral=True
        )
        return

    try:
        if role in member.roles:
            if toggle:
                await member.remove_roles(role, reason="Lepas role lewat tombol")
                pesan = f"Role **{role.name}** sudah dilepas."
            else:
                pesan = f"Kamu sudah punya role **{role.name}**. Selamat ngobrol! 🎉"
        else:
            await member.add_roles(role, reason="Pilih role lewat tombol welcome")
            pesan = (
                f"Role **{role.name}** sudah kamu dapat! ✅\n"
                "Channel baru sudah terbuka, silakan jelajahi."
            )
    except discord.Forbidden:
        pesan = (
            "Bot belum punya izin memberi role itu. Kabari Owner/Admin: "
            "role **bot** harus berada di atas role Gen Z dan Mobile Legends."
        )
    except discord.HTTPException:
        pesan = "Gagal mengubah role, coba lagi sebentar lagi."

    await interaction.response.send_message(pesan, ephemeral=True)


class RolePickerView(discord.ui.View):
    """Tombol pilih jalur. timeout=None + custom_id tetap = persisten."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Gen Z", emoji="🟢",
                       style=discord.ButtonStyle.success,
                       custom_id="algi:role:genz", row=0)
    async def tombol_genz(self, interaction, button):
        await _pilih_role(interaction, ROLE_GENZ, toggle=False)

    @discord.ui.button(label="Mobile Legends", emoji="🟣",
                       style=discord.ButtonStyle.primary,
                       custom_id="algi:role:ml", row=0)
    async def tombol_ml(self, interaction, button):
        await _pilih_role(interaction, ROLE_ML, toggle=True)

    @discord.ui.button(label="Growtopia", emoji="🩷",
                       style=discord.ButtonStyle.secondary,
                       custom_id="algi:role:gt", row=0)
    async def tombol_gt(self, interaction, button):
        await _pilih_role(interaction, ROLE_GT, toggle=True)

    @discord.ui.button(label="Akademi", emoji="🟠",
                       style=discord.ButtonStyle.secondary,
                       custom_id="algi:role:akademi", row=0)
    async def tombol_akademi(self, interaction, button):
        await _pilih_role(interaction, ROLE_AKADEMI, toggle=True)

    @discord.ui.button(label="Roblox", emoji="🔵",
                       style=discord.ButtonStyle.secondary,
                       custom_id="algi:role:rb", row=0)
    async def tombol_rb(self, interaction, button):
        await _pilih_role(interaction, ROLE_ROBLOX, toggle=True)

    @discord.ui.button(label="Info Role", emoji="👥",
                       style=discord.ButtonStyle.secondary,
                       custom_id="algi:role:info", row=1)
    async def tombol_info(self, interaction, button):
        embed = discord.Embed(
            title="👥 Info Role", colour=WARNA_EMBED,
            description=(
                "👑 **Owner & Admin**: mengelola server\n"
                "🟢 **Gen Z**: member biasa, akses semua channel komunitas\n"
                "🟣 **Mobile Legends**: akses category Mobile Legends\n"
                "🩷 **Growtopia**: akses category Growtopia\n"
                "🟠 **Akademi**: akses category Akademi (belajar semua materi)\n"
                "🔵 **Roblox**: akses category Roblox Area\n"
                "🤖 **Bot**: bot layanan server\n\n"
                "Kamu boleh memilih lebih dari satu. Tekan tombol role "
                "lagi untuk melepasnya (kecuali Gen Z). Category yang belum "
                "kamu ambil rolenya tetap terlihat, tapi isinya terkunci."
            ),
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @discord.ui.button(label="Keamanan", emoji="🛡️",
                       style=discord.ButtonStyle.danger,
                       custom_id="algi:role:aman", row=1)
    async def tombol_aman(self, interaction, button):
        embed = discord.Embed(
            title="🛡️ Tips Keamanan", colour=discord.Colour.red(),
            description=(
                "• Jangan pernah membagikan password, token, atau kode OTP.\n"
                "• Owner/Admin tidak akan meminta password lewat DM.\n"
                "• Hati-hati link \"Nitro gratis\" atau hadiah dari orang asing.\n"
                "• Transaksi hanya lewat jalur resmi yang diumumkan server.\n"
                "• Curiga sesuatu? Langsung lapor ke Owner atau Admin."
            ),
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)


def _url_channel(guild, channel):
    return f"https://discord.com/channels/{guild.id}/{channel.id}"


def _tambah_link(view, guild, daftar, row=1):
    for label, emoji, channel in daftar:
        if channel is not None:
            view.add_item(discord.ui.Button(
                style=discord.ButtonStyle.link, label=label, emoji=emoji,
                url=_url_channel(guild, channel), row=row,
            ))


# ==========================================
# TEKS WELCOME / RULES / ABOUT
# ==========================================

def _m(peta, kunci):
    ch = peta.get(kunci)
    return ch.mention if ch else f"#{kunci}"


def _embed_welcome(peta):
    teks = (
        f"Selamat datang di **{NAMA_SERVER}**! 🎉\n\n"
        "Channel ini membantu kamu memulai: pilih jalurmu, kenali cara "
        "kerja server, dan tetap aman.\n\n"
        "**Ayo mulai!**\n"
        f"📜 Baca aturan di {_m(peta, 'rules')}\n"
        f"📖 Kenali server di {_m(peta, 'aboutserver')}\n"
        f"🤖 Ngobrol dengan ALGI ASISTEN di {_m(peta, 'chatbotai')}\n"
        f"💬 Kenalan dengan komunitas di {_m(peta, 'chatpublic')}\n\n"
        "**Pilih jalurmu** (boleh lebih dari satu)\n"
        "🟢 **Gen Z**: member biasa, ngobrol bareng komunitas\n"
        "🟣 **Mobile Legends**: mabar dan diskusi Mobile Legends\n"
        "🩷 **Growtopia**: komunitas pemain Growtopia\n"
        "🟠 **Akademi**: belajar bareng, semua materi\n"
        "🔵 **Roblox**: komunitas pemain Roblox\n\n"
        "Semua category tetap terlihat, tapi isinya hanya bisa dibuka oleh "
        "pemilik role yang sesuai.\n\n"
        "Pakai tombol di bawah untuk memilih role atau melihat info."
    )
    e = discord.Embed(title="Get Started!", description=teks,
                      colour=WARNA_EMBED)
    e.set_footer(text=f"{NAMA_SERVER} • ALGI ASISTEN")
    return e


def _embed_rules():
    e = discord.Embed(
        title="📜 Aturan Server",
        description=(
            "Agar tetap nyaman dan aman untuk semua member, harap patuhi "
            "aturan berikut. Pelanggaran bisa berujung peringatan, mute, "
            "kick, atau ban."
        ),
        colour=WARNA_EMBED,
    )
    for judul, poin in ATURAN_SERVER:
        if len(poin) == 1:
            nilai = poin[0]
        else:
            nilai = "\n".join(f"• {p}" for p in poin)
        e.add_field(name=judul, value=nilai, inline=False)
    e.set_footer(text=f"{NAMA_SERVER} • Dengan masuk ke server, kamu setuju "
                      "dengan aturan ini")
    return e


def _embed_about(peta):
    e = discord.Embed(
        title="📖 Tentang " + NAMA_SERVER,
        description=(
            "Tempat santai buat nongkrong, ngobrol, seru-seruan bareng, "
            "belajar, dan menikmati fitur bot keren yang ada di server ini."
        ),
        colour=WARNA_EMBED,
    )
    e.add_field(
        name="🎯 Yang bisa kamu lakukan di sini",
        value=(
            "• Ngobrol santai dan kenalan dengan member lain\n"
            "• Tanya apa saja ke AI ALGI ASISTEN\n"
            "• Putar dan request musik bareng lewat Jockie Music\n"
            "• Main kuis seru\n"
            "• Mabar Mobile Legends, Growtopia, dan Roblox\n"
            "• Belajar bareng semua materi di Akademi"
        ), inline=False)
    e.add_field(
        name="👥 Role",
        value=(
            "👑 **Owner & Admin**: mengelola server\n"
            "🟢 **Gen Z**: member biasa\n"
            "🟣 **Mobile Legends**: akses channel khusus ML\n"
            "🩷 **Growtopia**: akses channel khusus Growtopia\n"
            "🟠 **Akademi**: akses channel belajar\n"
            "🔵 **Roblox**: akses channel khusus Roblox\n"
            "🤖 **Bot**: bot layanan server\n"
            "Pilih role di channel " + _m(peta, "welcome") + ". Boleh lebih "
            "dari satu."
        ), inline=False)
    e.add_field(
        name="🚀 Mulai dari mana",
        value=(
            f"{_m(peta, 'welcome')}: pilih jalurmu\n"
            f"{_m(peta, 'rules')}: baca aturan dulu\n"
            f"{_m(peta, 'chatpublic')}: ngobrol santai\n"
            f"{_m(peta, 'chatbotai')}: ngobrol dengan AI\n"
            f"{_m(peta, 'botmusic')}: musik"
        ), inline=False)
    e.add_field(
        name="🤖 Butuh bantuan AI?",
        value=(
            f"Ketik `#` diikuti pertanyaanmu di {_m(peta, 'chatbotai')}. "
            "Verifikasi identitas lewat DM bot dulu. "
            f"User dibatasi **{DAILY_LIMIT_USER} chat per hari**."
        ), inline=False)
    e.add_field(
        name="🎵 Musik",
        value=(
            "Masuk ke voice channel, lalu ketik `m!p` diikuti judul lagu "
            f"di {_m(peta, 'botmusic')}."
        ), inline=False)
    e.set_footer(text=f"{NAMA_SERVER} • ALGI ASISTEN")
    return e


# Channel yang diberi teks oleh bot (kunci internal dari STRUKTUR).
# Isi lamanya dihapus semua sebelum teks baru dikirim.
_ID_KANAL_TEKS = ("welcome", "rules", "aboutserver")


async def _pastikan_bisa_kirim(guild, channel, laporan):
    """
    Pastikan BOT bisa melihat dan mengirim pesan di channel ini. Channel
    yang punya izin khusus sendiri kadang menolak bot (mis. @everyone tidak
    boleh kirim dan bot tidak diberi pengecualian). Yang diubah hanya izin
    milik bot sendiri, izin orang lain tidak disentuh.
    """
    perlu = ("view_channel", "send_messages", "embed_links", "attach_files",
             "read_message_history", "add_reactions")
    izin = channel.permissions_for(guild.me)
    kurang = [k for k in perlu if not getattr(izin, k)]

    if not kurang:
        return

    try:
        ow = channel.overwrites_for(guild.me)
        for k in kurang:
            setattr(ow, k, True)
        await channel.set_permissions(
            guild.me, overwrite=ow,
            reason="ALGI ASISTEN: pastikan bot bisa mengirim",
        )
        laporan.append(
            f"🔧 Izin bot di {channel.mention} diperbaiki ({', '.join(kurang)})"
        )
    except (discord.Forbidden, discord.HTTPException):
        laporan.append(
            f"⚠️ Bot kekurangan izin di {channel.mention} "
            f"({', '.join(kurang)}) dan tidak bisa memperbaikinya sendiri. "
            "Edit Channel → Permissions, beri role bot izin itu."
        )


async def _bersihkan_channel(channel, laporan):
    """Hapus SEMUA pesan di channel (termasuk yang di-pin)."""
    izin = channel.permissions_for(channel.guild.me)

    if not (izin.manage_messages and izin.read_message_history):
        laporan.append(
            f"⚠️ Pesan lama di {channel.mention} tidak bisa dihapus: bot "
            "butuh izin **Manage Messages** dan **Read Message History**."
        )
        return

    # Pesan di bawah 14 hari dihapus sekaligus, yang lebih lama dihapus
    # satu per satu oleh discord.py (otomatis, hanya lebih lambat).
    terhapus = await channel.purge(
        limit=None, reason="ALGI ASISTEN: bersihkan sebelum kirim teks"
    )
    laporan.append(f"🧹 {len(terhapus)} pesan lama di {channel.mention} dihapus")


async def _edit_aman(pesan, teks):
    # Pesan status bisa ikut terhapus kalau ada di channel yang dibersihkan.
    try:
        await pesan.edit(content=teks)
    except (discord.NotFound, discord.HTTPException):
        pass


async def _kirim_laporan(message, daftar_bagian, id_kanal_bersih):
    """
    Kirim laporan. Kalau perintah diketik di channel yang baru dibersihkan
    (welcome/rules/about), laporan dikirim lewat DM supaya channel itu
    tetap bersih, dan baru jatuh ke channel kalau DM-nya ditutup.
    """
    if message.channel.id in id_kanal_bersih:
        try:
            for bagian in daftar_bagian:
                await message.author.send(bagian)
            return
        except (discord.Forbidden, discord.HTTPException):
            pass

    for bagian in daftar_bagian:
        await message.channel.send(bagian)


async def _kirim_ulang(channel, state_guild, kunci, **kwargs):
    """Hapus pesan lama bot (kalau ada) lalu kirim yang baru."""
    lama = state_guild.get(kunci)
    if lama:
        try:
            m = await channel.fetch_message(lama)
            await m.delete()
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            pass
    msg = await channel.send(
        allowed_mentions=discord.AllowedMentions.none(), **kwargs
    )
    state_guild[kunci] = msg.id
    return msg


async def kirim_teks_server(guild, peta, laporan):
    state = _muat_state()
    sg = state.setdefault(str(guild.id), {})

    ch_welcome = peta.get("welcome")
    ch_rules = peta.get("rules")
    ch_about = peta.get("aboutserver")

    # Bersihkan dulu semua isi lama di 3 channel ini.
    for ch in (ch_welcome, ch_rules, ch_about):
        if ch:
            await _pastikan_bisa_kirim(guild, ch, laporan)
            try:
                await _bersihkan_channel(ch, laporan)
            except (discord.Forbidden, discord.HTTPException) as error:
                laporan.append(f"⚠️ Gagal membersihkan {ch.mention}: {error}")

    async def kirim(ch, nama_tampil, fungsi):
        # Satu channel gagal tidak boleh menggagalkan channel yang lain.
        try:
            await fungsi()
            laporan.append(f"✅ {nama_tampil} dikirim ke {ch.mention}")
        except discord.Forbidden:
            laporan.append(
                f"❌ {nama_tampil}: bot tidak punya izin mengirim di "
                f"{ch.mention}. Beri role bot izin View Channel, Send Messages, "
                "Embed Links, Attach Files di channel itu, lalu jalankan "
                "`#setupserver teks`."
            )
        except discord.HTTPException as error:
            laporan.append(f"❌ {nama_tampil} di {ch.mention}: {error}")

    if ch_welcome:
        async def kirim_welcome():
            banner = _cari_banner()
            if banner:
                # Banner = pesan sendiri tepat di atas teks sambutan
                # (GIF otomatis bergerak di Discord).
                await _kirim_ulang(
                    ch_welcome, sg, "welcome_banner",
                    file=discord.File(banner, filename=os.path.basename(banner)),
                )
            else:
                laporan.append(
                    "⚠️ Banner tidak ditemukan, dilewati. Taruh start_here.gif "
                    "di folder: " + os.path.join(_FOLDER_PROJECT, "assets")
                )
            view = RolePickerView()
            _tambah_link(view, guild, [
                ("Rules", "📜", ch_rules),
                ("About", "📖", ch_about),
                ("Chat AI", "🤖", peta.get("chatbotai")),
            ])
            await _kirim_ulang(ch_welcome, sg, "welcome",
                               embed=_embed_welcome(peta), view=view)

        await kirim(ch_welcome, "Sambutan + tombol role", kirim_welcome)

    if ch_rules:
        async def kirim_rules():
            await _kirim_ulang(ch_rules, sg, "rules", embed=_embed_rules())

        await kirim(ch_rules, "Rules", kirim_rules)

    if ch_about:
        async def kirim_about():
            view = discord.ui.View(timeout=None)
            _tambah_link(view, guild, [
                ("Rules", "📜", ch_rules),
                ("Chat AI", "🤖", peta.get("chatbotai")),
                ("Musik", "🎵", peta.get("botmusic")),
                ("Ngobrol", "💬", peta.get("chatpublic")),
            ], row=0)
            await _kirim_ulang(ch_about, sg, "about",
                               embed=_embed_about(peta), view=view)

        await kirim(ch_about, "About", kirim_about)

    _simpan_state(state)


def _peta_channel_ada(guild):
    """Peta kunci -> channel untuk struktur yang SUDAH ada (tanpa mengubah)."""
    peta, dipakai = {}, set()
    for kat in STRUKTUR:
        cat = _cari_kategori(guild, kat["keys"])
        for jenis, nama, keys, topik in kat["isi"]:
            ch = _cari_channel(guild, keys, dipakai, cat)
            if ch:
                dipakai.add(ch.id)
                peta[keys[0]] = ch
    return peta


# ==========================================
# LANGKAH-LANGKAH SETUP
# ==========================================

async def _langkah_role(guild, laporan):
    dibuat, ada = [], []
    for nama, warna in DAFTAR_ROLE:
        if _cari_role(guild, nama):
            ada.append(nama)
            continue
        await guild.create_role(
            name=nama, colour=warna,
            permissions=discord.Permissions(**_boleh(guild, _IZIN_UMUM)),
            hoist=False, mentionable=False,
            reason="ALGI ASISTEN: setup server",
        )
        dibuat.append(nama)
    if dibuat:
        laporan.append("＋ Role dibuat: " + ", ".join(f"**{n}**" for n in dibuat))
    if ada:
        laporan.append("✔ Role sudah ada: " + ", ".join(f"**{n}**" for n in ada))


def _urutan_role_benar(guild):
    urut = [_cari_role(guild, n) for n in URUTAN_ROLE_BAWAH_KE_ATAS]
    if any(r is None for r in urut):
        return urut, False
    return urut, all(a.position < b.position for a, b in zip(urut, urut[1:]))


async def _langkah_urutan_role(guild, laporan):
    """
    Warna nama member = warna role tertinggi miliknya. Role baru selalu
    dibuat di paling bawah, sehingga Gen Z (dibuat duluan) berada di atas
    Mobile Legends dan warnanya yang tampil. Di sini Gen Z diturunkan ke
    paling bawah supaya role pilihan lain yang tampil.
    """
    urut, benar = _urutan_role_benar(guild)
    if any(r is None for r in urut):
        return
    if benar:
        laporan.append("✔ Urutan role sudah benar (Gen Z paling bawah)")
        return
    if not all(_bisa_edit(guild, r) for r in urut):
        laporan.append(
            "⚠️ Urutan role tidak bisa diatur bot (role bot harus di atas "
            "Gen Z, Akademi, Growtopia, Mobile Legends). Atur manual: seret "
            "Gen Z ke paling bawah di Server Settings → Roles."
        )
        return
    for posisi, role in enumerate(urut, start=1):
        await role.edit(position=posisi, reason="ALGI ASISTEN: urutan role")
    laporan.append(
        "🔧 Urutan role diperbaiki: Gen Z di paling bawah, jadi warna role "
        "pilihan (Mobile Legends, Growtopia, Akademi) yang tampil"
    )


async def _atur_izin(guild, role, izin, mode, laporan):
    """mode 'set' = ganti persis, 'tambah' = hanya menambah izin yang kurang."""
    if role is None:
        laporan.append("⚠️ Role tidak ditemukan, dilewati")
        return
    if not _bisa_edit(guild, role):
        laporan.append(
            f"⚠️ Role **{role.name}** tidak bisa diubah bot (posisinya di atas/"
            "sejajar role bot). Ubah manual lewat Server Settings → Roles."
        )
        return

    # Discord menolak memberi izin yang bot sendiri tidak punya. Kalau bot
    # bukan Administrator, hanya izin yang dia miliki yang dicoba diberikan,
    # dan role tidak pernah dikurangi (supaya jalan ulang tidak merusak).
    izin = _boleh(guild, izin)
    if not guild.me.guild_permissions.administrator:
        mode = "tambah"

    if mode == "set":
        baru = discord.Permissions(**izin)
    else:
        baru = discord.Permissions(role.permissions.value)
        baru.update(**izin)

    if baru.value == role.permissions.value:
        laporan.append(f"✔ Role **{role.name}** sudah rapi")
        return

    await role.edit(permissions=baru, reason="ALGI ASISTEN: rapikan permission")
    laporan.append(f"🔧 Permission role **{role.name}** dirapikan")


async def _langkah_permission(guild, r, laporan):
    await _atur_izin(guild, r["owner"], IZIN_OWNER, "set", laporan)
    await _atur_izin(guild, r["admin"], IZIN_ADMIN_MINIMAL, "tambah", laporan)

    bot_role = r["bot"]
    if bot_role is not None and bot_role >= guild.me.top_role:
        laporan.append(
            "⚠️ Role **bot** adalah role bot ini sendiri, bot tidak boleh "
            "mengubahnya. Ubah manual (daftar izin di bawah)."
        )
        laporan.append("MANUAL_BOT")
    else:
        await _atur_izin(guild, bot_role, IZIN_BOT, "set", laporan)


async def _langkah_struktur(guild, r, laporan, status=None):
    peta, dipakai, urutan_kat = {}, set(), []
    dibuat, khusus, dilewati = [], [], []
    jumlah_rapi = 0

    for kat in STRUKTUR:
        ow = _overwrites_kategori(guild, kat["akses"], r, kat.get("role"))
        cat = _cari_kategori(guild, kat["keys"])

        if cat is None:
            cat = await guild.create_category(
                kat["nama"], overwrites=ow,
                reason="ALGI ASISTEN: setup server",
            )
            dibuat.append(f"category {kat['nama']}")
        else:
            await cat.edit(name=kat["nama"], overwrites=ow,
                           reason="ALGI ASISTEN: setup server")
        urutan_kat.append(cat)

        if status:
            await status.edit(content=f"⏳ Menyusun channel: {kat['nama']} ...")

        for jenis, nama, keys, topik in kat["isi"]:
            ch = _cari_channel(guild, keys, dipakai, cat)

            if ch is None:
                if jenis not in ("text", "voice"):
                    dilewati.append(nama)
                    continue
                if jenis == "text":
                    ch = await guild.create_text_channel(
                        nama, category=cat, overwrites=ow, topic=topik,
                        reason="ALGI ASISTEN: setup server")
                else:
                    ch = await guild.create_voice_channel(
                        nama, category=cat, overwrites=ow,
                        reason="ALGI ASISTEN: setup server")
                dipakai.add(ch.id)
                dibuat.append(nama)
                await ch.move(end=True, category=cat,
                              reason="ALGI ASISTEN: urutkan")
            else:
                dipakai.add(ch.id)
                # Channel yang punya izin khusus sendiri TIDAK ditimpa,
                # kecuali channel di category "lobby" (Get Started dan
                # Official Server's): izinnya wajib sama dengan category.
                # Dihitung SEBELUM dipindah.
                sinkron = (
                    kat["akses"] == "lobby"
                    or (not ch.overwrites)
                    or ch.permissions_synced
                )
                # Nama/emoji buatanmu (yang sudah pakai "｜") dipertahankan.
                if "｜" not in ch.name and ch.name != nama:
                    await ch.edit(name=nama, reason="ALGI ASISTEN: rapikan nama")
                await ch.move(end=True, category=cat, sync_permissions=sinkron,
                              reason="ALGI ASISTEN: rapikan channel")
                jumlah_rapi += 1
                if not sinkron:
                    khusus.append(ch.name)
                    if isinstance(ch, discord.TextChannel):
                        await _pastikan_bisa_kirim(guild, ch, laporan)
            peta[keys[0]] = ch

    for i, cat in enumerate(urutan_kat):
        await cat.edit(position=i, reason="ALGI ASISTEN: urutkan category")

    laporan.append(
        f"✔ {len(urutan_kat)} category diurutkan dan {jumlah_rapi} channel "
        "yang sudah ada dirapikan (nama dan emoji buatanmu dipertahankan)"
    )
    if dibuat:
        laporan.append("＋ Dibuat: " + ", ".join(f"**{n}**" for n in dibuat))
    if khusus:
        laporan.append(
            "ℹ️ Izin khusus channel dipertahankan (cek manual kalau perlu): "
            + ", ".join(khusus)
        )
    if dilewati:
        laporan.append(
            "ℹ️ Tidak ditemukan, dilewati (jenis ini tidak dibuat bot): "
            + ", ".join(dilewati)
        )

    # Category lama yang kini kosong: hanya dilaporkan, tidak dihapus
    nama_baru = {c.id for c in urutan_kat}
    kosong = [c.name for c in guild.categories
              if c.id not in nama_baru and not c.channels]
    if kosong:
        laporan.append(
            "ℹ️ Category lama kini kosong (boleh kamu hapus manual): "
            + ", ".join(f"**{n}**" for n in kosong)
        )

    return peta


async def _langkah_member(guild, r, laporan, status=None):
    genz = r["genz"]
    if genz is None:
        return
    semua = [r[k] for k in _KUNCI_ROLE_MEMBER if r.get(k)]

    if not guild.chunked:
        await guild.chunk()

    target = [
        m for m in guild.members
        if not m.bot and not any(x in m.roles for x in semua)
    ]
    ok = gagal = 0

    for i, m in enumerate(target, 1):
        try:
            await m.add_roles(genz, reason="ALGI ASISTEN: member lama -> Gen Z")
            ok += 1
        except (discord.Forbidden, discord.HTTPException):
            gagal += 1
        if status and i % 20 == 0:
            await status.edit(
                content=f"⏳ Memberi role Gen Z ke member lama ({i}/{len(target)}) ..."
            )
        await asyncio.sleep(0.3)

    laporan.append(
        f"👥 Member lama diberi role **{ROLE_GENZ}**: {ok} berhasil"
        + (f", {gagal} gagal" if gagal else "")
    )


# ==========================================
# PREVIEW
# ==========================================

def _teks_preview(guild):
    r = _role_target(guild)
    baris = ["**🔍 PREVIEW SETUP SERVER** (belum ada yang diubah)\n"]

    kurang = _izin_kurang(guild)
    if kurang:
        baris.append(
            "❌ Bot belum punya izin: " + ", ".join(f"`{i}`" for i in kurang)
            + "\nBerikan izin itu ke role bot dulu, baru jalankan setup.\n"
        )
    else:
        baris.append("✅ Izin bot cukup untuk menjalankan setup.\n")

    baris.append("**Role**")
    for nama, _warna in DAFTAR_ROLE:
        baris.append(
            f"• {nama}: " + ("sudah ada" if _cari_role(guild, nama) else "akan dibuat")
        )
    _urut, benar = _urutan_role_benar(guild)
    if all(_urut) and not benar:
        baris.append(
            "• Urutan role akan diperbaiki: Gen Z diturunkan ke paling bawah "
            "supaya warna role pilihan yang tampil"
        )

    def diff(role, izin, mode):
        if role is None:
            return "role tidak ditemukan"
        if not _bisa_edit(guild, role):
            return "TIDAK bisa diubah bot (di atas/sejajar role bot) → ubah manual"
        if mode == "set":
            target = discord.Permissions(**izin)
            hilang = [n for n, v in role.permissions if v and not getattr(target, n)]
            return (
                "Administrator dimatikan, " if role.permissions.administrator else ""
            ) + (f"{len(hilang)} izin berlebih dicabut" if hilang else "tidak ada izin berlebih") \
                + ", izin yang kurang ditambah"
        return "izin moderasi dilengkapi kalau kurang, tidak ada yang dicabut"

    baris.append("\n**Permission role**")
    baris.append(f"• owner: {diff(r['owner'], IZIN_OWNER, 'set')} (tanpa Administrator)")
    baris.append(f"• admin: {diff(r['admin'], IZIN_ADMIN_MINIMAL, 'tambah')}")
    if r["bot"] is not None and r["bot"] >= guild.me.top_role:
        baris.append("• bot: role ini milik bot sendiri, ubah manual (daftar izin muncul setelah jalankan)")
    else:
        baris.append(f"• bot: {diff(r['bot'], IZIN_BOT, 'set')}")

    baris.append("\n**Category & channel (urutan dari atas)**")
    dipakai = set()
    for kat in STRUKTUR:
        if kat["akses"] == "gated":
            akses = (f"terlihat semua role member, hanya role "
                     f"{NAMA_ROLE_KUNCI[kat['role']]} yang bisa membuka")
        else:
            akses = {"lobby": "semua bisa lihat, hanya staff yang kirim",
                     "genz": "semua role member",
                     "staff": "owner/admin/bot"}[kat["akses"]]
        cat = _cari_kategori(guild, kat["keys"])
        baris.append(f"\n__{kat['nama']}__ ({akses})")
        for jenis, nama, keys, topik in kat["isi"]:
            ch = _cari_channel(guild, keys, dipakai, cat)
            if ch:
                dipakai.add(ch.id)
                if "｜" in ch.name or ch.name == nama:
                    baris.append(f"• {ch.name}")
                else:
                    baris.append(f"• {ch.name} → **{nama}**")
            elif jenis in ("text", "voice"):
                baris.append(f"• ＋ baru: **{nama}**")
            else:
                baris.append(f"• (tidak ditemukan, dilewati) {nama}")

    baris.append(
        "\n🧹 **SEMUA pesan lama** di channel welcome, rules, dan about-server "
        "akan DIHAPUS lalu diganti teks baru."
    )
    baris.append(
        "\nMember lama otomatis diberi role **Gen Z** supaya tidak "
        "terkunci (tambahkan `tanpa-member` untuk melewati)."
    )
    baris.append("Tidak ada channel, category, atau role yang dihapus.")
    baris.append("\nLanjut? Ketik `#setupserver jalankan`")
    return "\n".join(baris)


# ==========================================
# PINTU UTAMA
# ==========================================

_POLA = re.compile(r"^#\s*(?:tolong\s+)?setup\s*server\b(.*)$", re.IGNORECASE | re.DOTALL)


def _teks_manual_owner():
    izin = ", ".join(sorted(k for k, v in IZIN_OWNER.items() if v))
    return (
        "**Ubah manual role owner** (Server Settings → Roles → owner): matikan "
        "**Administrator**, lalu nyalakan:\n`" + izin + "`\n"
        "Role owner ada di atas role bot, jadi bot tidak boleh mengubahnya. "
        "Role admin dibiarkan seperti sekarang."
    )


def _teks_manual_bot():
    izin = ", ".join(sorted(k for k, v in IZIN_BOT.items() if v))
    return (
        "**Ubah manual role bot** (Server Settings → Roles → bot): matikan "
        "Administrator, lalu cukup nyalakan:\n`" + izin + "`\n"
        "Pastikan role bot berada **di atas** role Gen Z dan Mobile Legends."
    )


async def proses_perintah(bot, message, is_bos):
    """
    Return True kalau pesan ini perintah setupserver (sudah ditangani).
    """
    cocok = _POLA.match((message.content or "").strip())
    if not cocok:
        return False

    args = cocok.group(1).lower().split()

    # Hanya "#setupserver", "... jalankan", "... teks". Selain itu
    # (mis. "# setup server minecraft gimana?") dianggap pertanyaan biasa
    # untuk AI, jadi tidak dicegat di sini.
    if args and args[0] not in ("jalankan", "teks"):
        return False

    if not message.guild:
        await message.channel.send("❌ Perintah ini hanya bisa dipakai di server.")
        return True

    if not is_bos:
        await message.channel.send("❌ Maaf, cuma Bos Algi yang bisa setup server.")
        return True

    guild = message.guild

    # --- PREVIEW ---
    if not args:
        for bagian in _pecah(_teks_preview(guild)):
            await message.channel.send(bagian)
        return True

    # --- TEKS SAJA ---
    if args[0] == "teks":
        laporan = []
        peta_ada = _peta_channel_ada(guild)
        try:
            await kirim_teks_server(guild, peta_ada, laporan)
        except (discord.Forbidden, discord.HTTPException) as error:
            laporan.append(f"❌ Gagal kirim teks: {error}")
        ids = {peta_ada[k].id for k in _ID_KANAL_TEKS if k in peta_ada}
        await _kirim_laporan(
            message,
            _pecah("\n".join(laporan) or "Tidak ada channel yang cocok."),
            ids,
        )
        return True

    # --- JALANKAN ---
    if guild.id in _SEDANG_SETUP:
        await message.channel.send("⏳ Setup server masih berjalan, tunggu sampai selesai.")
        return True

    kurang = _izin_kurang(guild)
    if kurang:
        await message.channel.send(
            "❌ Bot belum punya izin: " + ", ".join(f"`{i}`" for i in kurang)
            + "\nBerikan izin itu ke role bot dulu. Tidak ada yang diubah."
        )
        return True

    tanpa_member = "tanpa-member" in args
    _SEDANG_SETUP.add(guild.id)
    laporan, perlu_manual, peta = [], False, None
    owner_manual = False
    status = await message.channel.send("⏳ Setup server dimulai ...")

    async def langkah(judul, fungsi):
        # Satu langkah gagal tidak menghentikan langkah lain.
        try:
            await _edit_aman(status, f"⏳ {judul} ...")
            return await fungsi()
        except discord.Forbidden as error:
            laporan.append(f"❌ {judul}: Discord menolak ({error.text or 'izin kurang'})")
        except discord.HTTPException as error:
            laporan.append(f"❌ {judul}: {error.text or error}")
        except Exception as error:
            print(f"[SETUP] Error di '{judul}': {error!r}")
            laporan.append(f"❌ {judul}: {error!r}")
        return None

    try:
        await langkah("Membuat role", lambda: _langkah_role(guild, laporan))
        await langkah("Mengurutkan role",
                      lambda: _langkah_urutan_role(guild, laporan))
        r = _role_target(guild)
        owner_manual = (
            r["owner"] is not None and not _bisa_edit(guild, r["owner"])
            and r["owner"].permissions.administrator
        )

        await langkah("Merapikan permission role",
                      lambda: _langkah_permission(guild, r, laporan))
        if "MANUAL_BOT" in laporan:
            laporan.remove("MANUAL_BOT")
            perlu_manual = True

        peta = await langkah("Menyusun category dan channel",
                             lambda: _langkah_struktur(guild, r, laporan, status))

        if tanpa_member:
            laporan.append("ℹ️ Member lama tidak diberi role (tanpa-member)")
        else:
            await langkah("Memberi role Gen Z ke member lama",
                          lambda: _langkah_member(guild, r, laporan, status))

        if peta:
            await langkah("Mengirim teks welcome, rules, about",
                          lambda: kirim_teks_server(guild, peta, laporan))
        else:
            laporan.append("⚠️ Struktur channel gagal, teks tidak dikirim.")
    finally:
        _SEDANG_SETUP.discard(guild.id)

    ringkas = "**✅ Setup server selesai**\n\n" + "\n".join(laporan)
    if perlu_manual:
        ringkas += "\n\n" + _teks_manual_bot()
    if owner_manual:
        ringkas += "\n\n" + _teks_manual_owner()
    await _edit_aman(status, "✅ Selesai, laporan di bawah.")
    ids = {peta[k].id for k in _ID_KANAL_TEKS if peta and k in peta}
    await _kirim_laporan(message, _pecah(ringkas), ids)
    return True