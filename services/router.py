import os
import re
from datetime import datetime

from services.gemini_client import ask_gemini
from services.groq_client import ask_groq, client as _groq_client, GROQ_MODEL
from services.kamus import perluas_singkatan
from services.math_format import formatkan_matematika
from services.owner_profile import sensor_rahasia
from services.sumber import hapus_blok_sumber, user_minta_sumber
from services.waktu import BULAN, HARI, WIB


URL_PATTERN = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)

# =========================================================
# MODEL UNTUK CLASSIFIER
# =========================================================
#
# Default-nya sama dengan GROQ_MODEL (supaya tidak ada yang
# berubah kalau .env tidak diisi). Kalau mau, isi
# GROQ_ROUTER_MODEL di .env dengan model Groq non-reasoning
# yang kecil/cepat khusus untuk memilih jalur.

GROQ_ROUTER_MODEL = os.getenv("GROQ_ROUTER_MODEL", GROQ_MODEL)

# =========================================================
# FAST PATH (DETERMINISTIC ROUTING TANPA CLASSIFIER)
# =========================================================
#
# Fast path HANYA untuk dua hal yang pasti aman ke Groq:
#   1. sapaan / tes bot
#   2. matematika sederhana ("2+2")
#
# CATATAN PERUBAHAN: dulu ada aturan "pesan <= 6 kata -> Groq".
# Aturan itu dihapus karena pesan pendek seperti
# "harga emas", "skor timnas", atau "siapa pelatih timnas"
# justru PALING sering butuh data terkini, tapi dulu langsung
# dilempar ke Groq tanpa dicek sama sekali.

FAST_PATH_SAPAAN = (
    "halo", "hallo", "helo", "hai", "hey", "hei", "hi", "yo",
    "pagi", "selamat pagi", "siang", "selamat siang",
    "sore", "selamat sore", "malam", "selamat malam",
    "apa kabar", "gimana kabar", "kabar baik", "p", "ping",
    "siapa kamu", "siapa kau", "siapa lo", "kamu siapa",
    "elu siapa", "nama kamu siapa", "kamu bot apa",
    "test", "tes", "cek", "cek bot", "woy", "woi",
)

FAST_PATH_MATEMATIKA_PATTERN = re.compile(
    r"^-?\d+(\.\d+)?\s*[\+\-\*/xX]\s*-?\d+(\.\d+)?\s*=?\??$"
)

# =========================================================
# ROUTER ALGI ASISTEN
# =========================================================
#
# Ada 3 jalur utama:
#
# GROQ
#   - obrolan umum
#   - terjemahan
#   - matematika teks
#   - fisika/konsep umum
#   - pengetahuan umum yang TIDAK berubah (sejarah, sains, definisi)
#   - logika dan tugas menulis
#
# GEMINI
#   - coding/programming
#   - teknologi/AI (konsep)
#   - analisis gambar/visual
#
# GEMINI_SEARCH
#   - berita/current events
#   - harga/kurs/saham, cuaca, jadwal/hasil pertandingan
#   - status jabatan SAAT INI, rilis/versi terbaru
#   - fakta yang berlaku pada tahun terkini
#   - URL/link dan permintaan eksplisit "cari di web"
#
# URUTAN KEPUTUSAN (berhenti di aturan pertama yang cocok):
#   1. URL                                  -> GEMINI_SEARCH
#   2. minta cari web eksplisit             -> GEMINI_SEARCH
#   3. tanya mesin/model bot ini            -> GROQ
#   4. tanya data bot sendiri (memory dll)  -> GROQ
#   5. kata "token" (4 arti, lihat bawah)   -> sesuai arti
#   6. fakta pasti berubah (pejabat, rilis, -> GEMINI_SEARCH
#      tahun terkini, model AI berversi)
#   7. coding/AI/visual                     -> GEMINI
#   8. topik yang selalu berubah (harga,    -> GEMINI_SEARCH
#      cuaca, skor, berita)
#   9. kata waktu lemah + pertanyaan        -> GEMINI_SEARCH
#  10. sapaan / matematika / pengetahuan    -> GROQ (tanpa classifier)
#      umum yang stabil
# 10b. balasan sangat singkat ("semua",    -> ikut jalur pesan user
#      "iya") atas pertanyaan terakhir bot    sebelumnya
#  11. classifier AI
#  12. classifier gagal -> tebakan lokal (BUKAN lagi otomatis search)
#
# PENTING:
# 1. Gemini Search TIDAK BOLEH fallback ke Groq untuk fakta
#    terkini. Fallback-nya ada di gemini_client (DDGS).
# 2. Aturan 7 sebelum aturan 8: pertanyaan coding yang kebetulan
#    memuat kata "harga"/"cuaca"/"berita" (mis. "bikin app cuaca
#    pakai React") tetap ke Gemini. Tapi aturan 6 (versi terbaru,
#    pejabat) menang atas coding, sesuai PROMPT_ROUTER aturan 4.
# =========================================================


# ---------------------------------------------------------
# KATA KUNCI CODING / AI / VISUAL  -> GEMINI
# ---------------------------------------------------------
#
# Perubahan: kata "api" (bahasa Indonesia: api yang membakar)
# dan "program"/"kode" yang terlalu umum tidak lagi dicocokkan
# mentah-mentah. "api" sekarang hanya cocok bila berdampingan
# dengan kata teknis (lihat POLA_API), dan frasa non-teknis
# seperti "kode pos" / "program studi" dibuang dulu
# (lihat POLA_BUKAN_TEKNIS).

KATA_KUNCI_GEMINI = (
    # pemrograman
    "coding",
    "kode",
    "source code",
    "programming",
    "pemrograman",
    "programmer",
    "program",
    "python",
    "javascript",
    "typescript",
    "react",
    "discord.py",
    "node.js",
    "nodejs",
    "vite",
    "flask",
    "django",
    "fastapi",
    "debug",
    "debugging",
    "bug",
    "error code",
    "stack trace",
    "traceback",
    "syntax error",
    "runtime error",
    "software",
    "framework",
    "library",
    "database",
    "sqlite",
    "mysql",
    "postgresql",
    "rest api",
    "api key",
    "apikey",
    "endpoint",
    "webhook",
    "json",
    "html",
    "css",
    "sql",
    "git",
    "github",
    "npm",
    "docker",
    "regex",
    "algoritma",
    "script",
    # AI / teknologi
    "ai",
    "artificial intelligence",
    "kecerdasan buatan",
    "machine learning",
    "deep learning",
    "gemini",
    "groq",
    "llm",
    "model ai",
    "chatgpt",
    "openai",
    "claude",
    "prompt",
    "tokenizer",
    "context window",
    "fine-tuning",
    "embedding",
    # visual / multimodal
    "gambar ini",
    "foto ini",
    "gambar tersebut",
    "lihat gambar",
    "analisis gambar",
    "analisis foto",
    "diagram ini",
    "grafik ini",
    "soal pada gambar",
    "soal dari gambar",
    "kerjakan soal ini",
)


def _buat_pola_kata(daftar):

    # ==========================================
    # BUAT REGEX DARI DAFTAR KATA KUNCI
    # ==========================================
    #
    # Kata harus berdiri utuh (batas kata), supaya "ai" tidak
    # cocok di dalam "sampai"/"pantai". Akhiran "nya/lah/kah"
    # tetap boleh ("kodenya", "errornya").

    bagian = [
        re.escape(kata)
        for kata in sorted(daftar, key=len, reverse=True)
    ]

    return re.compile(
        r"(?<!\w)(?P<kata>" + "|".join(bagian) + r")(?:nya|lah|kah)?(?!\w)",
        re.IGNORECASE
    )


POLA_GEMINI = _buat_pola_kata(KATA_KUNCI_GEMINI)

# "api" hanya dianggap teknis kalau berdampingan dengan kata teknis.
POLA_API = re.compile(
    r"\bapi\s+(?:key|gemini|groq|openai|discord|google|rest|endpoint)\b"
    r"|\b(?:rest|web|discord|google|openai|groq|gemini)\s+api\b",
    re.IGNORECASE
)

# Frasa yang MENGANDUNG kata teknis tapi artinya bukan teknis.
POLA_BUKAN_TEKNIS = re.compile(
    r"\bkode\s+(?:pos|area|telepon|telp|bank|booking|referral|referal|"
    r"promo|voucher|etik|warna|negara|bahasa|surat|wilayah|unik|otp|"
    r"verifikasi|plat|angka|kamar|pin|bayar|pembayaran|iklan|undian)\b"
    r"|\bprogram\s+(?:studi|kerja|pemerintah|beasiswa|magang|diet|"
    r"latihan|acara|televisi|tv|kuliah|s1|s2|d3|sarjana|doktor|bantuan|"
    r"sosial|makan|prioritas|unggulan|loyalitas|reguler)\b"
    r"|\b(?:zodiak|zodiac|horoskop|ramalan)\b[^.\n]{0,20}\bgemini\b"
    r"|\bgemini\b[^.\n]{0,20}\b(?:zodiak|zodiac|horoskop)\b",
    re.IGNORECASE
)


# ---------------------------------------------------------
# PERMINTAAN EKSPLISIT CARI DI WEB  -> GEMINI_SEARCH
# ---------------------------------------------------------
#
# Contoh yang cocok:
#   "cari informasi tentang timnas"
#   "coba cari ... melalui website"
#   "googling dong soal ..."
# Sengaja TIDAK memasukkan "di website" saja, karena itu sering
# muncul di pertanyaan coding ("bikin tombol di website").

POLA_PERMINTAAN_WEB = (
    re.compile(
        r"\bcari(?:kan|in)?\s+"
        r"(?:info|informasi|berita|data|kabar|tahu|fakta|detail)\b",
        re.IGNORECASE
    ),
    re.compile(
        r"\bcari(?:kan|in)?\b[^.\n]{0,60}?\b"
        r"(?:di|dari|pakai|pake|lewat|melalui|via)\s+"
        r"(?:website|web|situs|internet|google)\b",
        re.IGNORECASE
    ),
    re.compile(
        r"\b(?:melalui|lewat|via)\s+"
        r"(?:website|web|situs|internet|google)\b",
        re.IGNORECASE
    ),
    re.compile(
        r"\b(?:googling|browsing|search|searching|telusuri)\b",
        re.IGNORECASE
    ),
    re.compile(
        r"\bcek\s+(?:di\s+)?(?:website|web|situs|internet|google)\b",
        re.IGNORECASE
    ),
    re.compile(
        r"\b(?:sumber|referensi)\s+(?:web|internet|resmi|terpercaya)\b",
        re.IGNORECASE
    ),
    re.compile(
        r"\b(?:website|situs)\s+resmi\b",
        re.IGNORECASE
    ),
)


# ---------------------------------------------------------
# DATA BOT SENDIRI  -> GROQ (tanpa search)
# ---------------------------------------------------------
#
# Pertanyaan yang jawabannya ADA DI DATA BOT SENDIRI, bukan di internet:
#   - memory/catatan yang user simpan lewat #ingat
#   - profil Bos dan profil bot (profil_bos.py, owner_profile.py,
#     profil_bot.py)
# Kalau dipaksa search, jawabannya malah dibumbui hasil web yang
# tidak relevan ("Sumber (pencarian cadangan)").

POLA_DATA_INTERNAL = (
    # data yang disimpan user
    re.compile(
        r"\b(?:tersimpan|tersimpen|disimpan|disimpen|simpenan|simpanan)\b",
        re.IGNORECASE
    ),
    re.compile(
        r"\b(?:di|dari)\s+(?:memori|memory|ingatan)\b",
        re.IGNORECASE
    ),
    re.compile(
        r"\b(?:memori|memory|ingatan)\s+(?:gue|gua|aku|saya|lo|lu|kamu|kau)\b",
        re.IGNORECASE
    ),
    re.compile(
        r"\byang\s+(?:gue|gua|aku|saya|lo|lu|kamu|kau)\s+"
        r"(?:simpan|simpen|ingat)\b",
        re.IGNORECASE
    ),
    # profil / kontak Bos dan bot. Kata "bot" HANYA boleh setelah
    # profil/kontak ("profil bot"), supaya pertanyaan coding seperti
    # "cara bikin discord bot" tidak ikut tertangkap.
    re.compile(
        r"\b(?:profil|profile|kontak|sosmed|sosial media)\s+"
        r"(?:bos|bos algi|algi|bot|algi asisten)\b",
        re.IGNORECASE
    ),
    re.compile(
        r"\b(?:instagram|whatsapp|discord|website|web|link)\s+"
        r"(?:bos|bos algi|algi asisten)\b",
        re.IGNORECASE
    ),
    re.compile(
        r"\b(?:website|web|link)\s+bot\s+(?:ini|kamu|lo|lu)\b",
        re.IGNORECASE
    ),
    # pembuat / pemilik bot ini
    re.compile(
        r"\bsiapa\s+(?:yang\s+)?(?:buat|bikin|membuat|menciptakan)\s+"
        r"(?:kamu|lo|lu|kau|bot\s+ini|algi\s+asisten)\b",
        re.IGNORECASE
    ),
    re.compile(
        r"\b(?:pembuat|pemilik|pencipta|developer|engineer)\s+"
        r"(?:kamu|lo|lu|kau|bot\s+ini|algi\s+asisten)\b",
        re.IGNORECASE
    ),
    # pertanyaan tentang bot ini sendiri
    re.compile(
        r"\b(?:jelaskan|jelasin|ceritakan|ceritain|perkenalkan|"
        r"perkenalin|kenalkan|kenalin|deskripsikan|apa\s+itu|siapa|"
        r"tentang|soal|mengenai)\s+"
        r"(?:tentang\s+|soal\s+|mengenai\s+)?"
        r"(?:bot\s+)?(?:algi\s+asisten|bot\s+ini)\b",
        re.IGNORECASE
    ),
    re.compile(
        r"\b(?:fitur|fungsi|kemampuan|cara\s+(?:pakai|pake|menggunakan))\s+"
        r"(?:bot\s+)?(?:algi\s+asisten|bot\s+ini)\b",
        re.IGNORECASE
    ),
)

# Pertanyaan tentang MESIN/MODEL yang dipakai bot ini
# ("llm yang dipakai ALGI ASISTEN apa?", "kamu pakai model apa?").
# Dicek TERPISAH dan lebih dulu dari kata kunci coding/AI, karena
# kata "llm"/"model" otomatis dianggap urusan Gemini. Padahal
# jawabannya ada di konfigurasi bot sendiri, bukan di internet.
POLA_TANYA_MESIN_BOT = (
    re.compile(
        r"\b(?:model|llm|mesin|engine|otak)\b[^.\n]{0,30}"
        r"\b(?:kamu|lo|lu|kau|bot\s+ini|algi\s+asisten)\b",
        re.IGNORECASE
    ),
    re.compile(
        r"\b(?:kamu|lo|lu|kau|bot\s+ini|algi\s+asisten)\b[^.\n]{0,20}"
        r"\b(?:pakai|pake|menggunakan|ditenagai)\b[^.\n]{0,15}"
        r"\b(?:model|llm|ai|mesin|engine)\b",
        re.IGNORECASE
    ),
)


# ---------------------------------------------------------
# KATA "TOKEN"  (4 ARTI BERBEDA)
# ---------------------------------------------------------
#
# Kata "token" dulu tidak ditangani sama sekali, jadi nasibnya
# tergantung classifier. Padahal artinya bisa:
#   1. token listrik PLN      -> pengetahuan umum (tarif = search)
#   2. token kripto           -> konsep = GROQ (harga = search)
#   3. token autentikasi bot/API (Discord, JWT, dll) -> GEMINI
#   4. token LLM (batas/biaya/hitungan token)        -> GEMINI
#      (batas/harga model TERTENTU = search, karena sering berubah)

POLA_TOKEN = re.compile(r"(?<![A-Za-z])token(?:s|nya)?(?![A-Za-z])", re.IGNORECASE)

POLA_TOKEN_LISTRIK = re.compile(
    r"\b(?:listrik|pln|prabayar|kwh|meteran|pulsa\s+listrik)\b",
    re.IGNORECASE
)

POLA_TOKEN_KRIPTO = re.compile(
    r"\b(?:kripto|crypto|airdrop|nft|coin|koin|blockchain|erc-?20|"
    r"solana|ethereum|bitcoin|binance|wallet|web3|defi|presale|"
    r"memecoin|altcoin)\b",
    re.IGNORECASE
)

POLA_TOKEN_DEV = re.compile(
    r"\b(?:bot|discord|api|jwt|oauth|bearer|refresh|access|auth|csrf|"
    r"github|telegram)\s+token\b"
    r"|\btoken\s+(?:bot|discord|api|jwt|oauth|bearer|refresh|akses|"
    r"access|autentikasi|auth|login|github|telegram)\b"
    r"|\.env\b|\bdotenv\b",
    re.IGNORECASE
)

POLA_TOKEN_AI = re.compile(
    r"\b(?:llm|ai|gpt|chatgpt|gemini|groq|claude|openai|llama|mistral|"
    r"deepseek|qwen|gemma|prompt|konteks|context|window|tokenizer|"
    r"tokenisasi|model|api|inference|embedding|kata|karakter|input|"
    r"output|batas|limit|kuota)\b",
    re.IGNORECASE
)

POLA_NAMA_MODEL_AI = re.compile(
    r"\b(?:gemini|gpt|chatgpt|claude|groq|openai|llama|mistral|deepseek|"
    r"qwen|gemma|grok|flash|gpt-oss)\b",
    re.IGNORECASE
)

# Kata yang menandakan fakta bisa berubah (harga, tarif, kuota).
POLA_WAKTU_HARGA = re.compile(
    r"\b(?:harga|tarif|biaya|berapa|terbaru|terkini|hari\s+ini|sekarang|"
    r"saat\s+ini|naik|turun|promo|diskon|listing|presale|airdrop|kurs)\b"
    r"|(?<!\d)20[2-4]\d(?!\d)",
    re.IGNORECASE
)

POLA_WAKTU_AI = re.compile(
    r"\b(?:harga|biaya|tarif|gratis|free\s+tier|kuota|limit|batas|"
    r"maksimal|maksimum|rate\s+limit|pricing|terbaru|saat\s+ini|"
    r"sekarang)\b",
    re.IGNORECASE
)


# ---------------------------------------------------------
# FAKTA YANG PASTI BERUBAH  -> GEMINI_SEARCH (menang atas coding)
# ---------------------------------------------------------

# Pemegang jabatan SAAT INI ("siapa presiden ...", "siapa CEO ...").
POLA_PEJABAT = (
    re.compile(
        r"\bsiapa\b[^.\n?]{0,30}?\b(?:presiden|wakil\s+presiden|wapres|"
        r"menteri|gubernur|wali\s?kota|bupati|ketua|ceo|rektor|dekan|"
        r"kapolri|panglima|pelatih|kapten|juara|pemenang|direktur|dirut)\b",
        re.IGNORECASE
    ),
    re.compile(
        r"\b(?:masih|sudah\s+tidak|tidak\s+lagi)\s+"
        r"(?:menjabat|menjadi|jadi)\b",
        re.IGNORECASE
    ),
    re.compile(
        r"\b(?:menjabat|jabatan)\s+(?:sekarang|saat\s+ini|terbaru)\b",
        re.IGNORECASE
    ),
)

# Tanda bahwa pertanyaannya sejarah, bukan jabatan sekarang
# ("siapa presiden pertama", "presiden ke-3", "zaman dulu").
POLA_HISTORIS = re.compile(
    r"\b(?:pertama|kedua|ketiga|keempat|kelima|dulu|zaman|sejarah)\b"
    r"|\bke-?\s?\d+\b"
    r"|\btahun\s+1\d{3}\b",
    re.IGNORECASE
)

# Rilis / versi terbaru.
POLA_RILIS = (
    re.compile(
        r"\bkapan\s+(?:\w+\s+){0,3}?"
        r"(?:rilis|release|dirilis|launching|diluncurkan|tayang)\b",
        re.IGNORECASE
    ),
    re.compile(
        r"\b(?:sudah\s+rilis|tanggal\s+rilis|jadwal\s+rilis|rilis\s+terbaru|"
        r"versi\s+terbaru|update\s+terbaru|release\s+terbaru|"
        r"versi\s+(?:stabil|terakhir|paling\s+baru)|latest\s+version)\b",
        re.IGNORECASE
    ),
)

# Topik fakta yang berlaku pada tahun tertentu
# ("kapan lebaran 2027", "jadwal snbt 2027", "siapa juara 2026").
POLA_TOPIK_BERTAHUN = re.compile(
    r"\b(?:siapa|kapan|jadwal|hasil|daftar|ranking|peringkat|juara|"
    r"pemenang|pemilu|pilkada|ump|umr|ukt|libur|cuti|lebaran|"
    r"idul\s+fitri|idul\s+adha|natal|snbp|snbt|utbk|ppdb|pmb|cpns|bpjs|"
    r"pajak|pendaftaran|beasiswa|tanggal\s+berapa|hari\s+apa)\b",
    re.IGNORECASE
)

POLA_TAHUN = re.compile(r"(?<!\d)(20[2-4]\d)(?!\d)")

# Model AI berversi ("gemini 3.5", "gpt-5", "claude 4.5", "llama 4").
POLA_MODEL_AI_VERSI = re.compile(
    r"\b(?:gpt|chatgpt|gemini|claude|llama|mistral|deepseek|qwen|grok|"
    r"gemma|kimi|sonnet|opus|haiku)[\s-]*v?\d",
    re.IGNORECASE
)

POLA_MODEL_AI_FAKTA = re.compile(
    r"\b(?:apa\s+itu|itu\s+apa|siapa|berapa|fitur|spesifikasi|harga|biaya|"
    r"kelebihan|kekurangan|benchmark|bandingkan|perbandingan|vs|versus|"
    r"lebih\s+(?:bagus|baik|pintar|murah)|rilis|dirilis|batas|limit|"
    r"kuota|gratis|knowledge\s+cutoff|cutoff)\b",
    re.IGNORECASE
)

# Kalau pertanyaannya soal CARA PAKAI di kode, itu urusan coding.
POLA_CODING_AKSI = re.compile(
    r"\b(?:cara\s+(?:pakai|pake|menggunakan|install|memakai|integrasi)|"
    r"kode|code|python|javascript|error|install|import|script|api\s+key|"
    r"sdk|library|debug|bug)\b",
    re.IGNORECASE
)


# ---------------------------------------------------------
# TOPIK YANG SELALU BERUBAH  -> GEMINI_SEARCH (kalah dari coding)
# ---------------------------------------------------------

_KOMODITAS = (
    r"(?:emas|antam|perak|bitcoin|btc|ethereum|eth|kripto|crypto|dolar|"
    r"dollar|usd|euro|yen|ringgit|bensin|bbm|pertalite|pertamax|dexlite|"
    r"solar|minyak|beras|cabai|cabe|telur|gula|bawang|tiket|iphone|"
    r"samsung|laptop|hp|mobil|motor|listrik|saham)"
)

POLA_HARGA_PASAR = (
    re.compile(
        r"\b(?:harga|tarif|biaya)\s+(?:\w+\s+){0,2}?" + _KOMODITAS + r"\b",
        re.IGNORECASE
    ),
    re.compile(
        r"\b(?:kurs|nilai\s+tukar|ihsg|harga\s+saham)\b",
        re.IGNORECASE
    ),
    re.compile(
        r"\b(?:bitcoin|btc|ethereum|eth|ihsg|emas|dolar|dollar|usd)\b"
        r"[^.\n]{0,30}\b(?:berapa|naik|turun|tembus|anjlok|jatuh|melonjak|"
        r"hari\s+ini|sekarang|saat\s+ini|terkini)\b",
        re.IGNORECASE
    ),
)

# Soal hitungan sekolah ("harga barang 100000 diskon 20% berapa")
# TIDAK boleh dianggap tanya harga pasar.
POLA_SOAL_HITUNG = re.compile(
    r"%|\b(?:diskon|untung|rugi|persen|bunga|cicil\w*|laba|modal|soal)\b",
    re.IGNORECASE
)

POLA_CUACA = re.compile(r"\bcuaca\b", re.IGNORECASE)

POLA_DEFINISI = re.compile(
    r"\b(?:apa\s+itu|pengertian|definisi|perbedaan|jelaskan|iklim|"
    r"faktor|jenis|penyebab)\b",
    re.IGNORECASE
)

POLA_BENCANA_TERKINI = re.compile(
    r"\b(?:bmkg|gempa|banjir|erupsi)\b[^.\n]{0,25}"
    r"\b(?:hari\s+ini|terkini|barusan|tadi|baru|sekarang|dimana|di\s+mana)\b",
    re.IGNORECASE
)

POLA_OLAHRAGA = (
    re.compile(
        r"\bklasemen\b|\bhasil\s+(?:pertandingan|laga|liga)\b"
        r"|\bskor\b[^.\n]{0,25}\b(?:vs|lawan|melawan|pertandingan|laga|"
        r"liga|timnas)\b",
        re.IGNORECASE
    ),
    re.compile(
        r"\bjadwal\s+(?:pertandingan|laga|liga|bola|timnas|piala|motogp|f1|"
        r"bioskop|film|kereta|pesawat|penerbangan|sholat|salat|imsak)\b",
        re.IGNORECASE
    ),
)

POLA_BERITA = (
    re.compile(r"\bberita\b", re.IGNORECASE),
    re.compile(r"\b(?:kabar|info)\s+(?:terbaru|terkini)\b", re.IGNORECASE),
    re.compile(
        r"\b(?:lagi|sedang)\s+(?:viral|trending|ramai)\b"
        r"|\b(?:yang|apa)\s+(?:viral|trending)\b|\bbreaking\s+news\b",
        re.IGNORECASE
    ),
)

# "buatkan berita tentang ..." / "berita acara" = tugas menulis,
# bukan mencari berita.
POLA_TULIS_BERITA = re.compile(
    r"\b(?:buat|buatkan|bikin|bikinin|tulis|tuliskan|susun|karang|"
    r"contoh|teks|format)\w*\b[^.\n]{0,20}\bberita\b"
    r"|\bberita\s+(?:acara|bohong|palsu|hoax)\b",
    re.IGNORECASE
)


# ---------------------------------------------------------
# KATA WAKTU "LEMAH"
# ---------------------------------------------------------
#
# "sekarang", "hari ini", "terbaru", dst. dulu OTOMATIS memaksa
# search, sehingga kalimat biasa seperti "gue lagi belajar python
# sekarang" atau "buatkan caption buat hari ini" ikut dilempar ke
# web. Sekarang kata-kata ini hanya memicu search kalau pesannya
# memang berupa PERTANYAAN/permintaan info dan bukan cerita pribadi.

POLA_KATA_LEMAH = re.compile(
    r"(?<!\w)(?:hari\s+ini|sekarang|saat\s+ini|terbaru|terkini|terupdate|"
    r"barusan|baru\s+saja|minggu\s+ini|bulan\s+ini|tahun\s+ini|kemarin|"
    r"semalam)(?!\w)",
    re.IGNORECASE
)

POLA_TANYA = re.compile(
    r"\?|\b(?:siapa|apa|apakah|berapa|kapan|dimana|di\s+mana|kemana|gimana|"
    r"bagaimana|kenapa|mengapa|mana|info|kabar|update|daftar|list|cek|"
    r"cari\w*|kasih\s+tau|kasi\s+tau|beri\s+tahu)\b",
    re.IGNORECASE
)

POLA_NARASI_PRIBADI = re.compile(
    r"\b(?:gue|gua|gw|aku|saya)\b",
    re.IGNORECASE
)


# ---------------------------------------------------------
# PENGETAHUAN UMUM YANG STABIL  -> GROQ (tanpa classifier)
# ---------------------------------------------------------
#
# Penjelasan konsep, definisi, terjemahan, rumus, hitungan, tugas
# menulis, dan sejarah. Dicek SETELAH semua aturan "fakta berubah"
# di atas, jadi "jelaskan ..." yang memuat tahun terkini atau
# jabatan sekarang tidak sampai ke sini.

POLA_PENGETAHUAN_STABIL = re.compile(
    r"^(?:tolong\s+|coba\s+|bisa\s+|boleh\s+)?(?:"
    r"apa\s+(?:itu|yang\s+dimaksud(?:\s+dengan)?|arti(?:nya)?|perbedaan|"
    r"bedanya|fungsi|manfaat|penyebab|tujuan)"
    r"|jelaskan|jelasin|terangkan|uraikan|definisikan|deskripsikan"
    r"|definisi|pengertian|arti"
    r"|bagaimana\s+(?:cara\s+kerja|proses|terjadinya)"
    r"|gimana\s+(?:cara\s+kerja|proses|terjadinya)"
    r"|kenapa|mengapa|rumus|sebutkan|ceritakan|sejarah|contoh"
    r"|terjemahkan|terjemahin|translate|artikan|hitung|hitungkan|"
    r"selesaikan|buatkan|tuliskan|bikinin|bikin|"
    r"siapa\s+(?:yang\s+)?(?:penemu|menemukan|pencipta|menciptakan|pendiri|"
    r"mendirikan|penulis|menulis|pelukis|pengarang)"
    r")\b",
    re.IGNORECASE
)

POLA_FAKTUAL = re.compile(
    r"\b(?:siapa|kapan|berapa|dimana|di\s+mana|apakah|apa\s+benar|"
    r"benarkah)\b",
    re.IGNORECASE
)


PROMPT_ROUTER = """
Kamu adalah ROUTER untuk ALGI ASISTEN.
Kamu TIDAK menjawab pertanyaan. Kamu hanya memilih mesin AI.

PILIH SATU LABEL SAJA:

GROQ
Untuk:
- obrolan santai dan percakapan umum
- terjemahan bahasa
- matematika berbasis teks
- fisika/konsep umum berbasis teks
- pengetahuan umum yang TIDAK berubah (sejarah, sains, geografi, definisi,
  penemu/pencipta, cara kerja sesuatu)
- tugas menulis (caption, esai, puisi, email, ringkasan)
- logika dan penalaran umum

GEMINI
Untuk:
- coding/programming/debugging
- konsep teknologi dan AI (apa itu LLM, apa itu token di LLM)
- analisis gambar/foto/diagram/grafik
- matematika yang harus membaca gambar
- tugas visual/multimodal

GEMINI_SEARCH
Untuk:
- berita atau kejadian terbaru
- informasi hari ini/sekarang/saat ini
- data yang dapat berubah dari waktu ke waktu
- harga saham, IHSG, kurs, harga produk, tarif
- cuaca
- jadwal dan hasil pertandingan
- status pejabat, jabatan, organisasi, kebijakan atau fakta politik SAAT INI
- rilis/versi terbaru, spesifikasi model/produk baru
- fakta yang berlaku pada tahun terkini (jadwal, libur, pendaftaran)
- pertanyaan yang secara eksplisit meminta pencarian internet
- URL/link yang harus dibaca atau diverifikasi

ATURAN PENTING:
1. Jika user meminta fakta yang berlaku pada tanggal/tahun tertentu,
   pastikan itu termasuk GEMINI_SEARCH jika faktanya dapat berubah.
2. Jangan menganggap fakta lama masih berlaku hanya karena nama orang,
   jabatan, organisasi, atau peristiwa yang sama pernah ada sebelumnya.
3. Jika pertanyaan meminta "masih", "sekarang", "saat ini", "per tanggal",
   "tahun 2026", atau periode waktu tertentu untuk fakta yang berubah,
   pilih GEMINI_SEARCH.
4. Coding tetap GEMINI walaupun ada kata "sekarang", kecuali user jelas
   meminta versi/fakta terbaru yang harus diverifikasi dari web.
5. Matematika teks tetap GROQ. Matematika dari gambar = GEMINI.
6. Jika ada URL = GEMINI_SEARCH.
7. Jika ragu antara GROQ dan GEMINI_SEARCH: pilih GEMINI_SEARCH HANYA
   kalau faktanya MUNGKIN BERUBAH (jabatan, harga, skor, rilis, kebijakan,
   berita). Fakta yang stabil (sejarah, sains, definisi) = GROQ.
8. Jika ragu antara GROQ dan GEMINI karena tugas teknis/AI/coding/visual,
   pilih GEMINI.
9. Kata "token" punya beberapa arti. Lihat konteksnya:
   - token listrik PLN: cara pakai/umum = GROQ, tarif/harga = GEMINI_SEARCH
   - token kripto: konsep = GROQ, harga/kabar = GEMINI_SEARCH
   - token bot/API/login: GEMINI
   - token LLM (apa itu token, cara hitung token): GEMINI
   - batas/harga token model AI tertentu (Gemini, GPT, Groq): GEMINI_SEARCH
10. Pesan cerita pribadi yang kebetulan memuat kata "sekarang" atau
    "hari ini" (mis. "gue capek hari ini") = GROQ.

CONTOH:
"siapa penemu telepon?" -> GROQ
"jelaskan proses fotosintesis" -> GROQ
"terjemahkan 'good morning' ke bahasa Jawa" -> GROQ
"cara isi token listrik" -> GROQ
"gue lagi pusing hari ini" -> GROQ
"kenapa error NoneType di python?" -> GEMINI
"apa itu token di LLM?" -> GEMINI
"berapa harga emas hari ini?" -> GEMINI_SEARCH
"siapa rektor UNIMUS sekarang?" -> GEMINI_SEARCH
"kapan lebaran 2027?" -> GEMINI_SEARCH
"harga token listrik 2026" -> GEMINI_SEARCH
"berapa batas token gratis Gemini Flash?" -> GEMINI_SEARCH

BALAS HANYA SATU LABEL:
GROQ
GEMINI
GEMINI_SEARCH
"""


# =========================================================
# HELPER TEKS
# =========================================================

# Penanda bagian tambahan yang ditempel main.py setelah teks user
# (embed/link preview, pesan yang di-forward, penanda gambar).
_PENANDA_TAMBAHAN = (
    "[EMBED / LINK PREVIEW]",
    "[PESAN YANG DI-FORWARD]",
    "[ATTACHMENT GAMBAR",
)


def _teks_utama(prompt):
    """
    Bagian yang benar-benar DIKETIK user (tanpa embed/forward/penanda
    gambar). Kata kunci di dalam isi embed berita tidak boleh
    mempengaruhi pemilihan jalur. Kalau user tidak mengetik apa-apa
    (hanya forward), pakai awal teks lengkapnya.
    """

    teks = prompt or ""

    posisi = [
        teks.find(penanda)
        for penanda in _PENANDA_TAMBAHAN
        if teks.find(penanda) != -1
    ]

    if posisi:
        teks = teks[:min(posisi)]

    teks = teks.strip()

    return teks or (prompt or "")[:500]


def _ada_url(prompt):
    return bool(URL_PATTERN.search(prompt or ""))


def _teks_lower(prompt):
    return (prompt or "").strip().lower()


def _ada_permintaan_web(teks):
    for pola in POLA_PERMINTAAN_WEB:
        if pola.search(teks):
            return True

    return False


def _tanya_data_internal(prompt):
    """
    True kalau pertanyaan menyangkut data bot sendiri (memory user,
    profil Bos, profil bot, pembuat bot), yang sudah ada di konteks AI
    dan tidak perlu dicari di web.
    """

    teks = _teks_lower(prompt)

    for pola in POLA_DATA_INTERNAL:
        if pola.search(teks):
            return True

    return False


def _tanya_mesin_bot(teks):
    """
    True kalau user bertanya model/LLM/mesin apa yang dipakai bot ini.
    """

    for pola in POLA_TANYA_MESIN_BOT:
        if pola.search(teks):
            return True

    return False


def _ada_indikasi_gemini(prompt):
    teks = POLA_BUKAN_TEKNIS.sub(" ", _teks_lower(prompt))

    return bool(POLA_GEMINI.search(teks) or POLA_API.search(teks))


def _ada_tahun_terkini(teks):
    """True kalau ada tahun >= (tahun sekarang - 1), mis. 2025/2026/2027."""

    batas = datetime.now(WIB).year - 1

    return any(int(t) >= batas for t in POLA_TAHUN.findall(teks))


def _ada_fakta_bertahun(teks):
    if not POLA_TOPIK_BERTAHUN.search(teks):
        return False

    # "daftar library python 2026" tetap urusan coding.
    if _ada_indikasi_gemini(teks):
        return False

    return _ada_tahun_terkini(teks)


def _tanya_model_ai_versi(teks):
    """
    Pertanyaan FAKTA tentang model AI berversi ("gemini 3.5 flash lite itu
    apa", "bandingkan gpt-5 dan claude 4"). Model baru tidak dikenal
    pengetahuan lama, jadi harus dicari. Pertanyaan CARA PAKAI di kode
    tetap coding.
    """

    if not POLA_MODEL_AI_VERSI.search(teks):
        return False

    if POLA_CODING_AKSI.search(teks):
        return False

    return bool(POLA_MODEL_AI_FAKTA.search(teks))


def _pengetahuan_stabil(teks):
    """
    True kalau pesan tampak seperti pertanyaan pengetahuan umum yang
    jawabannya tidak berubah (konsep, definisi, hitungan, tugas menulis,
    sejarah).
    """

    # Ada tahun terkini = kemungkinan fakta periodik, serahkan ke
    # classifier/search, jangan dipaksa ke Groq.
    if _ada_tahun_terkini(teks):
        return False

    if POLA_SOAL_HITUNG.search(teks):
        return True

    if POLA_PENGETAHUAN_STABIL.search(teks):
        return True

    # "siapa presiden pertama indonesia", "presiden ke-3": sejarah.
    if POLA_HISTORIS.search(teks):
        return True

    return False


# =========================================================
# KEPUTUSAN PER KELOMPOK ATURAN
# =========================================================

def _putuskan_token(teks):
    """
    Return (route, alasan) kalau pesan memuat kata "token" dengan arti
    yang jelas, selain itu None (serahkan ke aturan lain).
    """

    if not POLA_TOKEN.search(teks):
        return None

    if POLA_TOKEN_LISTRIK.search(teks):

        if POLA_WAKTU_HARGA.search(teks):
            return "GEMINI_SEARCH", "token listrik: tarif/harga terkini"

        return "GROQ", "token listrik: pengetahuan umum"

    if POLA_TOKEN_KRIPTO.search(teks):

        if POLA_WAKTU_HARGA.search(teks):
            return "GEMINI_SEARCH", "token kripto: harga/kabar terkini"

        return "GROQ", "token kripto: konsep"

    # Batas/harga token model AI TERTENTU = fakta yang sering berubah.
    if (
        POLA_TOKEN_AI.search(teks)
        and POLA_NAMA_MODEL_AI.search(teks)
        and POLA_WAKTU_AI.search(teks)
    ):
        return "GEMINI_SEARCH", "token LLM: batas/harga model tertentu"

    if POLA_TOKEN_DEV.search(teks):
        return "GEMINI", "token autentikasi bot/API"

    if POLA_TOKEN_AI.search(teks):
        return "GEMINI", "token LLM: konsep"

    return None


def _alasan_search_pasti(teks):
    """
    Alasan (str) kalau pesan meminta fakta yang PASTI berubah dan harus
    diverifikasi dari web, selain itu None. Aturan ini menang atas
    coding (mis. "versi terbaru python" tetap search).
    """

    if not POLA_HISTORIS.search(teks):

        for pola in POLA_PEJABAT:
            if pola.search(teks):
                return "pemegang jabatan saat ini"

    else:

        # Kalimat bersifat historis, tapi "masih menjabat" tetap
        # pertanyaan status sekarang.
        for pola in POLA_PEJABAT[1:]:
            if pola.search(teks):
                return "status jabatan saat ini"

    for pola in POLA_RILIS:
        if pola.search(teks):
            return "rilis/versi terbaru"

    if _ada_fakta_bertahun(teks):
        return "fakta berperiode tahun terkini"

    if _tanya_model_ai_versi(teks):
        return "fakta model AI berversi"

    return None


def _alasan_search_topik(teks):
    """
    Alasan (str) kalau pesan membahas topik yang SELALU berubah (harga,
    cuaca, skor, berita), selain itu None. Dicek SETELAH coding, supaya
    "bikin aplikasi cuaca pakai React" tidak dianggap tanya cuaca.
    """

    if not POLA_SOAL_HITUNG.search(teks):

        for pola in POLA_HARGA_PASAR:
            if pola.search(teks):
                return "harga/kurs/pasar"

    if POLA_CUACA.search(teks) and not POLA_DEFINISI.search(teks):
        return "cuaca"

    if POLA_BENCANA_TERKINI.search(teks):
        return "kejadian/bencana terkini"

    for pola in POLA_OLAHRAGA:
        if pola.search(teks):
            return "olahraga/jadwal"

    if not POLA_TULIS_BERITA.search(teks):

        for pola in POLA_BERITA:
            if pola.search(teks):
                return "berita"

    return None


def _ada_kata_lemah_dan_tanya(teks):
    """
    True kalau ada kata waktu lemah ("sekarang", "terbaru", ...) DAN
    pesannya berupa pertanyaan/permintaan info DAN bukan cerita pribadi.
    """

    if not POLA_KATA_LEMAH.search(teks):
        return False

    if POLA_NARASI_PRIBADI.search(teks):
        return False

    return bool(POLA_TANYA.search(teks))


def _fast_path_groq(prompt):
    """
    Deterministic fast path -> True kalau pesan boleh langsung
    diarahkan ke Groq tanpa lewat classifier AI sama sekali.
    Hanya sapaan dan matematika sederhana.
    """

    teks = _teks_lower(prompt).rstrip("!?. ")

    if not teks:
        return False

    if teks in FAST_PATH_SAPAAN:
        return True

    if FAST_PATH_MATEMATIKA_PATTERN.match(teks):
        return True

    return False


def _prompt_dengan_riwayat(prompt, conversations):
    if not conversations:
        return prompt

    # Hanya beberapa pesan terakhir agar classifier melihat konteks
    # follow-up seperti "yang tadi", tanpa membebani request.
    terakhir = conversations[-8:]

    bagian = [
        "RIWAYAT TERAKHIR:",
    ]

    for item in terakhir:
        role = item["role"]

        # Dipotong supaya jawaban panjang di riwayat tidak
        # menghabiskan token classifier.
        message = (item["message"] or "")[:300]

        nama_role = "USER" if role == "user" else "ASISTEN"
        bagian.append(f"{nama_role}: {message}")

    bagian.append("\nPERTANYAAN TERBARU:")
    bagian.append(prompt)

    return "\n".join(bagian)


def _ambil_label(hasil):
    """
    Ubah teks balasan classifier menjadi label valid.
    Return None kalau kosong / tidak dikenali.
    """

    hasil = (hasil or "").strip().upper()

    if "GEMINI_SEARCH" in hasil:
        return "GEMINI_SEARCH"

    if re.search(r"\bGEMINI\b", hasil):
        return "GEMINI"

    if re.search(r"\bGROQ\b", hasil):
        return "GROQ"

    return None


def _panggil_classifier(prompt, conversations=None):
    """
    Minta Groq memilih label. Mengembalikan teks mentah balasan.

    Catatan: GROQ_MODEL = openai/gpt-oss-120b adalah model "reasoning".
    Model ini menulis proses berpikir dulu (ikut dihitung sebagai
    token output) baru menulis jawaban. Dengan jatah token kecil,
    isi jawaban (content) bisa kosong. Karena itu model gpt-oss
    diberi reasoning_effort="low" dan jatah token yang longgar.
    """

    kwargs = {
        "model": GROQ_ROUTER_MODEL,
        "messages": [
            {
                "role": "system",
                "content": PROMPT_ROUTER,
            },
            {
                "role": "user",
                "content": _prompt_dengan_riwayat(prompt, conversations),
            },
        ],
        "temperature": 0,
    }

    if "gpt-oss" in GROQ_ROUTER_MODEL.lower():
        kwargs["reasoning_effort"] = "low"
        kwargs["max_completion_tokens"] = 512
    else:
        kwargs["max_completion_tokens"] = 16

    response = _groq_client.chat.completions.create(**kwargs)

    pilihan = response.choices[0]
    hasil = (pilihan.message.content or "").strip()

    if not hasil:
        # Log tambahan supaya penyebab kosong kelihatan jelas.
        # finish_reason "length" = jatah token habis.
        print(
            "[ROUTER] Classifier membalas kosong. "
            f"finish_reason={pilihan.finish_reason!r}, "
            f"model={GROQ_ROUTER_MODEL!r}"
        )

    return hasil


def _tebak_tanpa_classifier(teks):
    """
    Tebakan lokal kalau classifier AI gagal (rate limit, timeout,
    balasan kosong). Return (route, alasan).

    DULU: classifier gagal -> SEMUA pesan ambigu dilempar ke
    GEMINI_SEARCH. Akibatnya, begitu Groq kena limit, obrolan biasa
    dan pertanyaan umum ikut menghabiskan kuota Gemini + web search.

    SEKARANG: hanya pesan yang berbentuk pertanyaan FAKTA
    (siapa/kapan/berapa/dimana/apakah) yang dicari di web. Sisanya
    ke Groq (yang kalau ikut gagal sudah punya fallback ke Gemini
    general di _ask_ai_inti).
    """

    if POLA_FAKTUAL.search(teks) and not POLA_NARASI_PRIBADI.search(teks):
        return "GEMINI_SEARCH", "pertanyaan fakta, tidak bisa dipastikan stabil"

    return "GROQ", "bukan pertanyaan fakta"


# Balasan basa-basi/penutup ("makasih", "wkwk") bukan jawaban atas
# pertanyaan bot, jadi tidak boleh ikut jalur pesan sebelumnya
# (supaya tidak memicu pencarian web yang sia-sia).
POLA_PENUTUP_OBROLAN = re.compile(
    r"\b(?:makasih|thanks?|thx|tq|terima\s*kasih|mantap|keren|bagus|nice|"
    r"lol|wk(?:wk)+|ha(?:ha)+h?|he(?:he)+h?)\b",
    re.IGNORECASE
)


def _jalur_balasan_singkat(teks, conversations):
    """
    Balasan SANGAT singkat ("semua", "iya", "yang pertama") yang menjawab
    pertanyaan terakhir bot tidak punya arti sendiri. Kalau dinilai
    sendirian, jalurnya salah (jatuh ke classifier/Groq) dan AI bisa
    salah mencocokkannya ke memory (mis. "semua" -> "semua playlist").

    Kalau jawaban bot terakhir berisi pertanyaan, balasan singkat ini
    ikut jalur pesan user SEBELUMNYA (pesan yang memicu pertanyaan itu).

    Return (route, alasan), atau None kalau aturan ini tidak berlaku.
    """

    if not conversations or len(teks.split()) > 3:
        return None

    if POLA_PENUTUP_OBROLAN.search(teks):
        return None

    riwayat = list(conversations)

    # Cari jawaban bot yang terakhir. Pesan user yang sedang diproses
    # (kalau sudah ikut tersimpan di riwayat) letaknya SETELAH jawaban
    # itu, jadi otomatis terlewati.
    posisi_bot = None

    for i in range(len(riwayat) - 1, -1, -1):
        if riwayat[i]["role"] == "assistant":
            posisi_bot = i
            break

    # None = belum ada jawaban bot, 0 = tidak ada pesan user sebelumnya.
    if not posisi_bot:
        return None

    pesan_bot = riwayat[posisi_bot]["message"] or ""

    # Pertanyaan bot bisa ada di tengah jawaban ("...apa nih, Bos? Biar
    # bisa gue carikan..."), jadi cek 300 karakter terakhir, bukan hanya
    # karakter paling akhir.
    if "?" not in pesan_bot[-300:]:
        return None

    pesan_sebelumnya = riwayat[posisi_bot - 1]

    if pesan_sebelumnya["role"] != "user":
        return None

    # conversations=None supaya tidak berantai ke aturan ini lagi.
    route, alasan = _putuskan_route(
        perluas_singkatan(pesan_sebelumnya["message"] or ""),
        None
    )

    return route, f"balasan singkat, ikut jalur pesan sebelumnya ({alasan})"


def _putuskan_route(prompt, conversations=None):
    """
    Mengembalikan (route, alasan). route salah satu:
        GROQ
        GEMINI
        GEMINI_SEARCH

    Urutan aturan ada di komentar besar di atas file.
    """

    # URL selalu dicek pada teks LENGKAP (embed/forward ikut), karena
    # link yang di-forward memang harus dibaca.
    if _ada_url(prompt):
        return "GEMINI_SEARCH", "ada URL"

    # Aturan kata kunci hanya memakai apa yang DIKETIK user.
    teks = _teks_lower(_teks_utama(prompt))

    # 2. User eksplisit minta cari di web.
    if _ada_permintaan_web(teks):
        return "GEMINI_SEARCH", "diminta cari di web"

    # 3. Tanya mesin/model yang dipakai bot ini.
    if _tanya_mesin_bot(teks):
        return "GROQ", "tanya mesin/model bot sendiri"

    # 4. Data bot sendiri (memory, profil). Kalau ada kata kunci
    # coding/AI, biarkan alur normal (mis. "data yang tersimpan di
    # database hilang kenapa?" tetap soal coding).
    if _tanya_data_internal(teks) and not _ada_indikasi_gemini(teks):
        return "GROQ", "data bot sendiri (memory/profil)"

    # 5. Kata "token" (listrik / kripto / bot / LLM).
    hasil_token = _putuskan_token(teks)

    if hasil_token:
        return hasil_token

    # 6. Fakta yang pasti berubah (menang atas coding).
    alasan = _alasan_search_pasti(teks)

    if alasan:
        return "GEMINI_SEARCH", alasan

    # 7. Coding / AI / visual.
    if _ada_indikasi_gemini(teks):
        return "GEMINI", "coding/AI/visual"

    # 8. Topik yang selalu berubah (harga, cuaca, skor, berita).
    alasan = _alasan_search_topik(teks)

    if alasan:
        return "GEMINI_SEARCH", alasan

    # 9. Kata waktu lemah + pertanyaan (bukan cerita pribadi).
    if _ada_kata_lemah_dan_tanya(teks):
        return "GEMINI_SEARCH", "kata waktu + pertanyaan info"

    # 10. Sapaan / matematika sederhana / pengetahuan umum stabil.
    if _fast_path_groq(teks):
        return "GROQ", "sapaan/matematika sederhana"

    if _pengetahuan_stabil(teks):
        return "GROQ", "pengetahuan umum yang stabil"

    # 10b. Balasan sangat singkat atas pertanyaan terakhir bot
    # ("semua", "iya", "yang pertama") ikut jalur pesan user sebelumnya.
    balasan = _jalur_balasan_singkat(teks, conversations)

    if balasan:
        return balasan

    # 11. Sisanya (termasuk pesan pendek yang ambigu) ke classifier AI.
    try:
        hasil = _panggil_classifier(prompt, conversations)

        label = _ambil_label(hasil)

        if label:
            return label, "classifier AI"

        print(
            "[ROUTER] Classifier mengembalikan label tidak valid: "
            f"{hasil!r}."
        )

    except Exception as error:
        print(
            "[ROUTER] Classifier error: "
            f"{error}"
        )

    # 12. Classifier gagal -> tebakan lokal.
    route, alasan = _tebak_tanpa_classifier(teks)

    print(
        "[ROUTER] Classifier gagal -> tebakan lokal: "
        f"{route} ({alasan})."
    )

    return route, f"tebakan lokal: {alasan}"


def _klasifikasi_route(prompt, conversations=None):
    """
    Versi lama (hanya mengembalikan label). Dipertahankan supaya
    pemanggil lain tidak rusak.
    """

    return _putuskan_route(prompt, conversations)[0]


# =========================================================
# JAWAB WAKTU LANGSUNG DARI waktu.py (TANPA AI, TANPA WEB)
# =========================================================
#
# Pertanyaan seperti "sekarang jam berapa" / "hari ini tanggal berapa"
# mengandung kata "sekarang"/"hari ini". Padahal jam dan tanggal sudah
# pasti dari jam sistem (WIB). Jadi pertanyaan waktu yang JELAS dijawab
# langsung di sini sebelum router memilih jalur apa pun.
#
# Pencocokan sengaja ketat: seluruh kalimat harus terdiri dari kosakata
# waktu saja. "jam berapa kereta berangkat" atau "tanggal berapa
# lebaran 2027" TIDAK cocok dan tetap lewat jalur normal.

_KATA_ABAIKAN_WAKTU = {
    "nih", "ya", "yaa", "sih", "dong", "deh", "bos", "min", "kak",
    "bang", "bro", "tolong", "coba", "kasih", "tau", "tahu", "gaes",
    "please", "pls", "cek", "lagi",
}

_KATA_WAKTU = {
    "sekarang", "hari", "ini", "tanggal", "berapa", "jam", "pukul",
    "apa", "tahun", "bulan", "dan", "waktu",
}


def _jawab_pertanyaan_waktu(prompt, identity_info=None):
    """
    Return jawaban (str) kalau prompt murni pertanyaan jam/tanggal/hari/
    bulan/tahun saat ini, selain itu None.
    """

    if not prompt:
        return None

    teks = prompt.lower().strip().lstrip("#").strip()
    teks = re.sub(r"[^\w\s]", " ", teks)
    teks = re.sub(r"\bsaat ini\b", "sekarang", teks)
    teks = re.sub(r"\bskrg\b|\bsekrg\b", "sekarang", teks)
    teks = re.sub(r"\bbrp\b", "berapa", teks)

    kata = [k for k in teks.split() if k not in _KATA_ABAIKAN_WAKTU]

    if not kata or len(kata) > 8 or not set(kata) <= _KATA_WAKTU:
        return None

    himpunan = set(kata)

    tanya_jam = bool(himpunan & {"jam", "pukul", "waktu"})
    tanya_tanggal = "tanggal" in himpunan
    tanya_hari = "hari" in himpunan and "apa" in himpunan
    tanya_tahun = "tahun" in himpunan
    tanya_bulan = "bulan" in himpunan

    if not (tanya_jam or tanya_tanggal or tanya_hari or tanya_tahun or tanya_bulan):
        return None

    # Harus berbentuk pertanyaan/penunjuk "sekarang", bukan kata lepas.
    if not (himpunan & {"berapa", "apa", "sekarang", "ini"}):
        return None

    sekarang = datetime.now(WIB)

    hari = HARI[sekarang.weekday()]
    bulan = BULAN[sekarang.month]
    jam = sekarang.strftime("%H:%M")
    tanggal = f"{sekarang.day} {bulan} {sekarang.year}"

    sapaan = ", Bos" if (identity_info or {}).get("is_bos") else ""

    jumlah = sum([
        tanya_jam, tanya_tanggal, tanya_hari, tanya_tahun, tanya_bulan
    ])

    if jumlah >= 2:
        return f"Sekarang {hari}, {tanggal}, pukul {jam} WIB{sapaan}."

    if tanya_jam:
        return f"Sekarang jam {jam} WIB{sapaan}."

    if tanya_tanggal:
        return f"Hari ini {hari}, {tanggal}{sapaan}."

    if tanya_hari:
        return f"Hari ini hari {hari}{sapaan}."

    if tanya_tahun:
        return f"Sekarang tahun {sekarang.year}{sapaan}."

    return f"Sekarang bulan {bulan} {sekarang.year}{sapaan}."


def _finalisasi_jawaban(jawaban, prompt=None):
    """
    Dua langkah terakhir untuk SEMUA jawaban AI (Groq maupun Gemini),
    sebelum dikirim ke Discord dan disimpan ke riwayat:

    1. formatkan_matematika: LaTeX/notasi komputer -> teks yang enak
       dibaca (\\frac{1}{6} -> 1/6, x^2 -> x², dst).
    2. sensor_rahasia: jaring pengaman, nilai rahasia dari .env
       (token, API key, password) diganti "[disembunyikan]".

    Tambahan: daftar sumber pencarian dibuang kecuali user memintanya
    (jaring pengaman; sumbernya sendiri sudah dimatikan di
    gemini_client).
    """

    if not isinstance(jawaban, str):
        return jawaban

    if not user_minta_sumber(prompt):
        try:
            jawaban = hapus_blok_sumber(jawaban)

        except Exception as error:
            print(f"[ROUTER] hapus_blok_sumber gagal, dilewati: {error}")

    try:
        jawaban = formatkan_matematika(jawaban)

    except Exception as error:
        # Formatter tidak boleh sampai merusak/menggagalkan jawaban.
        print(f"[ROUTER] formatkan_matematika gagal, dilewati: {error}")

    return sensor_rahasia(jawaban)


def ask_ai(
    prompt,
    conversations=None,
    memories=None,
    profil_bos=None,
    image_data=None,
    identity_info=None,
    route_override=None,
    system_instructions=None,
):
    """
    Pintu utama ALGI ASISTEN.
    Memanggil _ask_ai_inti lalu merapikan jawabannya.
    """

    jawaban = _ask_ai_inti(
        prompt,
        conversations,
        memories,
        profil_bos,
        image_data,
        identity_info,
        route_override,
        system_instructions,
    )

    return _finalisasi_jawaban(jawaban, prompt)


def _ask_ai_inti(
    prompt,
    conversations=None,
    memories=None,
    profil_bos=None,
    image_data=None,
    identity_info=None,
    route_override=None,
    system_instructions=None,
):
    """
    Logika routing ALGI ASISTEN.

    identity_info (dari services.identity.get_identity_info) diteruskan
    ke Gemini/Groq supaya AI tahu siapa yang sedang chat. Router
    sendiri TIDAK mengubah logika pemilihan jalur berdasarkan identitas.

    image_data berisi list:
    [
        {
            "data": bytes,
            "mime_type": "image/png",
            "filename": "soal.png"
        }
    ]
    """

    # Pertanyaan jam/tanggal/hari saat ini dijawab langsung dari waktu.py
    # (jam sistem WIB). Tidak perlu AI maupun pencarian web.
    if route_override not in (None, "GROQ", "GEMINI", "GEMINI_SEARCH"):
        raise ValueError(f"Route AI tidak valid: {route_override!r}")

    if not image_data and route_override is None:

        jawaban_waktu = _jawab_pertanyaan_waktu(prompt, identity_info)

        if jawaban_waktu:
            print("[ROUTER] Pertanyaan waktu dijawab langsung dari waktu.py.")
            return jawaban_waktu

    # GAMBAR = Gemini. Tidak perlu meminta classifier membaca isi gambar.
    if route_override is not None:
        if image_data:
            raise ValueError("route_override tidak dapat dipakai bersama image_data.")
        route, alasan = route_override, "route eksplisit"
    elif image_data:
        route, alasan = "GEMINI", "ada gambar"
    else:
        # Singkatan (mis. UNIMUS) diperluas hanya untuk memilih jalur;
        # prompt asli tetap dikirim ke AI apa adanya.
        route, alasan = _putuskan_route(
            perluas_singkatan(prompt),
            conversations
        )

    print(f"[ROUTER] Route terpilih: {route} ({alasan})")

    # =========================================================
    # GEMINI SEARCH
    # =========================================================
    # TIDAK ADA fallback ke Groq.
    # Kalau Gemini Search bermasalah, gemini_client sendiri yang
    # mencoba DDGS lalu menyusun jawaban dari hasilnya.
    # =========================================================
    if route == "GEMINI_SEARCH":
        print(
            "[ROUTER] Pakai Gemini + Search "
            "(fakta terkini/URL)."
        )

        return ask_gemini(
            prompt,
            conversations,
            memories,
            profil_bos,
            mode="search",
            image_data=image_data,
            identity_info=identity_info,
        )

    # =========================================================
    # GEMINI GENERAL / VISUAL / CODING / AI
    # =========================================================
    if route == "GEMINI":
        print(
            "[ROUTER] Pakai Gemini "
            "(coding/technology/AI/visual)."
        )

        return ask_gemini(
            prompt,
            conversations,
            memories,
            profil_bos,
            mode="general",
            image_data=image_data,
            identity_info=identity_info,
        )

    # =========================================================
    # GROQ
    # =========================================================
    print(
        "[ROUTER] Pakai Groq "
        "(obrolan/terjemahan/matematika teks/fisika/logika)."
    )

    try:
        return ask_groq(
            prompt,
            conversations,
            memories,
            profil_bos,
            identity_info=identity_info,
            system_instructions=system_instructions,
        )

    except Exception as error:
        # Ini bukan fallback untuk current info karena current info
        # sudah pasti berada di jalur GEMINI_SEARCH.
        # Route eksplisit GROQ dipakai untuk obrolan antarbots; jika
        # provider itu gagal, Gemini general menjaga sesi tetap berjalan.
        print(
            "[ROUTER] Groq gagal, fallback ke Gemini general. "
            f"Error: {error}"
        )

        return ask_gemini(
            prompt,
            conversations,
            memories,
            profil_bos,
            mode="general",
            image_data=image_data,
            identity_info=identity_info,
            system_instructions=system_instructions,
        )