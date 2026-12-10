import asyncio
import difflib
import os
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

import discord

from database.database import get_user_by_discord_id
from services.identity import get_identity_info, is_bos_algi
from services.member_lookup import cari_member
from services.router import ask_ai


# ==========================================
# FITUR KELOLA CHANNEL (KHUSUS BOS ALGI)
# ==========================================
#
# Dua perintah dengan bahasa natural (semuanya diawali "#"):
#
#   KIRIM TEKS KE CHANNEL
#     #tolong buat text di chat-public tentang pencegahan kebakaran
#     #kirim ke chat-public: "Halo semuanya!"
#
#   HAPUS CHAT MEMBER
#     #hapus chat @anis yang terbaru
#     #hapus 5 chat anis di chat-public
#
# Channel dicari dari NAMA-nya langsung di server (tidak perlu
# menyimpan ID satu per satu), jadi selalu ikut berubah kalau kamu
# membuat / mengganti nama channel. Emoji dan simbol di nama channel
# diabaikan.
#
# Perintah hanya dikerjakan kalau pengirimnya Bos Algi dan sudah
# terverifikasi. Selain itu fungsi ini mengembalikan False, sehingga
# pesan lanjut diproses seperti biasa oleh main.py.


AI_TIMEOUT_DETIK = float(os.getenv("AI_TIMEOUT_TOTAL_DETIK", "120"))

# Batas aman penghapusan: sekali perintah paling banyak 50 pesan,
# dan bot hanya menelusuri 300 pesan terakhir di channel itu.
BATAS_HAPUS_MAKS = 50
BATAS_CARI_RIWAYAT = 300

# Skor minimal (0-100) supaya sebuah nama dianggap cocok.
AMBANG_CHANNEL = 80
AMBANG_MEMBER = 80

_TANPA_MENTION = discord.AllowedMentions.none()
CHANNEL_PYTHON_TOOLS_ID = 1568288309543960698
FILE_PYTHON_TOOLS = (
    Path(__file__).resolve().parents[1] / "data" / "python_tools.txt"
)


# Nama panggilan channel. Kiri = yang kamu ketik, kanan = nama channel
# aslinya (tidak perlu persis, emoji dan tanda hubung diabaikan).
# Silakan tambah sendiri di sini.
ALIAS_CHANNEL = {
    "publik": "chat-public",
    "public": "chat-public",
    "owner": "owner-chat",
    "musik": "bot-music",
    "music": "bot-music",
    "bot ai": "chat-bot-ai",
    "tes": "testing",
    "aturan": "rules",
}

KATA_PENGISI = {
    "tolong", "coba", "bantu", "dong", "ya", "yah", "sih", "deh",
    "bos", "min", "kak", "mohon", "please", "pls",
}

VERBA_KIRIM = {
    "buat", "buatkan", "buatin", "bikin", "bikinin",
    "tulis", "tuliskan", "tulisin",
    "kirim", "kirimkan", "kirimin",
    "posting", "post", "umumkan", "umumin",
    "chat", "ketik", "ketikkan", "ucapkan", "sampaikan",
    "katakan", "bilang",
}

# Kalau ada tanda ":" atau "," tepat setelah nama channel, isi di
# belakangnya dikirim apa adanya (tanpa AI), khusus untuk kata kerja
# ini. Contoh: "#chat di chat-public, Halo semua".
VERBA_LITERAL = {
    "kirim", "kirimkan", "kirimin", "posting", "post",
    "umumkan", "umumin", "tulis", "tuliskan", "tulisin",
    "chat", "ketik", "ketikkan", "ucapkan", "sampaikan",
    "katakan", "bilang",
}

VERBA_HAPUS = {
    "hapus", "hapusin", "hapuskan", "delete", "del", "buang",
}

KATA_BENDA_PESAN = {
    "chat", "pesan", "text", "teks", "komentar",
    "omongan", "ketikan", "tulisan",
}

PREPOSISI_KIRIM = {"di", "ke", "pada", "dalam"}
PREPOSISI_HAPUS = {"di", "pada", "dalam", "dari", "ke"}
KATA_CHANNEL = {"channel", "ch", "room", "kanal"}

PENGHUBUNG_TOPIK = {
    "tentang", "soal", "mengenai", "seputar", "berisi", "isi",
    "dengan", "bahwa", "yaitu", "yg", "yang",
}

KATA_SEMUA = {"semua", "semuanya", "seluruh", "all", "habis"}

# Kata yang BUKAN nama orang di perintah hapus.
KATA_BUANG_NAMA = KATA_BENDA_PESAN | {
    "milik", "dari", "si", "user", "member", "yang", "terbaru",
    "terakhir", "baru", "paling", "barusan", "tadi", "punya",
    "nya", "buah", "satu", "di", "pada", "dalam", "ke", "sebanyak",
    "sejumlah", "itu", "ini", "saja", "aja", "dong", "ya", "tolong",
}

NAMA_IZIN = {
    "view_channel": "View Channel",
    "send_messages": "Send Messages",
    "read_message_history": "Read Message History",
    "manage_messages": "Manage Messages",
}


# ==========================================
# PENCARIAN CHANNEL
# ==========================================

def _normal(teks):

    # Huruf kecil, hanya huruf/angka. Tanda hubung, emoji, simbol,
    # dan tanda baca diubah jadi spasi.
    # "💬｜Chat-Public" -> "chat public"

    hasil = []

    for ch in (teks or "").lower():

        if unicodedata.category(ch)[0] in ("L", "N"):
            hasil.append(ch)
        else:
            hasil.append(" ")

    return " ".join("".join(hasil).split())


def _bersih_kata(kata):

    return re.sub(r"[^\w]", "", (kata or "").lower())


def _skor_channel(frasa, nama_channel):

    u = _normal(frasa)
    u = _normal(ALIAS_CHANNEL.get(u, u))
    c = _normal(nama_channel)

    if not u or not c:
        return 0

    if u == c:
        return 100

    kata_u = u.split()
    kata_c = c.split()

    # Semua kata yang diketik ada di nama channel
    # ("public" -> "chat public"). Makin lengkap makin tinggi.
    if all(k in kata_c for k in kata_u):
        return 70 + 30 * len(u) / len(c)

    # Typo kecil ("chat publik" -> "chat public").
    rasio = difflib.SequenceMatcher(None, u, c).ratio() * 100

    return min(rasio, 95)


def _cari_channel(guild, frasa):

    hasil = []

    for ch in guild.text_channels:

        skor = _skor_channel(frasa, ch.name)

        if skor > 0:
            hasil.append((skor, ch))

    hasil.sort(key=lambda x: x[0], reverse=True)

    return hasil


def _cocokkan_channel_di_awal(guild, kata_kata):

    # Nama channel bisa lebih dari satu kata ("chat public"), jadi
    # dicoba 1 sampai 5 kata pertama dan dipilih yang skornya
    # tertinggi. Kalau seri, pilih yang lebih pendek.
    # Return: (jumlah_kata_terpakai, daftar_hasil) atau (0, []).

    terbaik = (0, 0, [])

    for k in range(1, min(len(kata_kata), 5) + 1):

        frasa = " ".join(kata_kata[:k])
        hasil = _cari_channel(guild, frasa)

        if hasil and hasil[0][0] > terbaik[0] + 0.0001:
            terbaik = (hasil[0][0], k, hasil)

    if terbaik[0] < AMBANG_CHANNEL:
        return 0, []

    return terbaik[1], terbaik[2]


def _pilih_channel(hasil):

    # Return (channel, []) kalau jelas, atau (None, kandidat)
    # kalau ada beberapa yang sama-sama mirip.

    atas = hasil[0]

    if len(hasil) > 1 and atas[0] < 100 and hasil[1][0] >= atas[0] - 4:

        kandidat = [c for s, c in hasil if s >= atas[0] - 4][:5]

        return None, kandidat

    return atas[1], []


def _cari_channel_setelah_preposisi(guild, kata, preposisi):

    # Cari pola "di/ke/pada <nama channel>" di daftar kata.
    # Return: (mulai, akhir, hasil, eksplisit_gagal)
    #   [mulai, akhir) = rentang kata yang dipakai (preposisi + channel)
    #   eksplisit_gagal = True kalau ada kata "channel" tapi
    #                     namanya tidak ketemu.

    kecil = [_bersih_kata(k) for k in kata]
    eksplisit_gagal = False

    for i, k in enumerate(kecil):

        if k not in preposisi:
            continue

        j = i + 1
        eksplisit = False

        while j < len(kata) and kecil[j] in KATA_CHANNEL:
            eksplisit = True
            j += 1

        jumlah, hasil = _cocokkan_channel_di_awal(guild, kata[j:])

        if jumlah:
            return i, j + jumlah, hasil, False

        if eksplisit:
            eksplisit_gagal = True

    return None, None, [], eksplisit_gagal


def _ganti_mention_channel(teks, guild):

    # "<#123>" (hasil klik channel di Discord) diganti nama channelnya
    # supaya diproses sama seperti nama yang diketik.

    def ganti(cocok):

        ch = guild.get_channel(int(cocok.group(1)))

        return ch.name if ch else cocok.group(0)

    return re.sub(r"<#(\d+)>", ganti, teks)


def _izin_kurang(channel, saya, daftar):

    izin = channel.permissions_for(saya)

    return [
        NAMA_IZIN[nama]
        for nama in daftar
        if not getattr(izin, nama)
    ]


def _teks_daftar_channel(guild, batas=10):

    return "\n".join(f"- #{c.name}" for c in guild.text_channels[:batas])


# ==========================================
# BERSIHKAN HASIL AI
# ==========================================

def _bersihkan_hasil_ai(teks):

    teks = (teks or "").strip()

    # Pagar kode pembungkus seluruh jawaban dibuang.
    cocok = re.match(r"^```[A-Za-z]*\n(.*?)\n```$", teks, re.DOTALL)

    if cocok:
        teks = cocok.group(1).strip()

    # Kalimat pembuka ke Bos ("Siap Bos, ini teksnya:") dibuang,
    # karena teks ini dipost ke channel, bukan dibalas ke Bos.
    bagian = teks.split("\n", 1)

    if len(bagian) > 1:

        pertama = bagian[0]

        if (
            len(pertama) <= 120
            and re.match(r"^(siap|baik|oke|ok|tentu|berikut)\b", pertama, re.I)
            and re.search(r"\b(bos|berikut)\b", pertama, re.I)
        ):
            teks = bagian[1].strip()

    return teks


# ==========================================
# PERINTAH: KIRIM TEKS KE CHANNEL
# ==========================================

# Kata pembuka yang menandakan isi di belakang koma adalah PERINTAH
# ke AI, bukan teks yang mau dipost apa adanya.
# "#chat di chat-public, berikan penjelasan mengenai X" -> dibuat AI
# "#chat di chat-public, Hai semua"                    -> apa adanya
KATA_PERINTAH_AI = {
    "berikan", "beri", "kasih", "kasihkan", "jelaskan", "terangkan",
    "uraikan", "jabarkan", "paparkan", "ceritakan", "bahas",
    "bahaskan", "rangkum", "rangkumkan", "ringkas", "ringkaskan",
    "sebutkan", "deskripsikan", "definisikan", "buatkan", "bikinkan",
    "tuliskan", "susun", "susunkan", "carikan", "analisis", "analisa",
    "umumkan", "sampaikan",
}


def _terlihat_seperti_perintah(topik):

    kata = [_bersih_kata(k) for k in topik.split()[:2]]

    if not kata:
        return False

    if kata[0] in KATA_PERINTAH_AI:
        return True

    # "tolong jelaskan ...", "coba ceritakan ..."
    if (
        kata[0] in KATA_PENGISI
        and len(kata) > 1
        and kata[1] in KATA_PERINTAH_AI
    ):
        return True

    return False


async def _perintah_kirim(message, teks, tokens, verba, pecah_pesan):

    guild = message.guild
    kata = [t[0] for t in tokens]

    mulai, akhir, hasil, gagal = _cari_channel_setelah_preposisi(
        guild, kata, PREPOSISI_KIRIM
    )

    if mulai is None:

        if gagal:

            await message.channel.send(
                "❌ Channel itu tidak ketemu. Beberapa channel yang ada:\n"
                f"{_teks_daftar_channel(guild)}",
                allowed_mentions=_TANPA_MENTION
            )

            return True

        # Tidak menyebut channel yang dikenal -> bukan perintah channel,
        # biarkan diproses sebagai pertanyaan biasa ke AI.
        return False

    channel, kandidat = _pilih_channel(hasil)

    if channel is None:

        daftar = "\n".join(f"- #{c.name}" for c in kandidat)

        await message.channel.send(
            "Maksud kamu channel yang mana?\n"
            f"{daftar}\n"
            "Sebut lebih lengkap, atau klik nama channelnya.",
            allowed_mentions=_TANPA_MENTION
        )

        return True

    # ======================================
    # AMBIL ISI / TOPIK
    # ======================================

    # Tanda pemisah tepat setelah nama channel menentukan cara isinya
    # diperlakukan (lihat "TEKS APA ADANYA ATAU DIBUAT AI" di bawah):
    #   ":"  -> sisanya teks jadi, kirim apa adanya
    #   ","  -> teks jadi, KECUALI isinya berupa perintah ke AI
    #           ("berikan penjelasan ...", "jelaskan ...")
    # Kalau setelah nama channel ada kata seperti "tentang" / "soal",
    # itu deskripsi topik -> selalu dibuat AI.
    pemisah = None

    if kata[akhir - 1].endswith((":", ",")):
        pemisah = kata[akhir - 1][-1]

    i = akhir

    while i < len(tokens):

        b = _bersih_kata(kata[i])

        if b and b not in PENGHUBUNG_TOPIK:
            break

        if b:
            pemisah = None
        elif kata[i][0] in ":,":
            pemisah = kata[i][0]

        i += 1

    topik = teks[tokens[i][1]:].strip() if i < len(tokens) else ""

    if not topik:

        await message.channel.send(
            f"Mau menulis apa di **#{channel.name}**? Contoh:\n"
            f"`#buat text di {channel.name} tentang pencegahan kebakaran`",
            allowed_mentions=_TANPA_MENTION
        )

        return True

    # ======================================
    # CEK IZIN BOT
    # ======================================

    kurang = _izin_kurang(
        channel, guild.me, ("view_channel", "send_messages")
    )

    if kurang:

        await message.channel.send(
            f"❌ Saya tidak bisa mengirim ke **#{channel.name}**. "
            f"Izin yang kurang: {', '.join(kurang)}.",
            allowed_mentions=_TANPA_MENTION
        )

        return True

    # ======================================
    # TEKS APA ADANYA ATAU DIBUAT AI
    # ======================================

    cocok_kutip = re.match(r'^["“«](.+)["”»]$', topik, re.DOTALL)

    dari_ai = False

    if cocok_kutip:

        # Dalam tanda kutip = selalu apa adanya, walau bunyinya perintah.
        isi = cocok_kutip.group(1).strip()

    elif pemisah == ":" and verba in VERBA_LITERAL:

        isi = topik

    elif (
        pemisah == ","
        and verba in VERBA_LITERAL
        and not _terlihat_seperti_perintah(topik)
    ):

        isi = topik

    else:

        isi = None

    if isi is None:

        dari_ai = True

        prompt = (
            f"Tulis isi pesan siap posting untuk channel Discord "
            f"'{channel.name}' di server '{guild.name}'.\n"
            f"Permintaan Bos: {teks}\n\n"
            "Aturan keluaran: tulis HANYA isi pesannya, langsung "
            "bisa dipost. Kalau permintaannya meminta penjelasan atau "
            "informasi, tulis penjelasannya itu sendiri sebagai isi "
            "pesan (bukan mengulang permintaannya). Jangan ada kalimat "
            "pembuka atau penutup yang ditujukan ke Bos (contoh: "
            "'Siap Bos', 'Berikut teksnya'). Bahasa Indonesia yang "
            "rapi dan mudah dipahami, boleh emoji secukupnya, tanpa "
            "mention @everyone/@here. Maksimal sekitar 1500 karakter."
        )

        identity_info = get_identity_info(str(message.author.id))

        try:

            async with message.channel.typing():

                jawaban = await asyncio.wait_for(
                    asyncio.to_thread(
                        ask_ai,
                        prompt,
                        None,
                        None,
                        None,
                        None,
                        identity_info
                    ),
                    timeout=AI_TIMEOUT_DETIK
                )

        except asyncio.TimeoutError:

            await message.channel.send(
                "⏱️ AI-nya kelamaan merespons, jadi belum ada yang "
                "dikirim ke channel. Coba ulangi perintahnya."
            )

            return True

        except Exception as error:

            print(f"[CHANNEL] AI gagal membuat teks: {error}")

            await message.channel.send(
                "❌ Maaf, AI gagal membuat teksnya. Belum ada yang "
                "dikirim ke channel."
            )

            return True

        isi = _bersihkan_hasil_ai(jawaban)

        if not isi:

            await message.channel.send(
                "❌ AI membalas kosong, jadi belum ada yang "
                "dikirim ke channel. Coba ulangi."
            )

            return True

    # ======================================
    # KIRIM
    # ======================================

    try:

        for bagian in pecah_pesan(isi):

            await channel.send(
                bagian,
                allowed_mentions=_TANPA_MENTION
            )

    except discord.Forbidden:

        await message.channel.send(
            f"❌ Discord menolak pengiriman ke **#{channel.name}**. "
            "Cek izin bot di channel itu.",
            allowed_mentions=_TANPA_MENTION
        )

        return True

    except discord.HTTPException as error:

        print(f"[CHANNEL] Gagal kirim ke #{channel.name}: {error}")

        await message.channel.send(
            "❌ Terjadi masalah saat mengirim pesan ke channel.",
            allowed_mentions=_TANPA_MENTION
        )

        return True

    print(
        f"[CHANNEL] KIRIM: {message.author} -> #{channel.name} "
        f"({len(isi)} karakter)"
    )

    # Kalau perintahnya diketik di channel tujuan itu sendiri, pesannya
    # sudah kelihatan di sana, jadi tidak perlu konfirmasi dobel.
    if channel.id != message.channel.id:

        cara = (
            "isinya dibuat AI" if dari_ai
            else "dikirim apa adanya"
        )

        await message.channel.send(
            f"✅ Teks sudah dikirim ke **#{channel.name}** ({cara}).",
            allowed_mentions=_TANPA_MENTION
        )

    return True


# ==========================================
# PERINTAH: HAPUS CHAT MEMBER
# ==========================================

async def _perintah_hapus(message, teks, tokens):

    guild = message.guild
    kata = [t[0] for t in tokens]
    kecil = [_bersih_kata(k) for k in kata]

    # Hanya perintah hapus PESAN. "#hapus file ..." dll tetap
    # diproses seperti biasa.
    if not (set(kecil) & KATA_BENDA_PESAN):
        return False

    # ======================================
    # CHANNEL (kalau tidak disebut = channel ini)
    # ======================================

    mulai, akhir, hasil, gagal = _cari_channel_setelah_preposisi(
        guild, kata, PREPOSISI_HAPUS
    )

    if gagal and mulai is None:

        await message.channel.send(
            "❌ Channel itu tidak ketemu. Beberapa channel yang ada:\n"
            f"{_teks_daftar_channel(guild)}",
            allowed_mentions=_TANPA_MENTION
        )

        return True

    channel = message.channel

    if mulai is not None:

        channel, kandidat = _pilih_channel(hasil)

        if channel is None:

            daftar = "\n".join(f"- #{c.name}" for c in kandidat)

            await message.channel.send(
                "Maksud kamu channel yang mana?\n"
                f"{daftar}",
                allowed_mentions=_TANPA_MENTION
            )

            return True

        kata_sisa = kata[:mulai] + kata[akhir:]

    else:

        kata_sisa = list(kata)

    # ======================================
    # JUMLAH
    # ======================================

    if {_bersih_kata(k) for k in kata_sisa} & KATA_SEMUA:

        await message.channel.send(
            "❌ Saya tidak menghapus \"semua\" sekaligus. Sebutkan "
            f"jumlahnya (maksimal {BATAS_HAPUS_MAKS}), contoh: "
            "`#hapus 10 chat @anis`.",
            allowed_mentions=_TANPA_MENTION
        )

        return True

    jumlah = 1

    for k in kata_sisa:

        angka = k.strip(",.!?")

        if re.fullmatch(r"\d{1,4}", angka):

            jumlah = int(angka)
            break

    if jumlah < 1:

        await message.channel.send(
            "❌ Jumlah pesan yang dihapus minimal 1.",
            allowed_mentions=_TANPA_MENTION
        )

        return True

    if jumlah > BATAS_HAPUS_MAKS:

        await message.channel.send(
            f"❌ Maksimal {BATAS_HAPUS_MAKS} pesan sekali perintah. "
            f"Kamu minta {jumlah}.",
            allowed_mentions=_TANPA_MENTION
        )

        return True

    # ======================================
    # TARGET MEMBER
    # ======================================

    target = None

    for m in message.mentions:

        if m.id == message.guild.me.id:
            continue

        target = (
            m if isinstance(m, discord.Member)
            else guild.get_member(m.id)
        )

        break

    if target is None:

        nama_kata = []

        for k in kata_sisa:

            b = _bersih_kata(k)

            if (
                not b
                or b in KATA_BUANG_NAMA
                or re.fullmatch(r"\d{1,4}", k.strip(",.!?"))
                or re.fullmatch(r"<@!?\d+>", k)
            ):
                continue

            nama_kata.append(k.strip(",.!?"))

        nama = " ".join(nama_kata)

        if not nama:

            await message.channel.send(
                "Hapus chat siapa? Contoh:\n"
                "`#hapus chat @anis yang terbaru`\n"
                "`#hapus 5 chat anis di chat-public`",
                allowed_mentions=_TANPA_MENTION
            )

            return True

        cocok = await cari_member(guild, nama)

        if not cocok:

            await message.channel.send(
                f"❌ Tidak ada member yang cocok dengan **{nama}**.",
                allowed_mentions=_TANPA_MENTION
            )

            return True

        skor_atas = cocok[0][0]
        unik = len(cocok) == 1 or cocok[0][0] > cocok[1][0]

        if not unik or skor_atas < AMBANG_MEMBER:

            daftar = "\n".join(
                f"- {m.display_name} (`{m.name}`)"
                for _, m in cocok[:5]
            )

            await message.channel.send(
                "Belum yakin member yang mana. Pakai @mention supaya "
                "pasti:\n"
                f"{daftar}",
                allowed_mentions=_TANPA_MENTION
            )

            return True

        target = cocok[0][1]

    # ======================================
    # CEK IZIN BOT DI CHANNEL ITU
    # ======================================

    kurang = _izin_kurang(
        channel,
        guild.me,
        ("view_channel", "read_message_history", "manage_messages")
    )

    if kurang:

        await message.channel.send(
            f"❌ Saya tidak bisa menghapus pesan di **#{channel.name}**. "
            f"Izin yang kurang: {', '.join(kurang)}.",
            allowed_mentions=_TANPA_MENTION
        )

        return True

    # ======================================
    # KUMPULKAN PESAN TARGET (TERBARU DULU)
    # ======================================

    kumpul = []

    try:

        async for m in channel.history(limit=BATAS_CARI_RIWAYAT):

            if m.id == message.id:
                continue

            if m.author.id == target.id:

                kumpul.append(m)

                if len(kumpul) >= jumlah:
                    break

    except discord.Forbidden:

        await message.channel.send(
            f"❌ Saya tidak boleh membaca riwayat **#{channel.name}**.",
            allowed_mentions=_TANPA_MENTION
        )

        return True

    if not kumpul:

        await message.channel.send(
            f"Tidak ada pesan dari **{target.display_name}** di "
            f"**#{channel.name}** dalam {BATAS_CARI_RIWAYAT} pesan "
            "terakhir.",
            allowed_mentions=_TANPA_MENTION
        )

        return True

    # ======================================
    # HAPUS
    # ======================================
    #
    # Pesan yang umurnya kurang dari ~2 minggu dihapus sekaligus
    # (cepat); yang lebih lama harus satu per satu (aturan Discord).

    batas_lama = datetime.now(timezone.utc) - timedelta(days=13)

    baru = [m for m in kumpul if m.created_at > batas_lama]
    lama = [m for m in kumpul if m.created_at <= batas_lama]

    alasan = f"Dihapus atas perintah Bos Algi ({message.author})"

    try:

        if baru:
            await channel.delete_messages(baru, reason=alasan)

        for m in lama:

            await m.delete()
            await asyncio.sleep(0.5)

    except discord.Forbidden:

        await message.channel.send(
            f"❌ Discord menolak penghapusan di **#{channel.name}**. "
            "Cek izin **Manage Messages** bot di channel itu.",
            allowed_mentions=_TANPA_MENTION
        )

        return True

    except discord.HTTPException as error:

        print(f"[CHANNEL] Gagal hapus pesan: {error}")

        await message.channel.send(
            "❌ Terjadi masalah saat menghapus pesan. Sebagian "
            "mungkin belum terhapus.",
            allowed_mentions=_TANPA_MENTION
        )

        return True

    print(
        f"[CHANNEL] HAPUS: {message.author} -> {len(kumpul)} pesan "
        f"{target} di #{channel.name}"
    )

    await message.channel.send(
        f"✅ {len(kumpul)} pesan dari **{target.display_name}** di "
        f"**#{channel.name}** sudah dihapus.",
        allowed_mentions=_TANPA_MENTION
    )

    return True


async def _perintah_posting_python_tools(message, pecah_pesan):

    channel = message.guild.get_channel(CHANNEL_PYTHON_TOOLS_ID)

    if channel is None:
        await message.channel.send(
            "❌ Channel Python Tools tidak ditemukan di server ini. "
            "Pastikan ID channel dan servernya benar.",
            allowed_mentions=_TANPA_MENTION
        )
        return True

    kurang = _izin_kurang(
        channel, message.guild.me, ("view_channel", "send_messages")
    )

    if kurang:
        await message.channel.send(
            "❌ Saya tidak bisa mengirim ke **#Python Tools**. "
            f"Izin yang kurang: {', '.join(kurang)}.",
            allowed_mentions=_TANPA_MENTION
        )
        return True

    try:
        isi = FILE_PYTHON_TOOLS.read_text(encoding="utf-8")
    except OSError as error:
        print(f"[CHANNEL] Gagal membaca {FILE_PYTHON_TOOLS}: {error}")
        await message.channel.send(
            "❌ File materi Python tidak bisa dibaca. "
            "Pastikan `data/python_tools.txt` tersedia.",
            allowed_mentions=_TANPA_MENTION
        )
        return True

    if not isi.strip():
        await message.channel.send(
            "❌ File materi Python kosong; tidak ada yang dikirim.",
            allowed_mentions=_TANPA_MENTION
        )
        return True

    bagian = pecah_pesan(isi)
    terkirim = 0

    try:
        for teks in bagian:
            await channel.send(teks, allowed_mentions=_TANPA_MENTION)
            terkirim += 1
    except discord.Forbidden:
        print(
            f"[CHANNEL] Discord menolak posting Python Tools "
            f"setelah {terkirim}/{len(bagian)} bagian."
        )
        await message.channel.send(
            "❌ Discord menolak pengiriman ke **#Python Tools**. "
            f"Sudah terkirim {terkirim} dari {len(bagian)} bagian; "
            "cek izin bot di channel itu.",
            allowed_mentions=_TANPA_MENTION
        )
        return True
    except discord.HTTPException as error:
        print(
            f"[CHANNEL] Gagal posting Python Tools pada bagian "
            f"{terkirim + 1}/{len(bagian)}: {error}"
        )
        await message.channel.send(
            "❌ Terjadi masalah saat mengirim materi ke **#Python Tools**. "
            f"Sudah terkirim {terkirim} dari {len(bagian)} bagian.",
            allowed_mentions=_TANPA_MENTION
        )
        return True

    print(
        f"[CHANNEL] POST PYTHON TOOLS: {message.author} -> "
        f"#{channel.name} ({len(isi)} karakter, {terkirim} bagian)"
    )

    if channel.id != message.channel.id:
        await message.channel.send(
            f"✅ Materi Python sudah dikirim ke **#{channel.name}** "
            f"dalam {terkirim} bagian.",
            allowed_mentions=_TANPA_MENTION
        )

    return True


# ==========================================
# PINTU UTAMA (DIPANGGIL DARI main.py)
# ==========================================

async def proses_perintah_channel(message, pecah_pesan):

    # Return True kalau pesan ini perintah channel dan sudah
    # ditangani (main.py tinggal `return`). Return False kalau
    # bukan, supaya diproses seperti biasa.

    if not message.guild:
        return False

    discord_id = str(message.author.id)

    if not is_bos_algi(discord_id):
        return False

    user = get_user_by_discord_id(discord_id)

    if not user or user["verified"] != 1:
        return False

    teks = message.content.strip()

    if not teks.startswith("#"):
        return False

    if teks.casefold() == "#posting-python-tools":
        return await _perintah_posting_python_tools(message, pecah_pesan)

    teks = _ganti_mention_channel(teks[1:].strip(), message.guild)

    tokens = [(m.group(), m.start()) for m in re.finditer(r"\S+", teks)]

    while tokens and _bersih_kata(tokens[0][0]) in KATA_PENGISI:
        tokens.pop(0)

    if not tokens:
        return False

    verba = _bersih_kata(tokens[0][0])
    sisa = tokens[1:]

    try:

        if verba in VERBA_HAPUS:
            return await _perintah_hapus(message, teks, sisa)

        if verba in VERBA_KIRIM:
            return await _perintah_kirim(
                message, teks, sisa, verba, pecah_pesan
            )

    except Exception as error:

        # Jaring pengaman: error tak terduga tidak boleh membuat
        # bot diam tanpa kabar.
        print(f"[CHANNEL] Error tak terduga: {error!r}")

        await message.channel.send(
            "❌ Terjadi error saat menjalankan perintah channel. "
            "Cek log di terminal.",
            allowed_mentions=_TANPA_MENTION
        )

        return True

    return False