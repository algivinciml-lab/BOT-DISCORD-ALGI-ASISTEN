import os
import re

from dotenv import load_dotenv
from google import genai
from google.genai import types

from services.groq_client import ask_groq, client as _groq_client, GROQ_MODEL
from services.identity import build_identity_context, netralkan_klaim_identitas
from services.kamus import blok_kamus, perluas_singkatan
from services.system_prompt import SYSTEM_PROMPT
from services.waktu import waktu_sekarang_str
from services.websearch import cari_berita, cari_web, format_hasil_pencarian
from services.sumber import user_minta_sumber


load_dotenv()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

if not GEMINI_API_KEY:
    raise ValueError(
        "GEMINI_API_KEY tidak ditemukan di file .env"
    )


# Batas waktu satu permintaan ke Gemini (detik). google-genai memakai
# milidetik, jadi dikali 1000 di bawah. Bisa diganti lewat .env
# (GEMINI_TIMEOUT_DETIK).
GEMINI_TIMEOUT_DETIK = float(os.getenv("GEMINI_TIMEOUT_DETIK", "45"))


client = genai.Client(
    api_key=GEMINI_API_KEY,
    http_options=types.HttpOptions(
        timeout=int(GEMINI_TIMEOUT_DETIK * 1000)
    )
)


# =========================================================
# GEMINI MODEL
# =========================================================

GEMINI_MODEL = os.getenv(
    "GEMINI_MODEL",
    "gemini-3.5-flash-lite"
)


# =========================================================
# TOOLS
# =========================================================

search_tool = types.Tool(
    google_search=types.GoogleSearch()
)

url_context_tool = types.Tool(
    url_context=types.UrlContext()
)


# Mode SEARCH: Google Search + URL Context.
generation_config_search = types.GenerateContentConfig(
    tools=[search_tool, url_context_tool]
)

# Mode SEARCH tanpa URL: Google Search saja. URL Context hanya
# dipasang kalau pesan memang berisi URL. Menggabungkan dua tool
# tanpa perlu menambah risiko error di request yang bukan soal URL.
generation_config_search_saja = types.GenerateContentConfig(
    tools=[search_tool]
)

# Mode GENERAL: tidak diberi Google Search.
# Ini membuat jalur coding/AI/visual tidak bergantung pada search quota.
generation_config_general = types.GenerateContentConfig()


# =========================================================
# KONFIGURASI FALLBACK DDGS
# =========================================================

MAX_HASIL_DDGS = 6
MAKS_PANJANG_QUERY = 200

# Pencarian DDGS dicoba BERTAHAP: kalau query pertama kosong/error,
# dicoba versi yang lebih sederhana, bukan langsung menyerah.
MAKS_PERCOBAAN_QUERY = 5
MAKS_KATA_QUERY = 10
REGION_UTAMA = "id-id"
REGION_CADANGAN = "wt-wt"

# Query bernuansa berita/kejadian ikut dicari lewat jalur berita
# (gratis, sama-sama dari library ddgs) yang membawa nama media dan
# tanggal terbit. Hasil berita ditaruh di atas hasil pencarian biasa.
MAX_HASIL_BERITA = 3

_POLA_QUERY_BERITA = re.compile(
    r"\b(?:berita|terkini|terbaru|kabar|viral|insiden|kasus|peretasan|"
    r"diretas|bobol|jebol|bocor|heboh|breaking|update)\b",
    re.IGNORECASE
)


# =========================================================
# HELPER: SUMBER GOOGLE SEARCH
# =========================================================

def _ambil_sumber_referensi(response):
    try:
        candidates = getattr(response, "candidates", None) or []
        if not candidates:
            return ""

        candidate = candidates[0]
        grounding_metadata = getattr(
            candidate,
            "grounding_metadata",
            None
        )

        if not grounding_metadata:
            return ""

        chunks = getattr(
            grounding_metadata,
            "grounding_chunks",
            None
        ) or []

        links = []

        for chunk in chunks:
            web = getattr(chunk, "web", None)

            if web and getattr(web, "uri", None):
                title = getattr(web, "title", None) or web.uri
                link_text = f"- [{title}]({web.uri})"

                if link_text not in links:
                    links.append(link_text)

        return "\n".join(links)

    except Exception as error:
        print(
            f"[GEMINI] Gagal mengambil sumber referensi: {error}"
        )
        return ""


def _ada_grounding(response):
    """
    True hanya kalau Gemini benar-benar mengembalikan
    grounding chunks dari Google Search.
    """

    try:
        candidates = getattr(response, "candidates", None) or []
        if not candidates:
            return False

        candidate = candidates[0]
        grounding_metadata = getattr(
            candidate,
            "grounding_metadata",
            None
        )

        if not grounding_metadata:
            return False

        chunks = getattr(
            grounding_metadata,
            "grounding_chunks",
            None
        ) or []

        return len(chunks) > 0

    except Exception as error:
        print(
            f"[GEMINI] Gagal mengecek grounding: {error}"
        )
        return False


def _cek_url_gagal_diakses(response):
    """
    Mengecek status URL Context.
    Return:
      True  -> ada URL yang gagal diambil
      False -> tidak ditemukan kegagalan
    """

    try:
        candidates = getattr(response, "candidates", None) or []
        if not candidates:
            return False

        candidate = candidates[0]

        url_context_metadata = getattr(
            candidate,
            "url_context_metadata",
            None
        )

        if not url_context_metadata:
            return False

        daftar_url = getattr(
            url_context_metadata,
            "url_metadata",
            []
        ) or []

        for item in daftar_url:
            status = str(
                getattr(item, "url_retrieval_status", "")
            )

            if status and "SUCCESS" not in status.upper():
                return True

        return False

    except Exception as error:
        print(
            f"[GEMINI] Gagal cek status url_context: {error}"
        )
        return False


def _ada_url_context_sukses(response):
    try:
        candidates = getattr(response, "candidates", None) or []
        if not candidates:
            return False

        candidate = candidates[0]

        metadata = getattr(
            candidate,
            "url_context_metadata",
            None
        )

        if not metadata:
            return False

        daftar_url = getattr(
            metadata,
            "url_metadata",
            []
        ) or []

        for item in daftar_url:
            status = str(
                getattr(item, "url_retrieval_status", "")
            )

            if "SUCCESS" in status.upper():
                return True

        return False

    except Exception as error:
        print(
            f"[GEMINI] Gagal mengecek URL Context sukses: {error}"
        )
        return False


# =========================================================
# CONTEXT
# =========================================================

def _bangun_context(
    prompt,
    conversations=None,
    memories=None,
    profil_bos=None,
    mode="general",
    identity_info=None,
    system_instructions=None,
):
    context = SYSTEM_PROMPT

    context += f"""

WAKTU SEKARANG:
{waktu_sekarang_str()}
"""

    # Identitas user yang sedang chat. Ditentukan Python dari
    # Discord ID (services/identity.py), bukan oleh AI.
    context += build_identity_context(identity_info)

    # Mode routing diberitahu ke Gemini agar model tidak salah
    # memperlakukan fakta lama sebagai fakta terbaru.
    if mode == "search":
        context += """

MODE TUGAS: GEMINI_SEARCH
ATURAN MODE:
- Pertanyaan ini membutuhkan verifikasi informasi dari web.
- Untuk fakta yang dapat berubah, gunakan hanya informasi yang benar-benar
  didukung oleh hasil pencarian/URL Context yang tersedia.
- Jangan mengisi kekosongan bukti dengan pengetahuan lama model.
- Jangan menggabungkan nama + jabatan + tahun secara otomatis.
- Jika sumber tidak secara jelas mendukung status pada periode yang ditanya,
  katakan bahwa status tersebut belum dapat diverifikasi.
"""
    else:
        context += """

MODE TUGAS: GEMINI_GENERAL
ATURAN MODE:
- Fokus pada tugas teknis, coding, AI/teknologi, atau analisis visual.
- Jangan mengklaim fakta terkini yang tidak diberikan oleh user.
"""

    if profil_bos:
        context += """

PROFIL BOS ALGI:
"""

        for platform, link in profil_bos.items():
            context += f"\n- {platform.capitalize()}: {link}"

    if conversations:
        context += """

RIWAYAT PERCAKAPAN USER SAAT INI (hanya milik user yang sedang chat):
"""

        for conversation in conversations:
            role = conversation["role"]
            message = netralkan_klaim_identitas(conversation["message"])

            if role == "user":
                context += f"\nUSER: {message}"

            elif role == "assistant":
                context += f"\nALGI ASISTEN: {message}"

    if memories:
        context += """

MEMORY USER SAAT INI (milik user yang sedang chat saja):
"""

        for memory in memories:
            context += f"\n- {netralkan_klaim_identitas(memory['memory'])}"

    # Kamus bahasa: arti singkatan/slang yang muncul di pesan user.
    context += blok_kamus(prompt)

    if system_instructions:
        context += f"\n\n{system_instructions}\n"

    context += f"""

PESAN USER SAAT INI:
{netralkan_klaim_identitas(prompt)}
"""

    return context


# =========================================================
# IMAGE CONTENT
# =========================================================

def _buat_contents(context, image_data=None):
    """
    Membuat input Gemini.

    image_data format:
    [
        {
            "data": bytes,
            "mime_type": "image/png",
            "filename": "soal.png"
        }
    ]
    """

    if not image_data:
        return context

    contents = [context]

    for item in image_data:
        data = item.get("data")
        mime_type = item.get("mime_type", "image/jpeg")

        if not data:
            continue

        contents.append(
            types.Part.from_bytes(
                data=data,
                mime_type=mime_type
            )
        )

    return contents


# =========================================================
# JAWABAN AMAN (TANPA MEMANGGIL AI)
# =========================================================
#
# Pesan-pesan ini ditulis langsung oleh kode, bukan oleh AI.
# Jadi tidak mungkin AI "mengarang" seolah-olah pencarian
# berhasil padahal tidak ada evidence sama sekali.

def _jawaban_gagal_verifikasi(dicoba=None):
    teks = (
        "Maaf, pencarian web untuk pertanyaan ini tidak berhasil "
        "(Gemini Search dan pencarian cadangan sama-sama tidak "
        "mendapatkan hasil yang bisa dipakai), jadi saya belum bisa "
        "memverifikasi informasinya. Saya tidak mau mengisi "
        "kekosongan dengan pengetahuan lama lalu menyampaikannya "
        "seolah-olah itu fakta terbaru."
    )

    if dicoba:
        teks += "\n\nKata kunci yang sudah saya coba:\n" + "\n".join(
            f"- {q}" for q in dicoba[:MAKS_PERCOBAAN_QUERY]
        )

    teks += (
        "\n\nCoba tulis nama lengkap + instansinya (misalnya nama orang "
        "diikuti nama kampus/perusahaannya), atau tanya lagi beberapa "
        "saat lagi."
    )

    return teks


def _jawaban_url_gagal():
    return (
        "Maaf, saya tidak berhasil membuka/membaca isi link "
        "tersebut. Saya tidak mau menebak isi halaman atau mengarang "
        "detailnya.\n\n"
        "Coba kirim ulang linknya atau salin-tempel isi yang ingin "
        "dibahas ke sini."
    )


def _jawaban_gagal_menyusun(sumber):
    # Dipakai kalau pencarian DDGS BERHASIL, tetapi semua AI
    # penyusun jawaban (Gemini & Groq) gagal. Hasil pencarian
    # tetap ditampilkan supaya user tidak pulang dengan tangan kosong.
    return (
        "Pencarian web berhasil, tapi saya gagal menyusun jawabannya "
        "karena layanan AI sedang bermasalah. Ini sumber yang "
        "ditemukan:\n\n"
        f"{sumber}"
    )


# =========================================================
# FALLBACK DDGS
# =========================================================

_POLA_BLOK_KURUNG = re.compile(r"\[[^\]]*\]")
_POLA_URL = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_POLA_PERINTAH_WEB = re.compile(
    r"\b(?:melalui|lewat|via|dari|di)\s+"
    r"(?:website|web|situs|internet|google)\b",
    re.IGNORECASE
)
_POLA_INFO_TENTANG = re.compile(
    r"\b(?:informasi|info)\s+(?:tentang|mengenai|soal)\b",
    re.IGNORECASE
)

# Kata pembuka obrolan yang tidak berguna untuk mesin pencari.
_KATA_PEMBUKA = {
    "nah", "coba", "tolong", "dong", "deh", "ya", "yaa", "bos",
    "algi", "gue", "gua", "aku", "saya", "mau", "minta", "bisa",
    "bisakah", "cari", "carikan", "cariin", "cek", "please",
    "pls", "hey", "halo", "hai",
}


def _bersihkan_query(prompt):
    """
    Ubah pesan obrolan menjadi query pencarian yang lebih bersih.

    Contoh:
      "nah coba cari informasi melalui website tentang timnas indonesia"
      -> "timnas indonesia"

    Dulu seluruh pesan (termasuk embed, penanda attachment, dan
    kata-kata obrolan) dikirim mentah ke DDGS sebagai query.
    """

    teks = prompt or ""

    # Hanya paragraf pertama = apa yang diketik user.
    # Paragraf berikutnya biasanya embed/forward/penanda attachment.
    paragraf = [p.strip() for p in teks.split("\n\n") if p.strip()]
    utama = paragraf[0] if paragraf else ""

    utama = _POLA_BLOK_KURUNG.sub(" ", utama)
    utama = _POLA_URL.sub(" ", utama)
    utama = _POLA_PERINTAH_WEB.sub(" ", utama)
    utama = _POLA_INFO_TENTANG.sub(" ", utama)

    kata = utama.split()

    while kata and kata[0].lower().strip(",.!?") in _KATA_PEMBUKA:
        kata.pop(0)

    query = " ".join(kata).strip(" ?!.,")

    if not query:
        query = " ".join(teks.split())

    # Singkatan kampus/daerah/dll diganti nama lengkapnya supaya
    # pencarian web (DDGS) menemukan hasil yang tepat.
    query = perluas_singkatan(query, untuk_pencarian=True)

    return query[:MAKS_PANJANG_QUERY]


def _blok_evidence(hasil_teks):
    return f"""

HASIL PENCARIAN WEB CADANGAN:
Sumber di bawah ini berasal dari pencarian web mandiri, bukan
Google Search grounding Gemini.

ATURAN KERAS:
1. Gunakan hasil di bawah hanya sebagai bukti yang tersedia.
2. Jangan mengarang fakta yang tidak didukung hasil pencarian.
3. Jangan mengubah fakta lama menjadi fakta tahun/periode baru.
4. Jika sumber hanya menunjukkan bahwa seseorang pernah menjabat,
   jangan simpulkan bahwa dia masih menjabat pada tahun/periode lain.
5. Jika sumber-sumber saling bertentangan, jelaskan konflik tersebut.
6. Jika bukti tidak cukup untuk menjawab dengan yakin, katakan
   "belum dapat diverifikasi".
7. Hasil pencarian umumnya hanya berisi cuplikan singkat tanpa tanggal.
   Tanggal hanya boleh disebut kalau tertulis di baris "Terbit:" pada
   hasil itu. Jangan menebak tanggal, dan jangan menyimpulkan bahwa
   informasinya pasti yang paling baru.
8. Jangan menulis daftar link/sumber sendiri. Daftar sumber akan
   ditambahkan otomatis oleh sistem.
9. Jika pertanyaan menyangkut entitas tertentu (kampus, instansi, orang,
   tempat), termasuk entitas yang disebut di percakapan sebelumnya, dan
   hasil pencarian TIDAK memuat informasi tentang entitas itu, katakan
   bahwa informasinya belum ditemukan. Jangan menggantinya dengan
   penjelasan umum atau contoh dari entitas lain.
10. Riwayat percakapan dan jawaban sebelumnya BUKAN bukti. Jangan
   menyebut nama/jabatan/angka yang hanya berasal dari riwayat; hanya
   boleh dipakai untuk memahami entitas yang sedang dibahas.
11. Jangan menulis klaim spesifik (tanggal, gelar, bidang keahlian,
   riwayat, angka) yang TIDAK tertulis di cuplikan di bawah. Jika
   cuplikan hanya sedikit, jawab singkat sesuai isinya dan katakan
   detail lainnya belum ditemukan. Jangan membuat "profil lengkap"
   dari bukti yang tipis.
12. Jangan memakai frasa "sumber resmi" kecuali hasil di bawah memang
   berasal dari situs resmi instansi tersebut (mis. domain .ac.id atau
   .go.id) dan benar-benar memuat informasinya.

{hasil_teks}
"""


def _daftar_sumber_ddgs(hasil):
    baris = []

    for item in hasil[:5]:
        url = item.get("url") or ""

        if not url:
            continue

        judul = item.get("judul") or url
        baris.append(f"- {judul} — <{url}>")

    return "\n".join(baris)


# Penanda pertanyaan lanjutan ("wakil rektor 1 nya dong", "yang tadi").
_POLA_LANJUTAN = re.compile(
    r"(nya\b|\bitu\b|\btadi\b|\btersebut\b|\bdia\b|\bmereka\b"
    r"|\blanjut|\bjuga\b)",
    re.IGNORECASE,
)


def _perlu_konteks_riwayat(query, conversations):

    if not conversations:
        return False

    jumlah_kata = len(query.split())

    return jumlah_kata <= 6 or bool(_POLA_LANJUTAN.search(query))


def _tulis_ulang_query_dari_riwayat(prompt, conversations):
    """
    Pertanyaan lanjutan (mis. "data tentang wakil rektor 1 nya dong")
    tidak menyebut entitasnya, padahal DDGS hanya melihat satu pesan.
    Groq diminta menulis ulang menjadi query yang berdiri sendiri
    (mis. "wakil rektor 1 Universitas Muhammadiyah Semarang").
    Return None kalau gagal.
    """

    potongan = []

    for c in list(conversations)[-6:]:

        peran = "User" if c["role"] == "user" else "Asisten"
        teks = " ".join((c["message"] or "").split())[:300]

        potongan.append(f"{peran}: {teks}")

    riwayat = "\n".join(potongan)

    kwargs = {
        "model": GROQ_MODEL,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Tugasmu menulis ulang pertanyaan lanjutan menjadi "
                    "SATU query pencarian web yang berdiri sendiri "
                    "(maksimal 12 kata, bahasa Indonesia). Sertakan nama "
                    "entitas (kampus, orang, instansi, tempat) dari "
                    "percakapan sebelumnya bila pertanyaan terakhir "
                    "merujuk padanya. Jangan menjawab pertanyaan dan "
                    "jangan menambah fakta baru. Output HANYA query, "
                    "tanpa tanda kutip atau penjelasan."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"RIWAYAT:\n{riwayat}\n\n"
                    f"PERTANYAAN TERAKHIR:\n{(prompt or '')[:300]}"
                ),
            },
        ],
        "temperature": 0,
    }

    if "gpt-oss" in GROQ_MODEL.lower():
        kwargs["reasoning_effort"] = "low"
        kwargs["max_completion_tokens"] = 512
    else:
        kwargs["max_completion_tokens"] = 60

    try:

        response = _groq_client.chat.completions.create(**kwargs)

        hasil = (response.choices[0].message.content or "").strip()

        hasil = hasil.splitlines()[0].strip(" \"'`.") if hasil else ""

        return hasil or None

    except Exception as error:

        print(f"[GEMINI] Tulis ulang query gagal: {error}")

        return None


# Kata yang tidak berguna sebagai kata kunci pencarian.
_STOPWORD_QUERY = {
    "data", "tentang", "mengenai", "soal", "siapa", "apa", "apakah",
    "yang", "dan", "atau", "di", "ke", "dari", "itu", "ini", "nya",
    "dong", "deh", "sih", "tolong", "coba", "mohon", "jelaskan",
    "ceritakan", "kasih", "kasi", "tahu", "tau", "profil", "info",
    "informasi", "lengkap", "saja", "aja", "gimana", "bagaimana",
    "adalah", "untuk", "dengan", "pada",
}

# Gelar di depan/belakang nama orang (Prof, Dr, H, M.Si, S.Pd, Med, ...).
# Mesin pencari sering gagal kalau nama + gelar ditulis lengkap.
_POLA_GELAR = re.compile(
    r"\b(?:prof|dr|drs|dra|ir|hj|h|apt)\b\.?"
    r"|\b(?:m\.?\s?(?:si|pd|kes|ag|hum|sc|m|t|h)"
    r"|s\.?\s?(?:pd|kom|e|h|t|km|ked|ag|hum)"
    r"|skm|med|mm|mkes|mpd|msi|spd)\b\.?",
    re.IGNORECASE,
)


def _rapikan_query(teks):
    """
    "Prof.Dr.Budi Santosa,M.Si,Med." -> "Prof Dr Budi Santosa M Si Med"
    Titik/koma yang menempel antar-kata membuat DDGS menganggapnya
    satu token aneh.
    """

    teks = re.sub(r"[,;:()\"“”]", " ", teks or "")
    teks = re.sub(r"(?<=[A-Za-z])\.(?=[A-Za-z]|\s|$)", " ", teks)

    return " ".join(teks.split())


def _unik_urut(daftar):

    terlihat = set()
    hasil = []

    for kata in daftar:

        if kata.lower() in terlihat:
            continue

        terlihat.add(kata.lower())
        hasil.append(kata)

    return hasil


def _kata_inti(teks):

    return [
        k for k in _rapikan_query(teks).split()
        if k.lower() not in _STOPWORD_QUERY
    ]


def _bangun_query_pencarian(prompt, conversations=None):
    """
    Query DDGS = query bersih dari pesan sekarang. Kalau pesan sekarang
    tampak sebagai pertanyaan lanjutan, entitasnya diambil dari riwayat.
    """

    query = _bersihkan_query(prompt)

    if not _perlu_konteks_riwayat(query, conversations):
        return _rapikan_query(query)[:MAKS_PANJANG_QUERY]

    ditulis_ulang = _tulis_ulang_query_dari_riwayat(prompt, conversations)

    if ditulis_ulang:

        ditulis_ulang = " ".join(ditulis_ulang.split()[:MAKS_KATA_QUERY])

    else:

        # Cadangan tanpa AI: kata inti pertanyaan sekarang + kata inti
        # pertanyaan user sebelumnya, tanpa kata ulang, maksimal 10 kata.
        # (Dulu dua kalimat utuh digabung -> terlalu panjang -> DDGS
        # sering mengembalikan nol hasil.)
        kata = _kata_inti(query)

        sebelumnya = [
            c["message"] for c in conversations if c["role"] == "user"
        ]

        if sebelumnya:
            kata += _kata_inti(_bersihkan_query(sebelumnya[-1]))

        ditulis_ulang = " ".join(
            _unik_urut(kata)[:MAKS_KATA_QUERY]
        ) or query

    ditulis_ulang = perluas_singkatan(ditulis_ulang, untuk_pencarian=True)
    ditulis_ulang = _rapikan_query(ditulis_ulang)

    print(f"[GEMINI] Query lanjutan: {query!r} -> {ditulis_ulang!r}")

    return ditulis_ulang[:MAKS_PANJANG_QUERY]


def _susun_percobaan(query_utama):
    """
    Daftar (query, region) yang dicoba berurutan, dari yang paling
    spesifik ke yang paling sederhana:
      1. query utama
      2. tanpa gelar (nama orang)
      3. kata inti saja (maks 6 kata)
      4. versi ringkas (4 kata inti)
      5. versi paling sederhana, region global
    """

    utama = _rapikan_query(query_utama)
    tanpa_gelar = _rapikan_query(_POLA_GELAR.sub(" ", utama))
    kata_inti = _kata_inti(tanpa_gelar)
    inti = " ".join(kata_inti[:6])
    ringkas = " ".join(kata_inti[:4])

    daftar = []

    for q in (utama, tanpa_gelar, inti, ringkas):

        if len(q) < 3:
            continue

        if q.lower() in [x[0].lower() for x in daftar]:
            continue

        daftar.append((q, REGION_UTAMA))

    if daftar:
        daftar.append((daftar[-1][0], REGION_CADANGAN))

    return daftar[:MAKS_PERCOBAAN_QUERY]


def _cari_bertahap(query_utama):
    """
    Return (hasil, query_berhasil, daftar_query_dicoba).
    hasil = [] kalau semua percobaan kosong/error.
    """

    percobaan = _susun_percobaan(query_utama)
    dicoba = []

    for nomor, (q, region) in enumerate(percobaan, start=1):

        if q not in dicoba:
            dicoba.append(q)

        print(
            f"[GEMINI] DDGS percobaan {nomor}/{len(percobaan)}: "
            f"{q!r} (region={region})"
        )

        hasil = []

        # Query bernuansa berita: jalur berita dulu (ada nama media +
        # tanggal). cari_berita tidak pernah error; gagal = [].
        if _POLA_QUERY_BERITA.search(q):

            hasil = cari_berita(
                q,
                max_hasil=MAX_HASIL_BERITA,
                region=region
            )

            if hasil:
                print(
                    f"[GEMINI] Jalur berita menemukan "
                    f"{len(hasil)} hasil."
                )

        try:

            hasil_teks = cari_web(
                q,
                max_hasil=MAX_HASIL_DDGS,
                region=region
            )

            # Gabung tanpa link ganda; hasil berita tetap di atas.
            url_ada = {item["url"] for item in hasil}

            hasil = hasil + [
                item for item in hasil_teks
                if item["url"] not in url_ada
            ]

            hasil = hasil[:MAX_HASIL_DDGS]

        except Exception as error:

            print(f"[GEMINI] DDGS percobaan {nomor} error: {error}")

            # Pencarian biasa gagal, tapi jalur berita mungkin sudah
            # dapat hasil: jangan dibuang.
            if not hasil:
                continue

        if hasil:

            print(
                f"[GEMINI] DDGS percobaan {nomor} menemukan "
                f"{len(hasil)} hasil."
            )

            return hasil, q, dicoba

        print(f"[GEMINI] DDGS percobaan {nomor} kosong.")

    return [], None, dicoba


def _jawaban_gagal_dengan_riwayat(
    prompt,
    conversations,
    memories,
    profil_bos,
    identity_info,
    dicoba,
):
    """
    Dipanggil kalau SEMUA percobaan pencarian gagal.

    Kalau jawaban asisten sebelumnya memang berasal dari pencarian web
    (ada penanda "🔎 Sumber"), pertanyaan lanjutan sering bisa dijawab
    sebagian dari hasil itu. AI diminta memakai HANYA isi jawaban
    sebelumnya dan memberi label jelas. Kalau tidak ada, pesan gagal
    biasa (ditulis kode, bukan AI).
    """

    sebelumnya = None
    dicek = 0

    for c in reversed(list(conversations or [])):

        if c["role"] != "assistant":
            continue

        dicek += 1

        if dicek > 3:
            break

        teks = c["message"] or ""

        if "🔎 Sumber" in teks:
            sebelumnya = teks
            break

    if not sebelumnya:
        return _jawaban_gagal_verifikasi(dicoba)

    try:

        prompt_groq = (
            "KONDISI: pencarian web untuk pertanyaan terbaru GAGAL "
            "(tidak ada hasil baru).\n\n"
            "Di bawah ini jawaban asisten sebelumnya yang BERASAL DARI "
            "pencarian web.\n"
            "ATURAN KERAS:\n"
            "1. Jawab HANYA memakai isi jawaban sebelumnya itu. Jangan "
            "menambah fakta, gelar, tanggal, atau detail apa pun dari "
            "pengetahuanmu sendiri.\n"
            "2. Awali dengan jujur: pencarian lanjutan gagal, lalu "
            "tulis bagian yang masih relevan dengan label "
            "\"dari hasil pencarian sebelumnya\".\n"
            "3. Jika jawaban sebelumnya TIDAK memuat hal yang "
            "ditanyakan, katakan datanya belum ditemukan.\n"
            "4. Tutup dengan 1 saran kata kunci yang lebih spesifik.\n"
            "5. Jangan menulis daftar link/sumber.\n\n"
            "JAWABAN SEBELUMNYA:\n"
            f"{sebelumnya[:1500]}\n\n"
            f"PESAN USER SAAT INI:\n{netralkan_klaim_identitas(prompt)}"
        )

        jawaban = ask_groq(
            prompt_groq,
            conversations,
            memories,
            profil_bos,
            identity_info=identity_info,
        )

        if jawaban:
            return jawaban

    except Exception as error:

        print(f"[GEMINI] Jawaban dari riwayat gagal: {error}")

    return _jawaban_gagal_verifikasi(dicoba)


def _susun_jawaban_dari_evidence(
    context,
    prompt,
    hasil_teks,
    conversations=None,
    memories=None,
    profil_bos=None,
    image_data=None,
    identity_info=None,
):
    """
    Minta AI menyusun jawaban dari evidence DDGS.
    Return teks jawaban, atau None kalau semua penyusun gagal.

    Urutan penyusun:
      1. Gemini (tanpa Search tool)
      2. Groq  -> HANYA sebagai "penulis" dari evidence yang sudah
         ada, bukan sebagai sumber pengetahuan. Ini penting karena
         penyebab Gemini Search gagal sering kali kuota/limit Gemini,
         yang kemungkinan besar juga membuat penyusun Gemini gagal.
    """

    # --- 1. Gemini ---
    try:
        contents = _buat_contents(
            context + _blok_evidence(hasil_teks),
            image_data=image_data
        )

        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=contents,
            config=generation_config_general,
        )

        jawaban = getattr(response, "text", None)

        if jawaban:
            return jawaban

        print("[GEMINI] Penyusun jawaban DDGS (Gemini) kosong.")

    except Exception as error:
        print(
            "[GEMINI] Penyusun jawaban DDGS (Gemini) gagal: "
            f"{error}"
        )

    # --- 2. Groq (tidak bisa membaca gambar) ---
    if image_data:
        return None

    try:
        prompt_groq = (
            _blok_evidence(hasil_teks)
            + "\nJawab pertanyaan berikut HANYA berdasarkan hasil "
            "pencarian di atas.\n\n"
            f"PESAN USER SAAT INI:\n{netralkan_klaim_identitas(prompt)}"
        )

        jawaban = ask_groq(
            prompt_groq,
            conversations,
            memories,
            profil_bos,
            identity_info=identity_info,
        )

        if jawaban:
            return jawaban

        print("[GEMINI] Penyusun jawaban DDGS (Groq) kosong.")

    except Exception as error:
        print(
            "[GEMINI] Penyusun jawaban DDGS (Groq) gagal: "
            f"{error}"
        )

    return None


def _jawab_dengan_ddgs(
    context,
    prompt,
    conversations=None,
    memories=None,
    profil_bos=None,
    image_data=None,
    identity_info=None,
):
    """
    Fallback ketika Gemini Search tidak bisa dipakai.

    Alur:
      DDGS dicoba bertahap (query spesifik -> makin sederhana)
        ada hasil   -> evidence diberikan ke AI -> jawaban + sumber
        semua gagal -> pakai hasil pencarian sebelumnya kalau ada,
                       kalau tidak, pesan gagal + daftar query
    """

    query = _bangun_query_pencarian(prompt, conversations)

    hasil, query_berhasil, dicoba = _cari_bertahap(query)

    if not hasil:

        print("[GEMINI] Semua percobaan DDGS gagal.")

        return _jawaban_gagal_dengan_riwayat(
            prompt,
            conversations,
            memories,
            profil_bos,
            identity_info,
            dicoba,
        )

    hasil_teks = format_hasil_pencarian(
        hasil,
        query=query_berhasil
    )

    sumber = _daftar_sumber_ddgs(hasil)

    jawaban = _susun_jawaban_dari_evidence(
        context,
        prompt,
        hasil_teks,
        conversations=conversations,
        memories=memories,
        profil_bos=profil_bos,
        image_data=image_data,
        identity_info=identity_info,
    )

    if not jawaban:
        return _jawaban_gagal_menyusun(sumber)

    # Daftar sumber hanya ditampilkan kalau user memintanya.
    if sumber and user_minta_sumber(prompt):
        jawaban += (
            "\n\n**🔎 Sumber (pencarian cadangan):**\n"
            f"{sumber}"
        )

    return jawaban


# =========================================================
# GENERATE
# =========================================================

def _generate(
    context,
    mode="general",
    image_data=None,
    pakai_url_context=False,
):
    if mode == "search":
        config = (
            generation_config_search
            if pakai_url_context
            else generation_config_search_saja
        )
    else:
        config = generation_config_general

    contents = _buat_contents(
        context,
        image_data=image_data
    )

    return client.models.generate_content(
        model=GEMINI_MODEL,
        contents=contents,
        config=config
    )


# =========================================================
# PUBLIC API
# =========================================================

def ask_gemini(
    prompt,
    conversations=None,
    memories=None,
    profil_bos=None,
    mode="general",
    image_data=None,
    identity_info=None,
    system_instructions=None,
):
    """
    mode:
      general -> coding, AI/technology, visual
      search  -> current info, news, URL, real-time facts

    Alur mode search:
      Gemini Search berhasil (ada grounding/URL context)
          -> jawaban Gemini + sumber
      Gemini Search error / kosong / tanpa grounding
          -> DDGS
              -> ada hasil  : evidence -> AI -> jawaban
              -> error/kosong: pesan "pencarian gagal"
    """

    if mode not in ("general", "search"):
        mode = "general"

    context = _bangun_context(
        prompt,
        conversations,
        memories,
        profil_bos,
        mode=mode,
        identity_info=identity_info,
        system_instructions=system_instructions,
    )

    # =========================================================
    # GENERAL GEMINI
    # =========================================================
    if mode == "general":
        response = _generate(
            context,
            mode="general",
            image_data=image_data,
        )

        jawaban = getattr(response, "text", None)

        if not jawaban:
            raise RuntimeError(
                "Gemini mengembalikan jawaban kosong."
            )

        return jawaban

    # =========================================================
    # GEMINI SEARCH
    # =========================================================
    alasan_gagal = None

    prompt_lower = (prompt or "").lower()
    ada_url = "http" in prompt_lower or "www." in prompt_lower

    try:
        response = _generate(
            context,
            mode="search",
            image_data=image_data,
            pakai_url_context=ada_url,
        )

        jawaban = getattr(response, "text", None)

        if not jawaban:
            alasan_gagal = "Gemini Search mengembalikan jawaban kosong"

        # URL: kalau URL context gagal, jangan percaya jawaban.
        elif _cek_url_gagal_diakses(response):
            print("[GEMINI] URL Context gagal.")
            return _jawaban_url_gagal()

        else:
            # CURRENT INFO: WAJIB ADA BUKTI SEARCH.
            ada_bukti = (
                _ada_grounding(response)
                or (ada_url and _ada_url_context_sukses(response))
            )

            if ada_bukti:
                sumber = _ambil_sumber_referensi(response)

                # Daftar sumber hanya ditampilkan kalau user memintanya.
                if sumber and user_minta_sumber(prompt):
                    jawaban += (
                        "\n\n**🔎 Sumber:**\n"
                        f"{sumber}"
                    )

                return jawaban

            alasan_gagal = "tidak ada grounding dari Google Search"

    except Exception as error:
        alasan_gagal = f"error {type(error).__name__}: {error}"

    # =========================================================
    # SAMPAI SINI = Gemini Search TIDAK menghasilkan evidence.
    # Beralih ke DDGS. TIDAK ada fallback ke Groq untuk
    # menjawab dari pengetahuan lama.
    # =========================================================
    print(
        "[GEMINI] Search utama tidak bisa dipakai "
        f"({alasan_gagal}). Beralih ke DDGS."
    )

    return _jawab_dengan_ddgs(
        context,
        prompt,
        conversations=conversations,
        memories=memories,
        profil_bos=profil_bos,
        image_data=image_data,
        identity_info=identity_info,
    )