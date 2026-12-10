"""
services/albrt_setup.py

Setup ALBRT's server oleh ALGI ASISTEN (khusus Bos Algi). Cara kerjanya
sama dengan services/server_setup.py (Gen Z Server), dan file ini MEMAKAI
fungsi bantu dari sana, jadi setup Gen Z Server tidak berubah sama sekali.

Isi setup:
  - role Growtopia (pink) dan Mobile Legends (ungu)
  - category Lobby: semua orang bisa lihat, hanya staff yang boleh kirim
  - category Growtopia dan Mobile Legends: hanya pemilik role-nya yang
    bisa melihat dan membuka isinya (plus owner/admin/bot)
  - pesan Start + tombol pilih role (persisten), rules, dan about-server

Perintah (khusus Bos Algi, dan hanya jalan di ALBRT's server):
  #setupalbrt            -> PREVIEW saja (tidak mengubah apa pun)
  #setupalbrt jalankan   -> jalankan semuanya
  #setupalbrt teks       -> kirim ulang teks start/rules/about saja

Aman dijalankan berulang: yang sudah ada dipakai lagi, tidak membuat
duplikat, dan tidak ada channel/category/role yang dihapus.
"""

import os
import re

import discord

from services import server_setup as ss


# ==========================================
# KONFIGURASI (aman diedit)
# ==========================================

ALBRT_GUILD_ID = 1462181193230319669
NAMA_SERVER = "ALBRT's server"

ROLE_GT = "Growtopia"
ROLE_ML = "Mobile Legends"

WARNA_GT = discord.Colour.from_rgb(255, 105, 180)   # pink
WARNA_ML = discord.Colour.from_rgb(155, 89, 182)    # ungu

DAFTAR_ROLE = (
    (ROLE_GT, WARNA_GT),
    (ROLE_ML, WARNA_ML),
)

# kunci internal -> nama role
KUNCI_ROLE = {"gt": ROLE_GT, "ml": ROLE_ML}

WARNA_EMBED = ss.WARNA_EMBED
ALASAN = "ALGI ASISTEN: setup ALBRT's server"

# Link sosial media untuk tombol di channel about-server.
# Format: ("Label", "emoji", "https://link"). Kosong = tombol tidak dibuat.
# Contoh: ("Instagram", "📸", "https://www.instagram.com/akunmu")
LINK_SOSMED = []

# Aturan untuk channel rules.
ATURAN_SERVER = [
    ("🚫", "No scam"),
    ("🤝", "Always buy/sell using a middleman"),
    ("⚠️", "Don't trust anyone"),
    ("🛡️", "Only trust the Owner/Admin of the community"),
]


# ==========================================
# STRUKTUR CATEGORY & CHANNEL
# ==========================================
#
# Setiap channel: (jenis, nama tampilan, [kunci pencocok], topik)
# jenis: text / voice / news (announcement). "news" butuh fitur Community
# di server; kalau belum aktif, dibuat sebagai text biasa.
# Kunci pencocok = nama lama yang dibersihkan (huruf/angka kecil saja),
# supaya channel yang SUDAH ada dipindah + diganti nama, bukan dibuat ulang.
# Kunci pertama dipakai sebagai id internal channel.
#
# akses: lobby = semua bisa lihat, hanya staff yang boleh kirim
#        gated = hanya pemilik role ("role") + staff yang bisa melihat

STRUKTUR = [
    {
        "nama": "────── Lobby ──────",
        "keys": ["lobby"],
        "akses": "lobby",
        "isi": [
            ("text", "👋｜start", ["start"],
             "Mulai di sini: pilih role-mu."),
            ("text", "📜｜rules", ["rules"],
             "Aturan server. Baca dulu sebelum ngobrol."),
            ("text", "💡｜about-server", ["aboutserver"],
             "Tentang server ini."),
            ("news", "📢｜announcement", ["announcement"],
             "Pengumuman resmi dari Owner dan Admin."),
        ],
    },
    {
        "nama": "────── Growtopia ──────",
        "keys": ["growtopia"],
        "akses": "gated",
        "role": "gt",
        "isi": [
            ("voice", "🎲｜Hosting Reme/Leme",
             ["hostingremeleme", "remeleme"], None),
            ("voice", "🃏｜Hosting BJ/CSN", ["hostingbjcsn", "bj"], None),
            ("voice", "🌾｜Hosting Cane", ["hostingcane", "cane"], None),
            ("voice", "🤝｜Meeting", ["meeting"], None),
            ("text", "💬｜public-chat", ["publicchat", "general"],
             "Ngobrol santai sesama pemain Growtopia."),
            ("text", "🤖｜bot-chat", ["botchat", "bot"],
             "Ngobrol dan pakai perintah bot di sini."),
        ],
    },
    {
        "nama": "────── Mobile Legends ──────",
        "keys": ["mobilelegends", "mobilelegend"],
        "akses": "gated",
        "role": "ml",
        "isi": [
            ("voice", "🎯｜Kompe Party", ["kompeparty"], None),
            ("voice", "🎉｜Fun Party", ["funparty"], None),
            ("voice", "⚔️｜Scrim", ["scrim"], None),
            ("voice", "🏆｜Tournament", ["tournament"], None),
            ("text", "🔎｜cari-party", ["cariparty"],
             "Cari teman mabar Mobile Legends."),
            ("news", "📣｜info-tournament", ["infotournament"],
             "Info tournament Mobile Legends."),
        ],
    },
]

_KELAS = {
    "text": (discord.TextChannel,),
    "news": (discord.TextChannel,),
    "voice": (discord.VoiceChannel,),
}

_SEDANG_SETUP = set()


# ==========================================
# HELPER
# ==========================================

def _cari_channel(guild, jenis, keys, dipakai, cat=None):
    """
    Cari channel lewat nama yang dibersihkan, DENGAN memeriksa jenisnya
    (supaya text "general" tidak tertukar dengan voice "General").
    Kalau ada beberapa yang cocok, pilih yang sudah di category `cat`.
    """
    kandidat = [
        c for c in guild.channels
        if isinstance(c, _KELAS[jenis]) and c.id not in dipakai
        and ss._normal(c.name) in keys
    ]
    if cat is not None:
        for c in kandidat:
            if c.category_id == cat.id:
                return c
    return kandidat[0] if kandidat else None


def _role_target(guild):
    r = {k: ss._cari_role(guild, nama) for k, nama in KUNCI_ROLE.items()}
    r["owner"] = ss._cari_role(guild, ss.NAMA_ROLE_OWNER, longgar=True)
    r["admin"] = ss._cari_role(guild, ss.NAMA_ROLE_ADMIN, longgar=True)
    r["bot"] = ss._cari_role(guild, ss.NAMA_ROLE_BOT)
    return r


def _channel_sisa(guild, dipakai):
    """Channel (bukan category) yang tidak masuk struktur baru."""
    return [
        c for c in guild.channels
        if not isinstance(c, discord.CategoryChannel) and c.id not in dipakai
    ]


def _overwrites(guild, akses, r, kunci=None):
    ow = {}

    def pasang(target, **flags):
        f = ss._boleh(guild, flags)
        if target is not None and f:
            ow[target] = discord.PermissionOverwrite(**f)

    staff = [x for x in (r["owner"], r["admin"], r["bot"]) if x]
    me = guild.me
    izin_bot = dict(
        view_channel=True, send_messages=True, embed_links=True,
        attach_files=True, add_reactions=True, read_message_history=True,
        connect=True, speak=True,
    )

    if akses == "lobby":
        pasang(guild.default_role, view_channel=True,
               read_message_history=True, send_messages=False,
               add_reactions=False, create_public_threads=False,
               create_private_threads=False, send_messages_in_threads=False)
        for s_ in staff:
            pasang(s_, send_messages=True, embed_links=True,
                   attach_files=True, add_reactions=True)
        pasang(me, **izin_bot)

    else:  # gated
        pasang(guild.default_role, view_channel=False)
        pasang(r.get(kunci), **ss.IZIN_AKSES_PENUH)
        for s_ in staff:
            pasang(s_, **ss.IZIN_AKSES_PENUH)
        pasang(me, **izin_bot)
        # Bot lain (musik, dll) tetap bisa masuk
        for m in guild.members:
            if m.bot and m.id != me.id:
                pasang(m, **izin_bot)

    return ow


# ==========================================
# TOMBOL PILIH ROLE (PERSISTEN)
# ==========================================

class AlbrtRolePickerView(discord.ui.View):
    """timeout=None + custom_id tetap = tombol jalan terus setelah restart."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Growtopia", emoji="🌱",
                       style=discord.ButtonStyle.success,
                       custom_id="algi:albrt:gt", row=0)
    async def tombol_gt(self, interaction, button):
        await ss._pilih_role(interaction, ROLE_GT, toggle=True)

    @discord.ui.button(label="Mobile Legends", emoji="🟣",
                       style=discord.ButtonStyle.primary,
                       custom_id="algi:albrt:ml", row=0)
    async def tombol_ml(self, interaction, button):
        await ss._pilih_role(interaction, ROLE_ML, toggle=True)

    @discord.ui.button(label="Info Role", emoji="👥",
                       style=discord.ButtonStyle.secondary,
                       custom_id="algi:albrt:info", row=1)
    async def tombol_info(self, interaction, button):
        embed = discord.Embed(
            title="👥 Info Role", colour=WARNA_EMBED,
            description=(
                "👑 **Owner & Admin**: mengelola server\n"
                "🌱 **Growtopia**: akses category Growtopia (hosting, "
                "meeting, public chat, bot chat)\n"
                "🟣 **Mobile Legends**: akses category Mobile Legends "
                "(party, scrim, tournament)\n"
                "🤖 **Bot**: bot layanan server\n\n"
                "Kamu boleh memilih keduanya. Tekan tombol role lagi untuk "
                "melepasnya. Category yang belum kamu ambil rolenya tidak "
                "akan terlihat."
            ),
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @discord.ui.button(label="Anti Scam", emoji="🛡️",
                       style=discord.ButtonStyle.danger,
                       custom_id="algi:albrt:scam", row=1)
    async def tombol_scam(self, interaction, button):
        embed = discord.Embed(
            title="🛡️ Tips Anti Scam", colour=discord.Colour.red(),
            description=(
                "• Selalu beli/jual lewat **middleman**.\n"
                "• Jangan percaya siapa pun, termasuk yang mengaku admin.\n"
                "• Hanya percaya **Owner/Admin** komunitas ini.\n"
                "• Jangan pernah membagikan password atau kode login.\n"
                "• Curiga sesuatu? Langsung lapor ke Owner atau Admin."
            ),
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)


# ==========================================
# TEKS START / RULES / ABOUT
# ==========================================

def _embed_start(peta):
    teks = (
        f"Selamat datang di **{NAMA_SERVER}**! 🎉\n\n"
        "Pilih role-mu lewat tombol di bawah untuk membuka channel "
        "komunitas.\n\n"
        "**Ayo mulai!**\n"
        f"📜 Baca aturan di {ss._m(peta, 'rules')}\n"
        f"📖 Kenali server di {ss._m(peta, 'aboutserver')}\n"
        f"📢 Info terbaru di {ss._m(peta, 'announcement')}\n\n"
        "**Pilih role** (boleh keduanya)\n"
        "🌱 **Growtopia**: hosting, meeting, public chat, dan bot chat\n"
        "🟣 **Mobile Legends**: party, scrim, dan tournament\n\n"
        "Tekan tombol role lagi untuk melepasnya."
    )
    e = discord.Embed(title="Get Started!", description=teks,
                      colour=WARNA_EMBED)
    e.set_footer(text=f"{NAMA_SERVER} • ALGI ASISTEN")
    return e


def _embed_rules():
    baris = [f"{emoji} **{i}.** {teks}"
             for i, (emoji, teks) in enumerate(ATURAN_SERVER, start=1)]
    e = discord.Embed(
        title="📜 Rules",
        description="\n\n".join(baris),
        colour=WARNA_EMBED,
    )
    e.set_footer(text=f"{NAMA_SERVER} • By staying in this server, "
                      "you agree to these rules")
    return e


def _embed_about(peta):
    e = discord.Embed(
        title="📖 Tentang " + NAMA_SERVER,
        description="Server Komunitas Growtopia yang dibangun Albrttt.",
        colour=WARNA_EMBED,
    )
    e.add_field(
        name="🎰 Casino",
        value="Play casino always with Albrttt, 100% trusted.",
        inline=False)
    e.add_field(
        name="💱 Buy / Sell",
        value="Buy/sell chat @albrttt (owner komunitas).",
        inline=False)
    e.add_field(
        name="📲 Social Media",
        value=("Follow our social media for updated information about "
               "Albrttt and team."),
        inline=False)
    e.add_field(
        name="🚀 Mulai dari mana",
        value=(
            f"{ss._m(peta, 'start')}: pilih role-mu\n"
            f"{ss._m(peta, 'rules')}: baca aturan dulu\n"
            f"{ss._m(peta, 'publicchat')}: ngobrol santai\n"
            f"{ss._m(peta, 'botchat')}: bot chat"
        ), inline=False)
    e.set_footer(text=f"{NAMA_SERVER} • ALGI ASISTEN")
    return e


# Channel yang diberi teks oleh bot (kunci internal dari STRUKTUR).
_ID_KANAL_TEKS = ("start", "rules", "aboutserver")


async def kirim_teks_server(guild, peta, laporan):
    state = ss._muat_state()
    sg = state.setdefault(str(guild.id), {})

    ch_start = peta.get("start")
    ch_rules = peta.get("rules")
    ch_about = peta.get("aboutserver")

    # Bersihkan dulu semua isi lama di 3 channel ini.
    for ch in (ch_start, ch_rules, ch_about):
        if ch:
            await ss._pastikan_bisa_kirim(guild, ch, laporan)
            try:
                await ss._bersihkan_channel(ch, laporan)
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
                f"{ch.mention}. Beri role bot izin View Channel, Send "
                "Messages, Embed Links, Attach Files di channel itu, lalu "
                "jalankan `#setupalbrt teks`."
            )
        except discord.HTTPException as error:
            laporan.append(f"❌ {nama_tampil} di {ch.mention}: {error}")

    if ch_start:
        async def kirim_start():
            banner = ss._cari_banner()
            if banner:
                await ss._kirim_ulang(
                    ch_start, sg, "start_banner",
                    file=discord.File(banner, filename=os.path.basename(banner)),
                )
            else:
                laporan.append(
                    "⚠️ Banner tidak ditemukan, dilewati. Taruh start_here.gif "
                    "di folder: " + os.path.join(ss._FOLDER_PROJECT, "assets")
                )
            view = AlbrtRolePickerView()
            ss._tambah_link(view, guild, [
                ("Rules", "📜", ch_rules),
                ("About", "📖", ch_about),
                ("Public Chat", "💬", peta.get("publicchat")),
            ])
            await ss._kirim_ulang(ch_start, sg, "start",
                                  embed=_embed_start(peta), view=view)

        await kirim(ch_start, "Sambutan + tombol role", kirim_start)

    if ch_rules:
        async def kirim_rules():
            await ss._kirim_ulang(ch_rules, sg, "rules", embed=_embed_rules())

        await kirim(ch_rules, "Rules", kirim_rules)

    if ch_about:
        async def kirim_about():
            view = discord.ui.View(timeout=None)
            ss._tambah_link(view, guild, [
                ("Rules", "📜", ch_rules),
                ("Public Chat", "💬", peta.get("publicchat")),
                ("Bot Chat", "🤖", peta.get("botchat")),
            ], row=0)
            for label, emoji, url in LINK_SOSMED:
                view.add_item(discord.ui.Button(
                    style=discord.ButtonStyle.link, label=label,
                    emoji=emoji, url=url, row=1,
                ))
            await ss._kirim_ulang(ch_about, sg, "about",
                                  embed=_embed_about(peta), view=view)

        await kirim(ch_about, "About", kirim_about)

    ss._simpan_state(state)


def _peta_channel_ada(guild):
    """Peta kunci -> channel untuk struktur yang SUDAH ada (tanpa mengubah)."""
    peta, dipakai = {}, set()
    for kat in STRUKTUR:
        cat = ss._cari_kategori(guild, kat["keys"])
        for jenis, nama, keys, topik in kat["isi"]:
            ch = _cari_channel(guild, jenis, keys, dipakai, cat)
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
        if ss._cari_role(guild, nama):
            ada.append(nama)
            continue
        await guild.create_role(
            name=nama, colour=warna,
            permissions=discord.Permissions(**ss._boleh(guild, ss._IZIN_UMUM)),
            hoist=False, mentionable=False, reason=ALASAN,
        )
        dibuat.append(nama)
    if dibuat:
        laporan.append("＋ Role dibuat: " + ", ".join(f"**{n}**" for n in dibuat))
    if ada:
        laporan.append("✔ Role sudah ada: " + ", ".join(f"**{n}**" for n in ada))


async def _langkah_struktur(guild, r, laporan, status=None):
    peta, dipakai, urutan_kat = {}, set(), []
    dibuat, khusus, news_biasa = [], [], []
    jumlah_rapi = 0

    for kat in STRUKTUR:
        ow = _overwrites(guild, kat["akses"], r, kat.get("role"))
        cat = ss._cari_kategori(guild, kat["keys"])

        if cat is None:
            cat = await guild.create_category(
                kat["nama"], overwrites=ow, reason=ALASAN)
            dibuat.append(f"category {kat['nama']}")
        else:
            await cat.edit(name=kat["nama"], overwrites=ow, reason=ALASAN)
        urutan_kat.append(cat)

        if status:
            await ss._edit_aman(status, f"⏳ Menyusun channel: {kat['nama']} ...")

        for jenis, nama, keys, topik in kat["isi"]:
            ch = _cari_channel(guild, jenis, keys, dipakai, cat)

            if ch is None:
                if jenis == "voice":
                    ch = await guild.create_voice_channel(
                        nama, category=cat, overwrites=ow, reason=ALASAN)
                else:
                    try:
                        ch = await guild.create_text_channel(
                            nama, category=cat, overwrites=ow, topic=topik,
                            news=(jenis == "news"), reason=ALASAN)
                    except discord.HTTPException:
                        if jenis != "news":
                            raise
                        # Community belum aktif: jadikan text biasa
                        ch = await guild.create_text_channel(
                            nama, category=cat, overwrites=ow, topic=topik,
                            reason=ALASAN)
                        news_biasa.append(nama)
                dipakai.add(ch.id)
                dibuat.append(nama)
                await ch.move(end=True, category=cat, reason=ALASAN)
            else:
                dipakai.add(ch.id)
                # Channel yang punya izin khusus sendiri TIDAK ditimpa,
                # kecuali di category lobby (izinnya wajib sama).
                sinkron = (
                    kat["akses"] == "lobby"
                    or (not ch.overwrites)
                    or ch.permissions_synced
                )
                # Nama/emoji buatanmu (yang sudah pakai "｜") dipertahankan.
                if "｜" not in ch.name and ch.name != nama:
                    await ch.edit(name=nama, reason=ALASAN)
                await ch.move(end=True, category=cat, sync_permissions=sinkron,
                              reason=ALASAN)
                jumlah_rapi += 1
                if not sinkron:
                    khusus.append(ch.name)
                    if isinstance(ch, discord.TextChannel):
                        await ss._pastikan_bisa_kirim(guild, ch, laporan)
            peta[keys[0]] = ch

    for i, cat in enumerate(urutan_kat):
        await cat.edit(position=i, reason=ALASAN)

    laporan.append(
        f"✔ {len(urutan_kat)} category diurutkan dan {jumlah_rapi} channel "
        "yang sudah ada dirapikan (nama dan emoji buatanmu dipertahankan)"
    )
    if dibuat:
        laporan.append("＋ Dibuat: " + ", ".join(f"**{n}**" for n in dibuat))
    if news_biasa:
        laporan.append(
            "ℹ️ Fitur Community belum aktif, jadi dibuat sebagai text biasa: "
            + ", ".join(news_biasa)
        )
    if khusus:
        laporan.append(
            "ℹ️ Izin khusus channel dipertahankan (cek manual kalau perlu): "
            + ", ".join(khusus)
        )

    sisa = _channel_sisa(guild, dipakai)
    if sisa:
        laporan.append(
            "ℹ️ Channel lama yang tidak masuk struktur (dibiarkan, hapus "
            "manual kalau tidak perlu): "
            + ", ".join(f"**{c.name}**" for c in sisa)
        )

    nama_baru = {c.id for c in urutan_kat}
    kosong = [c.name for c in guild.categories
              if c.id not in nama_baru and not c.channels]
    if kosong:
        laporan.append(
            "ℹ️ Category lama kini kosong (boleh kamu hapus manual): "
            + ", ".join(f"**{n}**" for n in kosong)
        )

    return peta


# ==========================================
# PREVIEW
# ==========================================

def _teks_preview(guild):
    baris = [f"**🔍 PREVIEW SETUP {NAMA_SERVER.upper()}** (belum ada yang diubah)\n"]

    kurang = ss._izin_kurang(guild)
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
            f"• {nama}: " + ("sudah ada" if ss._cari_role(guild, nama) else "akan dibuat")
        )

    if "COMMUNITY" not in guild.features:
        baris.append(
            "\nℹ️ Fitur Community belum aktif: announcement dan "
            "info-tournament akan dibuat sebagai text biasa."
        )

    baris.append("\n**Category & channel (urutan dari atas)**")
    dipakai = set()
    for kat in STRUKTUR:
        if kat["akses"] == "gated":
            akses = f"hanya role {KUNCI_ROLE[kat['role']]} yang bisa melihat"
        else:
            akses = "semua bisa lihat, hanya staff yang kirim"
        cat = ss._cari_kategori(guild, kat["keys"])
        baris.append(f"\n__{kat['nama']}__ ({akses})")
        for jenis, nama, keys, topik in kat["isi"]:
            ch = _cari_channel(guild, jenis, keys, dipakai, cat)
            if ch:
                dipakai.add(ch.id)
                if "｜" in ch.name or ch.name == nama:
                    baris.append(f"• {ch.name}")
                else:
                    baris.append(f"• {ch.name} → **{nama}**")
            else:
                baris.append(f"• ＋ baru: **{nama}**")

    sisa = _channel_sisa(guild, dipakai)
    if sisa:
        baris.append(
            "\nℹ️ Channel lama yang tidak masuk struktur (dibiarkan, tidak "
            "dihapus): " + ", ".join(c.name for c in sisa)
        )

    baris.append(
        "\n🧹 **SEMUA pesan lama** di channel start, rules, dan about-server "
        "akan DIHAPUS lalu diganti teks baru."
    )
    baris.append("Tidak ada channel, category, atau role yang dihapus.")
    baris.append("\nLanjut? Ketik `#setupalbrt jalankan`")
    return "\n".join(baris)


# ==========================================
# PINTU UTAMA
# ==========================================

_POLA = re.compile(r"^#\s*(?:tolong\s+)?setup\s*albrt\b(.*)$",
                   re.IGNORECASE | re.DOTALL)


async def proses_perintah(bot, message, is_bos):
    """
    Return True kalau pesan ini perintah setupalbrt (sudah ditangani).
    """
    cocok = _POLA.match((message.content or "").strip())
    if not cocok:
        return False

    args = cocok.group(1).lower().split()

    # Hanya "#setupalbrt", "... jalankan", "... teks". Selain itu dianggap
    # pertanyaan biasa untuk AI, jadi tidak dicegat di sini.
    if args and args[0] not in ("jalankan", "teks"):
        return False

    if not message.guild:
        await message.channel.send("❌ Perintah ini hanya bisa dipakai di server.")
        return True

    if not is_bos:
        await message.channel.send("❌ Maaf, cuma Bos Algi yang bisa setup server.")
        return True

    guild = message.guild

    # Pengaman: jangan sampai terjalankan di server lain.
    if guild.id != ALBRT_GUILD_ID:
        await message.channel.send(
            f"❌ Perintah ini khusus {NAMA_SERVER} (ID `{ALBRT_GUILD_ID}`)."
        )
        return True

    # --- PREVIEW ---
    if not args:
        for bagian in ss._pecah(_teks_preview(guild)):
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
        await ss._kirim_laporan(
            message,
            ss._pecah("\n".join(laporan) or "Tidak ada channel yang cocok."),
            ids,
        )
        return True

    # --- JALANKAN ---
    if guild.id in _SEDANG_SETUP:
        await message.channel.send("⏳ Setup server masih berjalan, tunggu sampai selesai.")
        return True

    kurang = ss._izin_kurang(guild)
    if kurang:
        await message.channel.send(
            "❌ Bot belum punya izin: " + ", ".join(f"`{i}`" for i in kurang)
            + "\nBerikan izin itu ke role bot dulu. Tidak ada yang diubah."
        )
        return True

    _SEDANG_SETUP.add(guild.id)
    laporan, peta = [], None
    status = await message.channel.send("⏳ Setup server dimulai ...")

    async def langkah(judul, fungsi):
        # Satu langkah gagal tidak menghentikan langkah lain.
        try:
            await ss._edit_aman(status, f"⏳ {judul} ...")
            return await fungsi()
        except discord.Forbidden as error:
            laporan.append(f"❌ {judul}: Discord menolak ({error.text or 'izin kurang'})")
        except discord.HTTPException as error:
            laporan.append(f"❌ {judul}: {error.text or error}")
        except Exception as error:
            print(f"[SETUP ALBRT] Error di '{judul}': {error!r}")
            laporan.append(f"❌ {judul}: {error!r}")
        return None

    try:
        await langkah("Membuat role", lambda: _langkah_role(guild, laporan))
        r = _role_target(guild)

        for kunci in ("gt", "ml"):
            if r[kunci] is not None and not ss._bisa_edit(guild, r[kunci]):
                laporan.append(
                    f"⚠️ Role **{r[kunci].name}** posisinya di atas/sejajar "
                    "role bot, sehingga tombol role tidak bisa memberikannya. "
                    "Seret role bot ke atas di Server Settings → Roles."
                )

        peta = await langkah("Menyusun category dan channel",
                             lambda: _langkah_struktur(guild, r, laporan, status))

        if peta:
            await langkah("Mengirim teks start, rules, about",
                          lambda: kirim_teks_server(guild, peta, laporan))
        else:
            laporan.append("⚠️ Struktur channel gagal, teks tidak dikirim.")
    finally:
        _SEDANG_SETUP.discard(guild.id)

    ringkas = "**✅ Setup server selesai**\n\n" + "\n".join(laporan)
    await ss._edit_aman(status, "✅ Selesai, laporan di bawah.")
    ids = {peta[k].id for k in _ID_KANAL_TEKS if peta and k in peta}
    await ss._kirim_laporan(message, ss._pecah(ringkas), ids)
    return True