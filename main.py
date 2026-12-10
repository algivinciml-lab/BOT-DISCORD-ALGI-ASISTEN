import os
import re
import asyncio
import difflib
import sqlite3

import discord
from discord import app_commands
from discord.ext import commands, tasks, voice_recv
from dotenv import load_dotenv

from database.database import (
    initialize_database,
    create_user,
    get_user_by_discord_id,
    get_connection,
    set_user_verified,
    set_user_role,
    get_quota_status,
    increment_daily_chat_count,
    save_conversation_by_discord_id,
    get_conversations_by_discord_id,
    get_memories_by_discord_id
)

from services.identity import (
    DAILY_LIMIT_USER,
    get_identity_info,
    is_bos_algi,
)
from services.admin_access import boleh_menggunakan_kick
from services.diagnostics import format_status_report
from services.gemini_client import client as gemini_client
from services.groq_client import client as groq_client
from services.member_lookup import (
    buat_laporan,
    cari_member,
    laporan_ke_embed,
    laporan_ke_teks,
)
from services.router import ask_ai
from services.voice_assistant import (
    DaveAwareVoiceRecvClient,
    deskripsi_tts,
    SESSIONS,
    start_session,
    stop_session,
    voice_runtime_error,
)
from services.profil_bot import tanya_profil_bot, teks_profil_bot
from services.memory_cmd import proses_perintah_memory
from services.profil_bos import get_deskripsi_bos, get_profil_bos
from services.waktu import tanggal_hari_ini_str
from services.channel_cmd import proses_perintah_channel
from services.kuis import (
    JUMLAH_SOAL_MAKS,
    JUMLAH_SOAL_MIN,
    MODE_KUIS_LOGIKA,
    proses_interaksi_kuis,
)
from services import lirik_jockie
from services import server_setup
from services import neptune_setup
from services import Albrt_setup

from services.penjadwal import (
    JadwalError,
    siapkan_tabel,
    parse_jadwal,
    hitung_pending,
    tambah_jadwal,
    ambil_jatuh_tempo,
    klaim_jadwal,
    tandai_jadwal,
    pulihkan_jadwal_menggantung,
    daftar_pending,
    batalkan_jadwal,
    format_waktu,
    waktu_baris,
    terlambat_menit,
    TARGET_ALL,
    mirip_jadwal,
)


# ==========================================
# LOAD ENV
# ==========================================

load_dotenv()

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")

# Password BOSS (akses penuh, unlimited chat) & USER
# (akses terbatas, kena limit chat harian). Diverifikasi
# lewat DM bot, sama seperti mekanisme lama, hanya sekarang
# dipecah jadi 2 tingkat akses alih-alih 1 password tunggal.
BOSS_PASSWORD = os.getenv("BOSS_PASSWORD")
USER_PASSWORD = os.getenv("USER_PASSWORD")

# Backward-compat: kalau project lama masih pakai
# ALGI_PASSWORD (password tunggal) dan belum sempat
# mengisi BOSS_PASSWORD di .env, anggap itu password Boss
# supaya bot tidak langsung mati saat upgrade.
if not BOSS_PASSWORD:
    BOSS_PASSWORD = os.getenv("ALGI_PASSWORD")

# CATATAN IDENTITAS:
# Siapa Bos Algi ditentukan HANYA oleh Discord User ID di
# services/identity.py (BOS_ALGI_IDS). BOSS_DISCORD_ID di .env
# tidak dipakai lagi (boleh dihapus). DAILY_LIMIT_USER (10 chat/hari
# untuk user biasa) juga diatur di services/identity.py.


if not DISCORD_TOKEN:
    raise ValueError(
        "DISCORD_TOKEN tidak ditemukan di file .env"
    )

if not BOSS_PASSWORD:
    raise ValueError(
        "BOSS_PASSWORD (atau ALGI_PASSWORD lama) tidak "
        "ditemukan di file .env"
    )

if not USER_PASSWORD:
    raise ValueError(
        "USER_PASSWORD tidak ditemukan di file .env. "
        "Isi dengan password khusus untuk user biasa "
        "(akses terbatas), contoh: USER_PASSWORD=Isi_Password_kamu"
    )

if BOSS_PASSWORD == USER_PASSWORD:
    raise ValueError(
        "BOSS_PASSWORD dan USER_PASSWORD tidak boleh sama, "
        "karena keduanya menentukan tingkat akses yang berbeda."
    )

# Platform yang diizinkan untuk PROFIL BOS ALGI
# (dijaga daftar tetap supaya rapi, tidak asal-asalan)
PLATFORM_PROFIL_VALID = (
    "instagram",
    "whatsapp",
    "discord",
    "website"
)


# ==========================================
# DATABASE
# ==========================================

initialize_database()
siapkan_tabel()
pulihkan_jadwal_menggantung()


# ==========================================
# DISCORD INTENTS
# ==========================================

intents = discord.Intents.default()

intents.message_content = True
intents.members = True


# ==========================================
# BOT
# ==========================================

bot = commands.Bot(
    command_prefix="!",
    intents=intents,
    # Default: tidak ada pesan bot yang nge-ping siapa pun (termasuk
    # @everyone yang kebetulan tertulis di daftar jadwal/konfirmasi).
    # Pengiriman yang MEMANG harus nge-tag (jadwal terkirim, #tag)
    # menyebut allowed_mentions-nya sendiri.
    allowed_mentions=discord.AllowedMentions(
        everyone=False,
        roles=False,
        users=False,
        replied_user=True
    )
)

_SYNC_SLASH_COMMANDS = False

# Tombol pilih role (welcome) harus didaftarkan sekali saat bot online
# supaya tombolnya tetap berfungsi setelah bot restart.
_VIEW_ROLE_TERPASANG = False


async def _sync_slash_commands_for_guild(guild):
    try:
        bot.tree.copy_global_to(guild=guild)
        synced = await bot.tree.sync(guild=guild)
        print(
            f"[SLASH COMMAND] {len(synced)} command tersinkron "
            f"untuk {guild.name} ({guild.id})."
        )
    except discord.HTTPException as error:
        print(
            f"[SLASH COMMAND] Gagal sinkronisasi untuk "
            f"{guild.name} ({guild.id}): {error}"
        )


@bot.tree.command(name="kuis", description="Mulai kuis pilihan ganda tentang materi pilihanmu.")
@app_commands.describe(
    materi="Materi yang ingin dijadikan soal",
    jumlah="Jumlah soal yang ingin dikerjakan",
)
async def kuis(
    interaction: discord.Interaction,
    materi: str,
    jumlah: app_commands.Range[int, JUMLAH_SOAL_MIN, JUMLAH_SOAL_MAKS],
):
    await proses_interaksi_kuis(interaction, materi, jumlah)


@bot.tree.command(
    name="kuislogika",
    description="Kuis soal cerita untuk melatih penalaran logis terstruktur.",
)
@app_commands.describe(
    materi="Tema atau konteks cerita yang ingin digunakan",
    jumlah="Jumlah soal yang ingin dikerjakan",
)
async def kuislogika(
    interaction: discord.Interaction,
    materi: str,
    jumlah: app_commands.Range[int, JUMLAH_SOAL_MIN, JUMLAH_SOAL_MAKS],
):
    await proses_interaksi_kuis(
        interaction,
        materi,
        jumlah,
        mode=MODE_KUIS_LOGIKA,
    )


@bot.tree.command(
    name="voice_start",
    description="Panggil Algi ke voice untuk ngobrol dengan suara.",
)
async def voice_start(interaction: discord.Interaction):
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        await interaction.response.send_message(
            "Perintah ini hanya bisa dipakai di server.",
            ephemeral=True,
        )
        return

    voice_state = interaction.user.voice
    if not voice_state or not voice_state.channel:
        await interaction.response.send_message(
            "Masuk ke voice channel dulu sebelum memanggil Algi.",
            ephemeral=True,
        )
        return

    user = get_user_by_discord_id(interaction.user.id)
    if not user or user["verified"] != 1:
        await interaction.response.send_message(
            "Verifikasi dulu lewat DM Algi sebelum memakai AI di voice.",
            ephemeral=True,
        )
        return

    runtime_error = voice_runtime_error()
    if runtime_error:
        await interaction.response.send_message(
            runtime_error,
            ephemeral=True,
        )
        return

    if interaction.guild.id in SESSIONS:
        await interaction.response.send_message(
            "Sesi voice Algi sudah aktif di server ini.",
            ephemeral=True,
        )
        return

    bot_member = interaction.guild.me
    if bot_member is None:
        await interaction.response.send_message(
            "Algi belum bisa memeriksa izin voice di server ini.",
            ephemeral=True,
        )
        return

    permissions = voice_state.channel.permissions_for(bot_member)
    if not permissions.connect or not permissions.speak:
        await interaction.response.send_message(
            "Algi perlu izin **Connect** dan **Speak** di voice channel itu.",
            ephemeral=True,
        )
        return

    if interaction.channel is None:
        await interaction.response.send_message(
            "Perintah ini harus dijalankan dari channel teks server.",
            ephemeral=True,
        )
        return
    if not interaction.channel.permissions_for(bot_member).send_messages:
        await interaction.response.send_message(
            "Algi juga perlu izin **Send Messages** di channel tempat "
            "perintah ini dipakai agar bisa memberi tahu server saat sesi "
            "voice aktif.",
            ephemeral=True,
        )
        return

    await interaction.response.defer(ephemeral=True)
    voice_client = interaction.guild.voice_client
    connected_here = False
    try:
        if voice_client is None:
            voice_client = await voice_state.channel.connect(
                cls=DaveAwareVoiceRecvClient,
                timeout=20,
                reconnect=True,
            )
            connected_here = True
        elif not isinstance(voice_client, voice_recv.VoiceRecvClient):
            await interaction.followup.send(
                "Algi sedang terhubung ke voice dengan sesi yang tidak "
                "mendukung penerimaan suara. Putuskan sesi itu dulu.",
                ephemeral=True,
            )
            return
        elif voice_client.channel != voice_state.channel:
            await voice_client.move_to(voice_state.channel)

        await interaction.channel.send(
            "🎙️ **Sesi voice Algi aktif.** Ucapan member yang sudah "
            "terverifikasi di voice channel ini akan ditranskripsi oleh "
            "Groq dan dipakai untuk membuat jawaban; rekaman tidak "
            "disimpan. " + deskripsi_tts() + " Sesi berhenti otomatis "
            "kalau voice channel kosong. Gunakan `/voice_stop` untuk "
            "menghentikan sesi."
        )
        start_session(
            interaction.guild.id,
            voice_client,
            interaction.channel,
            interaction.user.id,
        )
    except (
        discord.ClientException,
        discord.Forbidden,
        discord.HTTPException,
        asyncio.TimeoutError,
        RuntimeError,
    ) as error:
        if connected_here and voice_client and voice_client.is_connected():
            await voice_client.disconnect(force=True)
        print(f"[VOICE] Gagal memulai sesi: {error}")
        await interaction.followup.send(
            "Algi gagal masuk atau memulai sesi voice. Cek izin channel "
            "dan koneksi bot, lalu coba lagi.",
            ephemeral=True,
        )
        return

    await interaction.followup.send(
        f"Algi sudah masuk ke **{voice_state.channel.name}** dan siap "
        "mendengarkan. Pakai `/voice_stop` untuk berhenti.",
        ephemeral=True,
    )


@bot.tree.command(
    name="voice_stop",
    description="Hentikan sesi voice Algi dan putuskan koneksi.",
)
async def voice_stop(interaction: discord.Interaction):
    if not interaction.guild:
        await interaction.response.send_message(
            "Perintah ini hanya bisa dipakai di server.",
            ephemeral=True,
        )
        return

    session = SESSIONS.get(interaction.guild.id)
    if session is None:
        await interaction.response.send_message(
            "Tidak ada sesi voice Algi yang aktif.",
            ephemeral=True,
        )
        return

    if (
        interaction.user.id != session.owner_id
        and not interaction.user.guild_permissions.manage_guild
    ):
        await interaction.response.send_message(
            "Hanya orang yang memulai sesi atau moderator server yang bisa "
            "menghentikannya.",
            ephemeral=True,
        )
        return

    await interaction.response.defer(ephemeral=True)
    try:
        await stop_session(interaction.guild.id)
    except discord.HTTPException as error:
        print(f"[VOICE] Gagal memutus sesi voice: {error}")
        await interaction.followup.send(
            "Sesi dihentikan, tetapi koneksi voice gagal diputus. "
            "Coba lagi atau putuskan Algi secara manual.",
            ephemeral=True,
        )
        return

    await interaction.followup.send(
        "Sesi voice Algi sudah dihentikan dan audio tidak lagi diproses.",
        ephemeral=True,
    )


@bot.event
async def on_voice_state_update(member, before, after):
    if (
        bot.user
        and member.id == bot.user.id
        and before.channel is not None
        and after.channel is None
    ):
        await stop_session(before.channel.guild.id)


def _bos_terverifikasi(discord_id):
    if not is_bos_algi(discord_id):
        return False

    try:
        user = get_user_by_discord_id(discord_id)
    except sqlite3.Error as error:
        print(f"[INTERAKSI AI] Gagal memeriksa verifikasi Bos: {error}")
        return False

    return bool(user and user["verified"] == 1)


# ==========================================
# FUNGSI MEMECAH PESAN DISCORD
# ==========================================

def _format_embed(embed):

    # ==========================================
    # UBAH SATU EMBED (LINK PREVIEW / BERITA)
    # MENJADI TEKS YANG BISA DIBACA AI
    # ==========================================

    baris = ["[EMBED / LINK PREVIEW]"]

    if embed.title:
        baris.append(f"Judul: {embed.title}")

    if embed.description:
        baris.append(f"Isi: {embed.description}")

    if embed.url:
        baris.append(f"URL: {embed.url}")

    if embed.footer and embed.footer.text:
        baris.append(f"Footer/Tanggal: {embed.footer.text}")

    if embed.author and embed.author.name:
        baris.append(f"Sumber: {embed.author.name}")

    return "\n".join(baris)


def extract_pesan_lengkap(message, pertanyaan):

    # ==========================================
    # GABUNGKAN TEKS PESAN + EMBED (LINK
    # PREVIEW BIASA) + PESAN YANG DI-FORWARD
    # ==========================================
    #
    # Sebelumnya bot hanya membaca message.content,
    # jadi kalau user cuma kirim "#nih" plus embed
    # (link preview) atau meneruskan (forward) pesan
    # berisi berita, bot menganggap tidak ada apa-apa
    # yang dikirim. Sekarang embed & forward ikut
    # diekstrak dan disertakan sebagai konteks.

    bagian = []

    if pertanyaan:
        bagian.append(pertanyaan)

    # Embed yang menempel langsung di pesan ini
    # (misal: user paste link lalu Discord otomatis
    # bikin link preview-nya)
    for embed in message.embeds:
        bagian.append(_format_embed(embed))

    # Pesan yang di-forward (fitur "Forward" Discord)
    # isinya TIDAK ada di message.content, tapi ada
    # di message.message_snapshots
    snapshots = getattr(message, "message_snapshots", None) or []

    for snapshot in snapshots:

        if getattr(snapshot, "content", None):

            bagian.append(
                "[PESAN YANG DI-FORWARD]\n"
                f"{snapshot.content}"
            )

        for embed in getattr(snapshot, "embeds", []) or []:
            bagian.append(_format_embed(embed))

    return "\n\n".join(bagian).strip()


def _cocokkan_trigger_setprofil(baris_pertama):

    # ==========================================
    # COCOKKAN TRIGGER "#setprofil" YANG TOLERAN
    # TERHADAP TYPO (mis. "#set profil",
    # "#setprofile", "#set  profil", dll)
    # ==========================================
    #
    # Dicoba dengan menggabungkan 1-3 token pertama
    # (setelah '#'), lalu dibandingkan kemiripannya
    # dengan kata "setprofil". Disyaratkan diawali
    # "set" supaya tidak salah kena trigger "#profil"
    # (fitur beda, untuk MELIHAT profil).

    tokens = baris_pertama.split()

    if not tokens or not tokens[0].startswith("#"):
        return False, []

    tokens_bersih = list(tokens)
    tokens_bersih[0] = tokens_bersih[0][1:]

    for jumlah in (1, 2, 3):

        if jumlah > len(tokens_bersih):
            break

        gabungan = re.sub(
            r"[^a-z]",
            "",
            "".join(tokens_bersih[:jumlah]).lower()
        )

        if not gabungan.startswith("set"):
            continue

        if gabungan == "setprofil":
            return True, tokens_bersih[jumlah:]

        rasio = difflib.SequenceMatcher(
            None, gabungan, "setprofil"
        ).ratio()

        if rasio >= 0.75:
            return True, tokens_bersih[jumlah:]

    return False, []


def _parse_setprofil_pairs(sisa_teks, platform_valid):

    # ==========================================
    # PARSE ISI SETELAH TRIGGER #setprofil MENJADI
    # DAFTAR (platform, link)
    # ==========================================
    #
    # Mendukung banyak platform sekaligus, satu
    # platform per baris, misalnya:
    #
    #   #setprofil
    #   whatsapp https://wa.me/6281234567890
    #   instagram https://instagram.com/username
    #   website https://contoh.com
    #
    # Tetap mendukung format lama satu baris:
    #   #setprofil instagram https://instagram.com/username

    pasangan = []
    baris_tidak_valid = []

    for baris in sisa_teks.splitlines():

        baris = baris.strip()

        if not baris:
            continue

        bagian = baris.split(maxsplit=1)

        if len(bagian) < 2:
            baris_tidak_valid.append(baris)
            continue

        platform = bagian[0].strip().lower()

        # Buang pemisah di depan link (mis. "discord : https://...")
        link = re.sub(r"^[\s:=>\-]+", "", bagian[1]).strip()

        if not link:
            baris_tidak_valid.append(baris)
            continue

        if platform not in platform_valid:
            baris_tidak_valid.append(baris)
            continue

        pasangan.append((platform, link))

    return pasangan, baris_tidak_valid


_POLA_PAGAR = re.compile(r"```([A-Za-z0-9_+#.\-]*)")


def _pecah_baris_panjang(line, batas):

    if len(line) <= batas:
        return [line]

    return [line[i:i + batas] for i in range(0, len(line), batas)]


def split_message(text, max_length=2000):

    # ==========================================
    # PECAH JAWABAN PANJANG (LIMIT DISCORD 2000)
    # ==========================================
    #
    # Sadar blok kode: kalau pemotongan jatuh di tengah blok ```...```,
    # bagian itu DITUTUP dengan ``` dan bagian berikutnya DIBUKA LAGI
    # dengan ```bahasa yang sama. Tanpa ini Discord menampilkan ```
    # mentah, dan karakter seperti __init__ berubah jadi format
    # miring/garis bawah.

    if not text:
        return []

    # Blok kode yang dibuka tapi tidak ditutup (mis. jawaban AI
    # terpotong) ditutup dulu supaya tetap tampil sebagai kotak.
    if text.count("```") % 2 == 1:
        text = text.rstrip("\n") + "\n```"

    # Sisakan ruang untuk penutup (4 karakter) dan pembuka ulang
    # (sampai ~24 karakter).
    batas_baris = max_length - 48

    bagian = []
    current = ""
    ada_isi = False
    dalam_kode = False
    bahasa = ""

    for baris_asli in text.splitlines(keepends=True):

        for line in _pecah_baris_panjang(baris_asli, batas_baris):

            ganjil = line.count("```") % 2 == 1

            sesudah_kode = (not dalam_kode) if ganjil else dalam_kode

            ruang_penutup = 4 if sesudah_kode else 0

            if ada_isi and len(current) + len(line) + ruang_penutup > max_length:

                if dalam_kode:
                    current = current.rstrip("\n") + "\n```"

                bagian.append(current)

                current = f"```{bahasa}\n" if dalam_kode else ""
                ada_isi = False

            current += line
            ada_isi = True

            if ganjil:

                if not dalam_kode:

                    dalam_kode = True

                    cocok = _POLA_PAGAR.search(line)
                    bahasa = (cocok.group(1) if cocok else "")[:20]

                else:

                    dalam_kode = False
                    bahasa = ""

    if ada_isi:
        bagian.append(current)

    return bagian


# ==========================================
# ANTI-PARALEL UNTUK USER BIASA
# ==========================================
#
# Mencegah user biasa mengirim banyak pesan sekaligus supaya
# semuanya lolos pengecekan quota sebelum counter bertambah.

_USER_SEDANG_DIPROSES = set()

# Batas TOTAL satu jawaban AI (detik), termasuk fallback antar mesin
# (Gemini -> Groq). Harus lebih besar dari timeout per-permintaan
# (GEMINI_TIMEOUT_DETIK / GROQ_TIMEOUT_DETIK, masing-masing 45 detik).
# Bisa diganti lewat .env (AI_TIMEOUT_TOTAL_DETIK).
AI_TIMEOUT_TOTAL_DETIK = float(os.getenv("AI_TIMEOUT_TOTAL_DETIK", "120"))


# ==========================================
# FITUR MEMBER (CEK PROFIL) & TAG
# ==========================================
#
# #member [@user | nama | id]  -> laporan profil member
#                                 (tanpa argumen = profil sendiri).
#                                 Boleh dipakai user terverifikasi.
# #tag @user [pesan]           -> bot nge-tag member. KHUSUS BOS ALGI.
#
# Dikerjakan murni oleh Python (tanpa AI, tidak memotong quota).
# Identitas BOS_ALGI/USER_BIASA tetap dari Discord ID; data profil
# hanya informasi tambahan.

MEMBER_TRIGGERS = ("#member", "#cekmember", "#whois")
TAG_TRIGGERS = ("#tag", "#panggil")

# Bentuk alami: "#cek identitas @user", "#cek @user", "#identitas @user",
# "#siapa @user". Dianggap cek profil HANYA kalau ada @mention user atau
# kata kedua termasuk KATA_CEK (supaya "#cek bot" / "#siapa kamu" tetap
# jadi pertanyaan biasa ke AI).
CEK_TRIGGERS = ("#cek", "#identitas", "#siapa", "#info", "#cekidentitas")
KATA_CEK = (
    "identitas", "profil", "profile", "member",
    "user", "akun", "siapa", "info",
)

# "#tag all" -> ping @everyone (khusus Bos).
TAG_SEMUA = ("all", "everyone", "semua")

_TANPA_MENTION = discord.AllowedMentions.none()


def _pisah_nama_dan_isi(sisa):

    # "nama pesan..." atau '"nama panjang" pesan...'

    sisa = (sisa or "").strip()

    if not sisa:
        return "", ""

    cocok = re.match(r'^["“]([^"”]+)["”]\s*(.*)$', sisa, re.DOTALL)

    if cocok:
        return cocok.group(1).strip(), cocok.group(2).strip()

    bagian = sisa.split(maxsplit=1)

    return bagian[0], (bagian[1].strip() if len(bagian) > 1 else "")


async def _handle_member_atau_tag(message, pesan, token, sisa_override=None):

    discord_id = str(message.author.id)

    if not message.guild:

        await message.channel.send(
            "❌ Fitur ini hanya bisa dipakai di server."
        )

        return


    user = get_user_by_discord_id(discord_id)

    if not user or user["verified"] != 1:

        await message.channel.send(
            "🔐 Kamu belum terverifikasi. Kirim password "
            "akses lewat DM bot dulu.",
            allowed_mentions=_TANPA_MENTION
        )

        return


    viewer_bos = is_bos_algi(discord_id)
    is_tag = token in TAG_TRIGGERS

    if is_tag and not viewer_bos:

        await message.channel.send(
            "❌ Maaf, cuma Bos Algi yang bisa menyuruh saya "
            "nge-tag orang."
        )

        return


    sisa = (
        sisa_override
        if sisa_override is not None
        else pesan[len(token):].strip()
    )

    mentions = []

    for m in message.mentions:

        if m.id == bot.user.id:
            continue

        anggota = (
            m if isinstance(m, discord.Member)
            else message.guild.get_member(m.id)
        )

        if anggota:
            mentions.append(anggota)

    target = None
    isi = ""
    catatan = None

    if mentions:

        target = mentions[0]
        isi = re.sub(r"<@!?\d+>", " ", sisa).strip()

    else:

        nama, isi = _pisah_nama_dan_isi(sisa)

        # ======================================
        # TAG SEMUA (@everyone) - KHUSUS BOS
        # ======================================

        if is_tag and nama.lower() in TAG_SEMUA:

            if not message.guild.me.guild_permissions.mention_everyone:

                await message.channel.send(
                    "❌ Saya tidak punya permission "
                    "**Mention Everyone** di server ini.",
                    allowed_mentions=_TANPA_MENTION
                )

                return

            isi = isi[:500]

            if isi:
                teks = f"📣 @everyone {isi}"
            else:
                teks = (
                    "📣 @everyone dipanggil oleh "
                    f"{message.author.display_name}."
                )

            await message.channel.send(
                teks,
                allowed_mentions=discord.AllowedMentions(
                    everyone=True,
                    roles=False,
                    users=False
                )
            )

            print(f"TAG EVERYONE: {message.author} ({discord_id})")

            return

        if not nama:

            if is_tag:

                await message.channel.send(
                    "Format: `#tag @user pesan` atau "
                    "`#tag nama pesan`",
                    allowed_mentions=_TANPA_MENTION
                )

                return

            target = message.author

        else:

            hasil = await cari_member(message.guild, nama)

            if not hasil:

                await message.channel.send(
                    f"❌ Tidak ada member yang cocok dengan **{nama}**.",
                    allowed_mentions=_TANPA_MENTION
                )

                return

            skor_atas = hasil[0][0]

            unik = len(hasil) == 1 or hasil[0][0] > hasil[1][0]

            if not unik or (is_tag and skor_atas < 80):

                daftar = "\n".join(
                    f"- {m.display_name} (`{m.name}`)"
                    for _, m in hasil[:5]
                )

                await message.channel.send(
                    "Ada beberapa kemungkinan / belum yakin. "
                    "Sebut lebih spesifik atau pakai @mention:\n"
                    f"{daftar}",
                    allowed_mentions=_TANPA_MENTION
                )

                return

            target = hasil[0][1]

            if skor_atas < 60:
                catatan = "Hasil paling mirip dengan pencarian kamu."


    if not isinstance(target, discord.Member):

        anggota = message.guild.get_member(target.id)

        if anggota is None:

            await message.channel.send(
                "❌ Akun itu bukan anggota server ini.",
                allowed_mentions=_TANPA_MENTION
            )

            return

        target = anggota


    # ======================================
    # TAG
    # ======================================

    if is_tag:

        if target.id == bot.user.id:

            await message.channel.send(
                "❌ Saya tidak bisa nge-tag diri saya sendiri."
            )

            return

        isi = isi[:500]

        if isi:
            teks = f"📣 {target.mention} {isi}"
        else:
            teks = (
                f"📣 {target.mention} dipanggil oleh "
                f"{message.author.display_name}."
            )

        # Hanya user target yang boleh ter-ping (bukan @everyone/role).
        await message.channel.send(
            teks,
            allowed_mentions=discord.AllowedMentions(
                everyone=False,
                roles=False,
                users=[target]
            )
        )

        print(
            f"TAG: {message.author} ({discord_id}) -> "
            f"{target} ({target.id})"
        )

        return


    # ======================================
    # CEK PROFIL
    # ======================================

    info_bot = None

    if viewer_bos:

        rec = get_user_by_discord_id(target.id)
        hari_ini = tanggal_hari_ini_str()

        info_bot = {
            "terdaftar": rec is not None,
            "verified": bool(rec and rec["verified"] == 1),
            "chat_hari_ini": (
                (rec["daily_chat_count"] or 0)
                if rec and rec["daily_chat_date"] == hari_ini
                else 0
            ),
        }

    laporan = buat_laporan(
        target,
        viewer_is_bos=viewer_bos,
        info_bot=info_bot,
        catatan=catatan
    )

    try:

        await message.channel.send(
            embed=laporan_ke_embed(laporan),
            allowed_mentions=_TANPA_MENTION
        )

    except discord.Forbidden:

        await message.channel.send(
            laporan_ke_teks(laporan),
            allowed_mentions=_TANPA_MENTION
        )


# ==========================================
# PENJADWAL PESAN
# ==========================================

# True  = hanya Bos Algi yang boleh membuat/melihat/membatalkan jadwal.
# False = user terverifikasi lain boleh, tapi hanya di server yang sama
#         dan hanya di channel tempat mereka sendiri boleh mengirim pesan.
JADWAL_HANYA_BOS = True

JADWAL_SUBPERINTAH = ("list", "daftar", "batal", "cancel", "hapus")


@tasks.loop(seconds=5)
async def pengirim_jadwal():

    sekarang = None

    try:

        jadwal_jatuh_tempo = ambil_jatuh_tempo()

        for jadwal in jadwal_jatuh_tempo:

            jadwal_id = jadwal["id"]

            if not klaim_jadwal(jadwal_id):
                continue

            terlambat = terlambat_menit(jadwal, sekarang)

            if terlambat > 10:

                tandai_jadwal(
                    jadwal_id,
                    "terlewat",
                    "Jadwal sudah lewat lebih dari 10 menit."
                )

                continue

            channel = bot.get_channel(int(jadwal["channel_id"]))

            if channel is None:

                try:
                    channel = await bot.fetch_channel(
                        int(jadwal["channel_id"])
                    )
                except (discord.NotFound, discord.Forbidden, discord.HTTPException) as error:
                    tandai_jadwal(
                        jadwal_id,
                        "gagal",
                        f"Channel tidak dapat diakses: {error}"
                    )
                    continue

            isi_pesan = jadwal["pesan"]
            target_id = jadwal["target_id"]
            target_label = jadwal["target_label"]
            tag_all = target_label == TARGET_ALL

            if tag_all:
                isi_pesan = f"@everyone {isi_pesan}"
            elif target_id:
                isi_pesan = f"<@{target_id}> {isi_pesan}"

            try:

                if tag_all:
                    allowed_mentions = discord.AllowedMentions(
                        everyone=True,
                        roles=False,
                        users=False
                    )
                elif target_id:
                    allowed_mentions = discord.AllowedMentions(
                        everyone=False,
                        roles=False,
                        users=[discord.Object(id=int(target_id))]
                    )
                else:
                    allowed_mentions = _TANPA_MENTION

                await channel.send(
                    isi_pesan,
                    allowed_mentions=allowed_mentions
                )

                tandai_jadwal(
                    jadwal_id,
                    "terkirim"
                )

                print(
                    f"JADWAL TERKIRIM: #{jadwal_id} "
                    f"-> channel {jadwal['channel_id']}"
                )

            except (discord.Forbidden, discord.NotFound, discord.HTTPException) as error:

                tandai_jadwal(
                    jadwal_id,
                    "gagal",
                    f"Gagal mengirim pesan: {error}"
                )

                print(
                    f"GAGAL KIRIM JADWAL #{jadwal_id}: {error}"
                )

            except Exception as error:

                # Error tak terduga: jangan biarkan jadwal macet di
                # status 'proses' dan jangan hentikan jadwal lainnya.
                tandai_jadwal(
                    jadwal_id,
                    "gagal",
                    f"Error tak terduga: {error}"
                )

                print(
                    f"ERROR TAK TERDUGA JADWAL #{jadwal_id}: {error}"
                )

    except Exception as error:

        print(
            f"ERROR SCHEDULER: {error}"
        )


@pengirim_jadwal.before_loop
async def sebelum_pengirim_jadwal():
    await bot.wait_until_ready()


async def _probe_model_api(client, nama):
    try:
        await asyncio.wait_for(
            asyncio.to_thread(lambda: next(iter(client.models.list()), None)),
            timeout=10,
        )
        return True
    except asyncio.TimeoutError:
        print(f"[DIAGNOSTIK] Probe {nama} timeout setelah 10 detik.")
    except Exception as error:
        print(
            f"[DIAGNOSTIK] Probe {nama} gagal "
            f"({type(error).__name__}): {error}"
        )

    return False


# ==========================================
# BOT ONLINE
# ==========================================

@bot.event
async def on_ready():
    global _SYNC_SLASH_COMMANDS, _VIEW_ROLE_TERPASANG

    if not _VIEW_ROLE_TERPASANG:
        bot.add_view(server_setup.RolePickerView())
        bot.add_view(Albrt_setup.AlbrtRolePickerView())
        _VIEW_ROLE_TERPASANG = True

    print()
    print("==============================")
    print("       ALGI ASISTEN")
    print("==============================")
    print(f"Bot    : {bot.user}")
    print(f"ID     : {bot.user.id}")
    print(f"Jumlah server : {len(bot.guilds)}")

    print()
    print("Server yang terhubung:")

    for guild in bot.guilds:

        print(
            f"- {guild.name} | ID: {guild.id}"
        )

    print()
    print("Status : ONLINE")
    print("==============================")
    print()

    if not _SYNC_SLASH_COMMANDS:
        try:
            synced = await bot.tree.sync()
            _SYNC_SLASH_COMMANDS = True
            print(f"[SLASH COMMAND] {len(synced)} command tersinkron.")
        except discord.HTTPException as error:
            print(f"[SLASH COMMAND] Gagal sinkronisasi command: {error}")

    for guild in bot.guilds:
        await _sync_slash_commands_for_guild(guild)

    if not pengirim_jadwal.is_running():
        pengirim_jadwal.start()


@bot.event
async def on_guild_join(guild):
    await _sync_slash_commands_for_guild(guild)


# ==========================================
# KONFIGURASI SAMBUTAN (khusus 1 server & 1 channel)
# ==========================================

SAMBUTAN_GUILD_ID = 1529495145987440833
SAMBUTAN_CHANNEL_ID = 1513986066229628998


async def _ambil_channel_sambutan():

    # get_channel() baca dari cache. Kalau belum ada di cache,
    # coba ambil langsung lewat API supaya tidak gagal diam-diam.

    channel = bot.get_channel(SAMBUTAN_CHANNEL_ID)

    if channel is None:

        try:
            channel = await bot.fetch_channel(SAMBUTAN_CHANNEL_ID)

        except (discord.NotFound, discord.Forbidden, discord.HTTPException) as error:

            print(f"[SAMBUTAN] Channel {SAMBUTAN_CHANNEL_ID} tidak bisa diakses: {error}")
            return None

    return channel


# ==========================================
# MEMBER JOIN
# ==========================================

@bot.event
async def on_member_join(member):

    if member.guild.id != SAMBUTAN_GUILD_ID or member.bot:
        return

    channel = await _ambil_channel_sambutan()

    if channel is None:
        return

    teks = (
        f"Hai {member.mention}! 👋🔥 Selamat datang di **Gen Z Server**! 🎉\n"
        "Kenalin, gue **ALGI ASISTEN** 🤖✨ bot yang bakal nemenin dan "
        "bantuin lo di server ini.\n"
        "Mau ngobrol bareng gue? Tinggal pakai `#` di awal pesan lo buat "
        "trigger chat. Semoga betah ya! 😎🙌\n\n"
        "Pilih jalurmu dulu lewat tombol di bawah supaya channel "
        "komunitas terbuka. 👇"
    )

    try:
        await channel.send(
            teks,
            # Tombol pilih role (Gen Z / Mobile Legends), sama dengan
            # yang ada di channel welcome.
            view=server_setup.RolePickerView(),
            allowed_mentions=discord.AllowedMentions(
                users=[member],
                everyone=False,
                roles=False,
            ),
        )
    except (discord.Forbidden, discord.HTTPException) as error:
        print(f"[SAMBUTAN] Gagal kirim pesan selamat datang: {error}")

# ==========================================
# MEMBER KELUAR
# ==========================================

@bot.event
async def on_member_remove(member):

    if member.guild.id != SAMBUTAN_GUILD_ID or member.bot:
        return

    channel = await _ambil_channel_sambutan()

    if channel is None:
        return

    teks = (
        f"Bye **{member.display_name}** (`{member.id}`) 👋😢 "
        "telah meninggalkan server.\n"
        "Makasih udah mampir, semoga ketemu lagi ya! 🫡✨"
    )

    try:

        # Tanpa mention: member yang sudah keluar tidak perlu di-ping.
        await channel.send(
            teks,
            allowed_mentions=discord.AllowedMentions.none()
        )

    except (discord.Forbidden, discord.HTTPException) as error:

        print(f"[SAMBUTAN] Gagal kirim pesan perpisahan: {error}")


# ==========================================
# PESAN MASUK
# ==========================================

@bot.event
async def on_message(message):

    # Fitur lirik: baca pesan "Started playing" dari Jockie Music.
    # Harus di paling atas, sebelum pesan bot lain diabaikan.
    if await lirik_jockie.handle_message(message):
        return

    if message.author.bot:
        return


    # ======================================
    # DISCORD USER ID
    # ======================================

    discord_id = str(message.author.id)


    # ======================================
    # DM BOT
    # ======================================

    if isinstance(message.channel, discord.DMChannel):

        password = message.content.strip()


        print(
            f"DM dari {message.author} "
            f"({discord_id})"
        )


        # ==================================
        # CARI USER
        # ==================================

        user = get_user_by_discord_id(
            discord_id
        )


        # ==================================
        # BUAT USER JIKA BELUM ADA
        # ==================================

        if not user:

            user = create_user(
                nama=message.author.name,
                discord_id=discord_id
            )


        # ==================================
        # CEK PASSWORD (BOSS ATAU USER)
        # ==================================
        #
        # Role TIDAK PERNAH dipercaya dari klaim user (mis.
        # "saya boss" di channel biasa). Satu-satunya cara
        # mendapat role tertentu adalah lewat password yang
        # benar via DM ini, lalu disimpan ke database.

        bos_resmi = is_bos_algi(discord_id)

        if password == BOSS_PASSWORD:

            if bos_resmi:

                set_user_verified(
                    discord_id,
                    True
                )

                set_user_role(
                    discord_id,
                    "boss"
                )


                await message.channel.send(
                    "✅ **Verifikasi berhasil.**\n\n"
                    "Selamat datang, Bos Algi.\n"
                    "Akses penuh (unlimited) sudah aktif."
                )


                print(
                    f"USER TERVERIFIKASI SEBAGAI BOS_ALGI: "
                    f"{message.author} "
                    f"({discord_id})"
                )

            else:

                # Password Boss dipakai akun yang BUKAN Discord ID
                # resmi Bos -> ditolak, tanpa verifikasi/privilege.

                await message.channel.send(
                    "❌ **Password salah.**\n"
                    "Akses ditolak."
                )


                print(
                    f"PASSWORD BOS DIPAKAI AKUN NON-BOS (DITOLAK): "
                    f"{message.author} "
                    f"({discord_id})"
                )


        elif password == USER_PASSWORD:

            set_user_verified(
                discord_id,
                True
            )

            # Role di database selalu mengikuti identity
            # (Discord ID), apa pun password yang dipakai.
            set_user_role(
                discord_id,
                "user"
            )


            if bos_resmi:

                await message.channel.send(
                    "✅ **Verifikasi berhasil.**\n\n"
                    "Selamat datang, Bos Algi.\n"
                    "Akses penuh (unlimited) sudah aktif."
                )

            else:

                await message.channel.send(
                    "✅ **Verifikasi berhasil.**\n\n"
                    "Selamat datang! Akses kamu terbatas "
                    f"maksimal {DAILY_LIMIT_USER} chat per hari "
                    "(reset otomatis tiap hari)."
                )


            print(
                f"USER TERVERIFIKASI "
                f"({'BOS_ALGI' if bos_resmi else 'USER_BIASA'}): "
                f"{message.author} "
                f"({discord_id})"
            )


        else:

            await message.channel.send(
                "❌ **Password salah.**\n"
                "Akses ditolak."
            )


            print(
                f"PASSWORD SALAH: "
                f"{message.author} "
                f"({discord_id})"
            )


        return


    # ==========================================
    # PESAN SERVER
    # ==========================================

    pesan = message.content.strip()
    pesan_lower = pesan.lower()

    token_perintah = pesan_lower.split(maxsplit=1)[0] if pesan_lower else ""

    if token_perintah in ("#status", "#diagnostik"):

        if not is_bos_algi(discord_id):
            await message.channel.send(
                "❌ Perintah diagnostik hanya bisa digunakan Bos Algi."
            )
            return

        try:
            user_status = get_user_by_discord_id(discord_id)
        except sqlite3.Error as error:
            print(f"[DIAGNOSTIK] Gagal memeriksa verifikasi Bos: {error}")
            user_status = None
            database_ready = False
        else:
            database_ready = True

        if not user_status or user_status["verified"] != 1:
            if not database_ready:
                laporan = format_status_report(
                    discord_ready=bot.is_ready(),
                    database_ready=False,
                    scheduler_running=pengirim_jadwal.is_running(),
                    gemini_configured=bool(os.getenv("GEMINI_API_KEY")),
                    gemini_ready=False,
                    groq_configured=bool(os.getenv("GROQ_API_KEY")),
                    groq_ready=False,
                )
                await message.channel.send(
                    laporan,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                return

            await message.channel.send(
                "🔐 Verifikasi dulu lewat DM bot untuk menggunakan diagnostik."
            )
            return

        try:
            connection = get_connection()
            try:
                connection.execute("SELECT 1").fetchone()
                database_ready = True
            finally:
                connection.close()
        except sqlite3.Error as error:
            database_ready = False
            print(f"[DIAGNOSTIK] Pemeriksaan SQLite gagal: {error}")

        gemini_configured = bool(os.getenv("GEMINI_API_KEY"))
        groq_configured = bool(os.getenv("GROQ_API_KEY"))
        gemini_ready, groq_ready = await asyncio.gather(
            _probe_model_api(gemini_client, "Gemini"),
            _probe_model_api(groq_client, "Groq"),
        )

        laporan = format_status_report(
            discord_ready=bot.is_ready(),
            database_ready=database_ready,
            scheduler_running=pengirim_jadwal.is_running(),
            gemini_configured=gemini_configured,
            gemini_ready=gemini_ready,
            groq_configured=groq_configured,
            groq_ready=groq_ready,
        )
        await message.channel.send(
            laporan,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        return


    # ==========================================
    # FITUR PENJADWAL PESAN
    # ==========================================

    _bagian_jadwal = pesan_lower.split()
    _token_jadwal = _bagian_jadwal[0] if _bagian_jadwal else ""
    _sub_jadwal = _bagian_jadwal[1] if len(_bagian_jadwal) > 1 else ""

    # "#jadwal hari ini" / "#jadwal pertandingan" BUKAN perintah jadwal
    # pesan; itu pertanyaan biasa dan tetap diteruskan ke AI.
    _jadwal_eksplisit = (
        _token_jadwal == "#jadwalkan"
        or (
            _token_jadwal == "#jadwal"
            and (not _sub_jadwal or _sub_jadwal in JADWAL_SUBPERINTAH)
        )
    )

    # Kalimat natural, mis. "#yaudah gini aja, di jam 19.33 lu chat ...
    # tag user dengan id ... lalu chat "..."" (khusus Bos).
    _jadwal_natural = (
        not _jadwal_eksplisit
        and pesan.startswith("#")
        and is_bos_algi(discord_id)
        and mirip_jadwal(pesan)
    )

    if _jadwal_eksplisit or _jadwal_natural:

        user_jadwal = get_user_by_discord_id(discord_id)

        if not user_jadwal or user_jadwal["verified"] != 1:

            await message.channel.send(
                "🔐 Kamu belum terverifikasi. Kirim password "
                "akses lewat DM bot dulu."
            )

            return

        if JADWAL_HANYA_BOS and not is_bos_algi(discord_id):

            await message.channel.send(
                "❌ Fitur jadwal pesan khusus Bos Algi."
            )

            return

        # ======================================
        # #JADWAL LIST
        # ======================================

        if _jadwal_eksplisit and _token_jadwal == "#jadwal":

            bagian_jadwal = pesan.split(maxsplit=2)
            subperintah = (
                bagian_jadwal[1].lower()
                if len(bagian_jadwal) > 1
                else "list"
            )

            if subperintah in ("list", "daftar"):

                daftar = daftar_pending(
                    message.guild.id,
                    batas=10
                ) if message.guild else []

                if not daftar:
                    await message.channel.send(
                        "📅 Tidak ada jadwal yang masih menunggu."
                    )
                    return

                baris = ["**📅 Jadwal yang menunggu:**"]

                for jadwal in daftar:
                    target = (
                        "@everyone"
                        if jadwal["target_label"] == TARGET_ALL
                        else (
                            f"<@{jadwal['target_id']}>"
                            if jadwal["target_id"]
                            else (jadwal["target_label"] or "tanpa tag")
                        )
                    )
                    baris.append(
                        f"`#{jadwal['id']}` • {format_waktu(waktu_baris(jadwal))}\n"
                        f"→ {target} — {jadwal['pesan']}"
                    )

                await message.channel.send("\n".join(baris))
                return

            if subperintah in ("batal", "cancel", "hapus"):

                if len(bagian_jadwal) < 3 or not bagian_jadwal[2].strip().isdigit():
                    await message.channel.send(
                        "Format: `#jadwal batal <id>`"
                    )
                    return

                jadwal_id = int(bagian_jadwal[2].strip())

                if not message.guild:
                    await message.channel.send(
                        "❌ Fitur jadwal hanya bisa dipakai di server."
                    )
                    return

                if batalkan_jadwal(jadwal_id, message.guild.id):
                    await message.channel.send(
                        f"✅ Jadwal `#{jadwal_id}` berhasil dibatalkan."
                    )
                else:
                    await message.channel.send(
                        f"❌ Jadwal `#{jadwal_id}` tidak ditemukan atau sudah tidak bisa dibatalkan."
                    )

                return

            await message.channel.send(
                "Format jadwal:\n"
                "`#jadwal list`\n"
                "`#jadwal batal <id>`\n"
                "`#jadwalkan besok jam 7 pagi tag @user \"pesan\"`"
            )
            return

        # ======================================
        # #JADWALKAN
        # ======================================

        if not message.guild:
            await message.channel.send(
                "❌ Fitur jadwal hanya bisa dipakai di server."
            )
            return

        isi_jadwal = (
            pesan[len("#jadwalkan"):].strip()
            if _jadwal_eksplisit
            else pesan.lstrip("#").strip()
        )

        if not isi_jadwal:
            await message.channel.send(
                "Format: `#jadwalkan besok jam 7 pagi tag @user \"pesan\"`"
            )
            return

        try:
            hasil_jadwal = parse_jadwal(isi_jadwal)
        except JadwalError as error:
            await message.channel.send(f"❌ {error}")
            return

        # Server tujuan: gunakan Server <ID> bila ditulis; kalau tidak, gunakan server command.
        guild_id = hasil_jadwal.get("guild_id") or message.guild.id
        target_guild = bot.get_guild(int(guild_id))

        if target_guild is None:
            try:
                target_guild = await bot.fetch_guild(int(guild_id))
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                target_guild = None

        if target_guild is None:
            await message.channel.send(
                "❌ Server tujuan tidak ditemukan atau bot tidak terhubung ke server tersebut."
            )
            return

        if hitung_pending(target_guild.id) >= 20:
            await message.channel.send(
                "❌ Jadwal aktif di server tujuan sudah mencapai batas 20."
            )
            return

        target_id = hasil_jadwal["target_id"]
        target_label = hasil_jadwal["target_nama"]
        tag_all = target_label == TARGET_ALL

        if tag_all and not is_bos_algi(discord_id):
            await message.channel.send(
                "❌ Fitur `tag all` pada jadwal hanya boleh digunakan oleh Bos Algi."
            )
            return

        if tag_all:
            target_id = None
        elif target_id:
            target_member = target_guild.get_member(target_id)
            if target_member is None:
                try:
                    target_member = await target_guild.fetch_member(target_id)
                except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                    target_member = None

            if target_member is None:
                await message.channel.send(
                    "❌ Member target tidak ditemukan di server tujuan."
                )
                return

            target_label = target_member.display_name

        elif target_label and not tag_all:
            hasil_member = await cari_member(target_guild, target_label)

            if not hasil_member:
                await message.channel.send(
                    f"❌ Tidak ada member yang cocok dengan **{target_label}** di server tujuan."
                )
                return

            skor_atas = hasil_member[0][0]
            unik = len(hasil_member) == 1 or skor_atas > hasil_member[1][0]

            if not unik or skor_atas < 80:
                daftar = "\n".join(
                    f"- {m.display_name} (`{m.name}`)"
                    for _, m in hasil_member[:5]
                )
                await message.channel.send(
                    "❌ Target belum cukup jelas. Gunakan @mention atau Discord ID.\n"
                    f"Kemungkinan:\n{daftar}"
                )
                return

            target_id = hasil_member[0][1].id
            target_label = hasil_member[0][1].display_name

        channel_id = hasil_jadwal["channel_id"]

        if channel_id:
            try:
                channel_tujuan = bot.get_channel(int(channel_id))
                if channel_tujuan is None:
                    channel_tujuan = await bot.fetch_channel(int(channel_id))
                channel_guild = getattr(channel_tujuan, "guild", None)
                if channel_guild is None or channel_guild.id != target_guild.id:
                    await message.channel.send(
                        "❌ Channel tujuan tidak berada di server yang dipilih."
                    )
                    return
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                await message.channel.send(
                    "❌ Channel tujuan tidak ditemukan atau tidak bisa diakses."
                )
                return
        else:
            if target_guild.id != message.guild.id:
                await message.channel.send(
                    "❌ Kalau memakai Server ID yang berbeda, Channel ID juga wajib ditulis."
                )
                return
            channel_id = message.channel.id

        # ======================================
        # CEK IZIN CHANNEL TUJUAN
        # ======================================

        canal_final = bot.get_channel(int(channel_id))
        saya = target_guild.me

        if canal_final is not None and saya is not None:

            izin_bot = canal_final.permissions_for(saya)

            if not (izin_bot.view_channel and izin_bot.send_messages):
                await message.channel.send(
                    "❌ Bot tidak punya izin mengirim pesan di channel tujuan."
                )
                return

            if tag_all and not izin_bot.mention_everyone:
                await message.channel.send(
                    "❌ Bot tidak punya izin **Mention Everyone** di channel tujuan."
                )
                return

        if not is_bos_algi(discord_id):

            # Bot tidak boleh dijadikan jalan pintas ke channel/server
            # yang tidak bisa diakses user itu sendiri.
            if target_guild.id != message.guild.id:
                await message.channel.send(
                    "❌ Kamu hanya bisa menjadwalkan pesan di server ini."
                )
                return

            if canal_final is None or not canal_final.permissions_for(
                message.author
            ).send_messages:
                await message.channel.send(
                    "❌ Kamu tidak punya izin mengirim pesan di channel itu."
                )
                return

        jadwal_id = tambah_jadwal(
            target_guild.id,
            channel_id,
            target_id,
            target_label,
            hasil_jadwal["pesan"],
            hasil_jadwal["waktu"],
            message.author.id
        )

        target_tampil = (
            "@everyone"
            if tag_all
            else (
                f"<@{target_id}>"
                if target_id
                else "tanpa tag"
            )
        )

        await message.channel.send(
            "✅ **Jadwal berhasil dibuat.**\n"
            f"ID: `#{jadwal_id}`\n"
            f"Server: `{target_guild.id}`\n"
            f"Channel: `{channel_id}`\n"
            f"Waktu: **{format_waktu(hasil_jadwal['waktu'])}**\n"
            f"Target: {target_tampil}\n"
            f"Pesan: {hasil_jadwal['pesan']}"
        )

        print(
            f"JADWAL DIBUAT: #{jadwal_id} oleh {message.author} "
            f"({discord_id})"
        )

        return


    # ==========================================
    # FITUR SETUP SERVER (KHUSUS BOS ALGI)
    # ==========================================
    #
    # "#setupserver" (preview), "#setupserver jalankan",
    # "#setupserver teks". Logikanya ada di services/server_setup.py.
    # Fungsi itu mengembalikan True kalau pesan ini memang perintah
    # setup (sudah ditangani), False kalau bukan.

    if await server_setup.proses_perintah(
        bot,
        message,
        is_bos_algi(discord_id)
    ):
        return


    # ==========================================
    # FITUR SETUP NEPTUNE SERVER (KHUSUS BOS ALGI)
    # ==========================================
    #
    # "#setupneptune" (preview), "#setupneptune jalankan",
    # "#setupneptune teks". Logikanya ada di services/neptune_setup.py.

    if await neptune_setup.proses_perintah(
        bot,
        message,
        is_bos_algi(discord_id)
    ):
        return


    # ==========================================
    # FITUR SETUP ALBRT'S SERVER (KHUSUS BOS ALGI)
    # ==========================================
    #
    # "#setupalbrt" (preview), "#setupalbrt jalankan",
    # "#setupalbrt teks". Logikanya ada di services/albrt_setup.py.

    if await Albrt_setup.proses_perintah(
        bot,
        message,
        is_bos_algi(discord_id)
    ):
        return


    # ==========================================
    # FITUR KICK (KHUSUS BOS ALGI)
    # ==========================================

    # Menerima dua bentuk trigger:
    # "#kick @user" atau "#tolong kick @user"

    KICK_TRIGGERS = ("#kick", "#tolong kick")

    if pesan_lower.startswith(KICK_TRIGGERS):

        # ======================================
        # HANYA BOS ALGI YANG BOLEH
        # ======================================

        if not message.guild:
            await message.channel.send(
                "❌ Perintah kick hanya bisa digunakan di server."
            )
            return

        if not boleh_menggunakan_kick(
            is_bos_algi(discord_id),
            message.author.guild_permissions,
        ):

            await message.channel.send(
                "❌ Perintah kick hanya bisa digunakan Bos Algi yang "
                "memiliki permission **Kick Members** di server."
            )

            print(
                "PERCOBAAN KICK DITOLAK "
                f"(identity/permission tidak memenuhi syarat): {message.author} "
                f"({discord_id})"
            )

            return


        # ======================================
        # CEK PERMISSION BOT
        # ======================================

        if not message.guild.me.guild_permissions.kick_members:

            await message.channel.send(
                "❌ Saya tidak mempunyai "
                "permission **Kick Members**."
            )

            return


        # ======================================
        # CEK TARGET
        # ======================================

        if not message.mentions:

            await message.channel.send(
                "❌ Sebutkan member yang ingin "
                "di-kick.\n\n"
                "Contoh:\n"
                "`#kick @anis`"
            )

            return


        target = message.mentions[0]


        # ======================================
        # JANGAN KICK BOT SENDIRI
        # ======================================

        if target.id == bot.user.id:

            await message.channel.send(
                "❌ Saya tidak bisa men-kick "
                "diri saya sendiri."
            )

            return


        # ======================================
        # JANGAN KICK DIRI SENDIRI
        # ======================================

        if target.id == message.author.id:

            await message.channel.send(
                "❌ Bos Algi tidak bisa "
                "men-kick dirinya sendiri."
            )

            return


        # ======================================
        # CEK ROLE BOT
        # ======================================

        bot_member = message.guild.me


        if target.top_role >= bot_member.top_role:

            await message.channel.send(
                "❌ Saya tidak bisa men-kick "
                "member tersebut karena role "
                "mereka sama atau lebih tinggi "
                "dari role saya."
            )

            return


        # ======================================
        # KICK MEMBER
        # ======================================

        try:

            target_name = str(target)

            await target.kick(
                reason=(
                    "Kick diperintahkan oleh "
                    f"Bos Algi ({message.author})"
                )
            )


            await message.channel.send(
                f"✅ **{target_name}** telah "
                "dikeluarkan dari server."
            )


            print(
                "KICK BERHASIL"
            )

            print(
                f"Pelaku : {message.author}"
            )

            print(
                f"Target : {target_name}"
            )

            print(
                f"Server : {message.guild.name}"
            )


        except discord.Forbidden:

            await message.channel.send(
                "❌ Discord menolak tindakan kick. "
                "Pastikan role bot berada di atas "
                "role target dan permission "
                "**Kick Members** aktif."
            )


        except discord.HTTPException as error:

            print(
                f"ERROR DISCORD KICK: {error}"
            )

            await message.channel.send(
                "❌ Terjadi masalah saat "
                "melakukan kick."
            )


        return


    # ==========================================
    # FITUR MEMORY (#ingat, #memori, #lupa)
    # ==========================================

    balasan_memory = proses_perintah_memory(discord_id, pesan)

    if balasan_memory is not None:

        await message.channel.send(
            balasan_memory,
            allowed_mentions=discord.AllowedMentions.none()
        )

        return


    # ==========================================
    # FITUR PROFIL BOS ALGI
    # ==========================================
    #
    # "#profil" atau "#kontak" -> siapa saja boleh
    # lihat link Instagram/WhatsApp/Discord/Website
    # Bos Algi.
    #
    # "#setprofil <platform> <link>" -> khusus Bos
    # Algi, untuk mengisi/mengubah link tersebut.

    PROFIL_TRIGGERS = ("#profil", "#kontak")

    if pesan_lower.startswith(PROFIL_TRIGGERS):

        profil_bos = get_profil_bos()

        # Pisahkan: tanya profil BOT -> profil bot,
        # tanya profil BOS -> profil Bos (di bawah).
        sisa_profil = pesan_lower

        for _trg in PROFIL_TRIGGERS:

            if sisa_profil.startswith(_trg):
                sisa_profil = sisa_profil[len(_trg):]
                break

        if tanya_profil_bot(sisa_profil):

            await message.channel.send(
                teks_profil_bot((profil_bos or {}).get("discord")),
                allowed_mentions=discord.AllowedMentions.none()
            )

            return

        if not profil_bos:

            await message.channel.send(
                "Belum ada data profil Bos. Bos Algi bisa isi "
                "di file `services/profil_bos.py`, lalu restart bot."
            )

            return


        baris_profil = []

        for platform, link in profil_bos.items():

            # Ambil URL-nya saja (data lama bisa berawalan ": :"),
            # lalu bungkus <...> supaya Discord tidak membuat
            # kotak preview/invite di chat.
            cocok_url = re.search(r"https?://\S+", link or "")

            if cocok_url:
                link_tampil = f"<{cocok_url.group(0)}>"
            else:
                link_tampil = (link or "").strip()

            baris_profil.append(
                f"**{platform.capitalize()}** : {link_tampil}"
            )

        deskripsi_bos = get_deskripsi_bos()

        teks_profil = "**📇 Profil Bos Algi:**\n\n"

        if deskripsi_bos:
            teks_profil += deskripsi_bos + "\n\n"

        teks_profil += "\n".join(baris_profil)

        await message.channel.send(
            teks_profil,
            allowed_mentions=discord.AllowedMentions.none()
        )

        return


    baris_pesan = pesan.split("\n")

    cocok_setprofil, sisa_token_baris1 = _cocokkan_trigger_setprofil(
        baris_pesan[0]
    )

    if cocok_setprofil:

        # ======================================
        # HANYA BOS ALGI YANG BOLEH
        # ======================================

        if not is_bos_algi(discord_id):

            await message.channel.send(
                "❌ Maaf, cuma Bos Algi yang bisa "
                "mengubah data profil."
            )

            return


        # Profil Bos sekarang dibaca dari FILE, bukan database,
        # jadi #setprofil tidak lagi mengubah apa pun.

        await message.channel.send(
            "ℹ️ Profil Bos sekarang diatur lewat file "
            "`services/profil_bos.py`, bukan lewat perintah ini lagi.\n"
            "Edit link di file itu, simpan, lalu restart bot."
        )

        return


    # ==========================================
    # FITUR MEMBER (CEK PROFIL) & TAG
    # ==========================================

    bagian_pesan = pesan_lower.split()
    token_pertama = bagian_pesan[0] if bagian_pesan else ""

    ada_mention = any(m.id != bot.user.id for m in message.mentions)

    if token_pertama in MEMBER_TRIGGERS or token_pertama in TAG_TRIGGERS:

        await _handle_member_atau_tag(message, pesan, token_pertama)

        return

    if token_pertama in CEK_TRIGGERS:

        sisa_cek = pesan[len(token_pertama):].strip()
        potongan = sisa_cek.split(maxsplit=1)
        kata_pertama = potongan[0].lower() if potongan else ""

        if ada_mention or kata_pertama in KATA_CEK:

            if kata_pertama in KATA_CEK:
                sisa_cek = potongan[1] if len(potongan) > 1 else ""

            await _handle_member_atau_tag(
                message,
                pesan,
                "#member",
                sisa_override=sisa_cek
            )

            return


    # ==========================================
    # FITUR KELOLA CHANNEL (KHUSUS BOS ALGI)
    # ==========================================
    #
    # "#buat text di chat-public tentang pencegahan kebakaran"
    # "#hapus chat @anis yang terbaru"
    #
    # Logikanya ada di services/channel_cmd.py. Fungsi itu mengembalikan
    # True kalau pesan ini memang perintah channel (sudah ditangani),
    # False kalau bukan, sehingga pesan lanjut diproses seperti biasa.

    if pesan.startswith("#"):

        if await proses_perintah_channel(message, split_message):
            return


    # ==========================================
    # HANYA PROSES PESAN #
    # ==========================================

    if not pesan.startswith("#"):
        return


    # ==========================================
    # CARI USER
    # ==========================================

    user = get_user_by_discord_id(
        discord_id
    )


    if not user:

        user = create_user(
            nama=message.author.name,
            discord_id=discord_id
        )


    # ==========================================
    # CEK VERIFIKASI
    # ==========================================

    if user["verified"] != 1:

        try:

            await message.author.send(
                "🔐 **ALGI ASISTEN**\n\n"
                "Identitas kamu belum "
                "terverifikasi.\n\n"
                "Silakan kirim password akses "
                "melalui DM ini."
            )

        except discord.Forbidden:

            await message.channel.send(
                f"{message.author.mention}, "
                "saya tidak bisa mengirim DM. "
                "Aktifkan DM dari server ini."
            )

            return


        await message.channel.send(
            f"{message.author.mention}, "
            "identitas kamu belum "
            "terverifikasi.\n"
            "Saya sudah mengirim instruksi "
            "melalui DM."
        )

        return


    # ==========================================
    # HAPUS #
    # ==========================================

    pertanyaan_teks = pesan[1:].strip()

    # ==========================================
    # SERTAKAN EMBED (LINK PREVIEW) & PESAN
    # YANG DI-FORWARD, KALAU ADA
    # ==========================================

    pertanyaan = extract_pesan_lengkap(
        message,
        pertanyaan_teks
    )


    # ==========================================
    # JIKA BENAR-BENAR TIDAK ADA APA-APA
    # (TIDAK ADA TEKS, EMBED, MAUPUN FORWARD)
    # ==========================================

    if not pertanyaan and not message.attachments:

        await message.channel.send(
            "Gunakan format:\n"
            "`# pertanyaan kamu`\n\n"
            "Atau kirim/forward link/berita yang "
            "ingin dibahas."
        )

        return

    # Kalau user mengirim gambar bersama pesan #,
    # tandai gambar agar router otomatis memilih Gemini.
    if message.attachments:
        daftar_gambar = []
        for attachment in message.attachments:
            content_type = (
                attachment.content_type or ""
            ).lower()
            nama_file = (
                attachment.filename or ""
            ).lower()
            if (
                content_type.startswith("image/")
                or nama_file.endswith((
                    ".png", ".jpg", ".jpeg",
                    ".webp", ".gif", ".bmp"
                ))
            ):
                daftar_gambar.append(attachment.filename)

        if daftar_gambar:
            if pertanyaan:
                pertanyaan += "\n\n[ATTACHMENT GAMBAR: ANALISIS VISUAL AKAN DILAKUKAN OLEH GEMINI]"
            else:
                pertanyaan = "[ATTACHMENT GAMBAR: ANALISIS VISUAL AKAN DILAKUKAN OLEH GEMINI]"


    # ==========================================
    # IDENTITAS & LIMIT CHAT HARIAN
    # ==========================================
    #
    # Identitas dan quota ditentukan oleh Discord ID
    # (services/identity.py), BUKAN oleh kolom role di
    # database, klaim user, maupun AI.
    #
    # BOS_ALGI   -> unlimited
    # USER_BIASA -> maksimal 10 chat/hari (reset tanggal WIB)

    identity_info = get_identity_info(discord_id)

    # Nama tampilan Discord, hanya untuk menyapa / menjawab
    # "siapa nama saya". BUKAN bukti identitas (identitas tetap
    # dari Discord ID). Dibersihkan di build_identity_context().
    identity_info["nama_discord"] = message.author.display_name

    tanggal_hari_ini = tanggal_hari_ini_str()

    if not identity_info["is_bos"]:

        if discord_id in _USER_SEDANG_DIPROSES:

            await message.channel.send(
                "⏳ Pertanyaan sebelumnya masih diproses. "
                "Tunggu jawabannya dulu ya."
            )

            return


        status_quota = get_quota_status(
            discord_id,
            tanggal_hari_ini
        )

        if not status_quota["boleh"]:

            await message.channel.send(
                "⛔ Limit chat harian kamu sudah habis "
                f"({DAILY_LIMIT_USER}/{DAILY_LIMIT_USER}). "
                "Coba lagi besok."
            )

            return


    # ==========================================
    # USER SUDAH TERVERIFIKASI
    # ==========================================

    print()
    print("--------------------------------")
    print(
        f"PERTANYAAN ({identity_info['identity']}):"
    )
    print(
        f"{message.author}: {pertanyaan}"
    )
    print("--------------------------------")


    # ==========================================
    # AMBIL RIWAYAT
    # ==========================================

    conversations = get_conversations_by_discord_id(
        discord_id,
        limit=20
    )


    # ==========================================
    # AMBIL MEMORY
    # ==========================================

    memories = get_memories_by_discord_id(
        discord_id,
        limit=20
    )


    # ==========================================
    # AMBIL PROFIL BOS ALGI
    # ==========================================

    profil_bos = get_profil_bos()


    # ==========================================
    # SIMPAN PERTANYAAN
    # ==========================================

    save_conversation_by_discord_id(
        discord_id,
        "user",
        pertanyaan
    )


    # ==========================================
    # GEMINI
    # ==========================================

    if not identity_info["is_bos"]:
        _USER_SEDANG_DIPROSES.add(discord_id)

    try:

        async with message.channel.typing():

            try:

                print(
                    "Menghubungi Gemini..."
                )


                # ==================================
                # BACA ATTACHMENT GAMBAR
                # ==================================
                # Semua gambar dikirim ke Gemini agar
                # soal matematika/diagram/grafik/foto dapat
                # dianalisis secara visual.
                image_data = []

                for attachment in message.attachments:
                    content_type = (
                        attachment.content_type or ""
                    ).lower()

                    nama_file = (
                        attachment.filename or ""
                    ).lower()

                    is_image = (
                        content_type.startswith("image/")
                        or nama_file.endswith((
                            ".png", ".jpg", ".jpeg",
                            ".webp", ".gif", ".bmp"
                        ))
                    )

                    if not is_image:
                        continue

                    try:
                        data_gambar = await attachment.read()

                        mime_type = (
                            content_type
                            if content_type.startswith("image/")
                            else "image/jpeg"
                        )

                        image_data.append({
                            "data": data_gambar,
                            "mime_type": mime_type,
                            "filename": attachment.filename
                        })

                    except Exception as attachment_error:
                        print(
                            "Gagal membaca gambar attachment "
                            f"{attachment.filename}: {attachment_error}"
                        )

                jawaban = await asyncio.wait_for(
                    asyncio.to_thread(
                        ask_ai,
                        pertanyaan,
                        conversations,
                        memories,
                        profil_bos,
                        image_data,
                        identity_info
                    ),
                    timeout=AI_TIMEOUT_TOTAL_DETIK
                )


                print(
                    "Gemini berhasil memberikan jawaban."
                )


                # ==================================
                # QUOTA (HANYA SETELAH AI BERHASIL)
                # ==================================
                #
                # Jangan pernah increment sebelum AI benar-benar
                # berhasil menjawab, supaya request yang gagal
                # tidak memotong jatah chat harian user.

                if not identity_info["is_bos"]:

                    increment_daily_chat_count(
                        discord_id,
                        tanggal_hari_ini
                    )


                # ==================================
                # SIMPAN JAWABAN
                # ==================================

                save_conversation_by_discord_id(
                    discord_id,
                    "assistant",
                    jawaban
                )


                # ==================================
                # PECAH PESAN
                # ==================================

                bagian_jawaban = split_message(
                    jawaban
                )


                print(
                    f"Jawaban dibagi menjadi "
                    f"{len(bagian_jawaban)} bagian."
                )


                # ==================================
                # KIRIM JAWABAN
                # ==================================

                for bagian in bagian_jawaban:

                    await message.channel.send(
                        bagian
                    )


            except asyncio.TimeoutError:

                print(
                    "AI timeout setelah "
                    f"{AI_TIMEOUT_TOTAL_DETIK:.0f} detik "
                    f"(user {discord_id})."
                )

                await message.channel.send(
                    "⏱️ AI-nya kelamaan merespons, jadi gue berhentiin "
                    "dulu. Coba kirim ulang pertanyaannya ya."
                )

            except Exception as error:

                print()
                print("==============================")
                print("       ERROR ")
                print("==============================")
                print(error)
                print("==============================")
                print()


                await message.channel.send(
                    "Maaf, terjadi "
                    "masalah saat memproses "
                    "pertanyaan."
                )

    finally:

        _USER_SEDANG_DIPROSES.discard(discord_id)


# ==========================================
# START BOT
# ==========================================

bot.run(DISCORD_TOKEN)