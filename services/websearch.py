"""
==========================================
FITUR WEBSEARCH MANDIRI (DUCKDUCKGO)
==========================================

File ini BERDIRI SENDIRI — tidak bergantung ke
gemini_client.py atau groq_client.py. Tujuannya
supaya ALGI ASISTEN tetap bisa cari info di web
walaupun search grounding Gemini lagi kena limit/
error, atau kalau suatu saat mau dipakai bareng
Groq (yang aslinya tidak punya kemampuan search).

Pakai library "ddgs" (penerus resmi dari
"duckduckgo_search", nama lama sudah deprecated).
Gratis, tanpa perlu API key/akun sama sekali.

Install dulu:
    pip install ddgs

Cara pakai paling gampang (dari file lain):

    from services.websearch import web_search_mandiri

    hasil_teks = web_search_mandiri("harga emas hari ini")
    print(hasil_teks)

Atau kalau butuh data mentahnya (list of dict),
bukan versi string yang sudah diformat:

    from services.websearch import cari_web

    hasil = cari_web("harga emas hari ini", max_hasil=5)

Untuk pertanyaan BERITA, ada cari_berita(): memakai jalur
berita di library yang sama (gratis, tanpa API key) dan
hasilnya membawa nama media + tanggal terbit.
"""

import time


# ==========================================
# IMPORT LIBRARY DDGS
# ==========================================
#
# Ditangani dengan try/except supaya kalau
# library belum ke-install, errornya jelas dan
# tidak bikin seluruh bot ikut crash saat startup
# (baru meledak kalau fitur ini benar-benar dipanggil).

try:

    from ddgs import DDGS
    from ddgs.exceptions import DDGSException, RatelimitException

except ImportError:

    DDGS = None
    DDGSException = Exception
    RatelimitException = Exception


# ==========================================
# KONFIGURASI DEFAULT
# ==========================================

MAX_HASIL_DEFAULT = 5
REGION_DEFAULT = "id-id"       # bias hasil ke Indonesia
SAFESEARCH_DEFAULT = "moderate"

# Kalau kena rate limit, coba ulang beberapa kali
# dengan jeda, sebelum benar-benar menyerah.
MAX_PERCOBAAN_ULANG = 2
JEDA_ANTAR_PERCOBAAN_DETIK = 2

# Batas usia berita yang dicari: d = hari, w = minggu, m = bulan.
# Dipilih "m" supaya tidak sering kosong; tanggal tiap berita
# tetap ditampilkan ke AI sehingga kebaruannya bisa dinilai.
TIMELIMIT_BERITA = "m"


def cari_web(query, max_hasil=MAX_HASIL_DEFAULT, region=REGION_DEFAULT):

    # ==========================================
    # CARI DI WEB, KEMBALIKAN DATA MENTAH
    # (LIST OF DICT: title, url, snippet)
    # ==========================================
    #
    # Dipisah dari fungsi yang mengembalikan string
    # supaya pemanggil lain bebas mau format
    # hasilnya sendiri kalau perlu.

    if DDGS is None:

        raise RuntimeError(
            "Library 'ddgs' belum ter-install. "
            "Jalankan: pip install ddgs"
        )

    if not query or not query.strip():
        return []

    percobaan = 0

    while True:

        try:

            with DDGS() as mesin_pencari:

                hasil_mentah = mesin_pencari.text(
                    query.strip(),
                    region=region,
                    safesearch=SAFESEARCH_DEFAULT,
                    max_results=max_hasil
                )

            hasil = []

            for item in hasil_mentah or []:

                hasil.append({
                    "judul": item.get("title", "").strip(),
                    "url": item.get("href", "").strip(),
                    "cuplikan": item.get("body", "").strip()
                })

            return hasil

        except RatelimitException as error:

            percobaan += 1

            if percobaan > MAX_PERCOBAAN_ULANG:

                print(
                    "[WEBSEARCH] Kena rate limit terus "
                    f"setelah {percobaan} percobaan: {error}"
                )

                raise

            print(
                "[WEBSEARCH] Kena rate limit, coba lagi "
                f"({percobaan}/{MAX_PERCOBAAN_ULANG})..."
            )

            time.sleep(JEDA_ANTAR_PERCOBAAN_DETIK)

        except DDGSException as error:

            print(
                f"[WEBSEARCH] Gagal melakukan pencarian: {error}"
            )

            raise


def cari_berita(
    query,
    max_hasil=MAX_HASIL_DEFAULT,
    region=REGION_DEFAULT,
    timelimit=TIMELIMIT_BERITA
):

    # ==========================================
    # CARI BERITA (JALUR NEWS DI LIBRARY DDGS)
    # ==========================================
    #
    # Beda dengan cari_web: hasilnya membawa nama media
    # ("sumber") dan tanggal terbit ("tanggal"). Sifatnya
    # TAMBAHAN, jadi fungsi ini TIDAK PERNAH melempar
    # exception: kalau gagal atau kosong, kembalikan [] dan
    # biarkan pemanggil memakai hasil pencarian biasa.

    if DDGS is None or not query or not query.strip():
        return []

    try:

        with DDGS() as mesin_pencari:

            hasil_mentah = mesin_pencari.news(
                query.strip(),
                region=region,
                safesearch=SAFESEARCH_DEFAULT,
                timelimit=timelimit,
                max_results=max_hasil
            )

    except Exception as error:

        print(
            "[WEBSEARCH] Pencarian berita gagal/kosong "
            f"({type(error).__name__}): {error}"
        )

        return []

    hasil = []

    for item in hasil_mentah or []:

        # Hasil berita memakai kunci "url" (hasil teks memakai "href").
        url = (item.get("url") or item.get("href") or "").strip()

        if not url:
            continue

        hasil.append({
            "judul": (item.get("title") or "").strip(),
            "url": url,
            "cuplikan": (item.get("body") or "").strip(),
            "sumber": (item.get("source") or "").strip(),
            "tanggal": (item.get("date") or "").strip()
        })

    return hasil


def format_hasil_pencarian(hasil, query=""):

    # ==========================================
    # UBAH LIST HASIL MENTAH JADI STRING RAPI,
    # SIAP DISUNTIKKAN KE CONTEXT/PROMPT AI
    # ==========================================

    if not hasil:

        return (
            f"Tidak ditemukan hasil pencarian untuk: {query}"
            if query else
            "Tidak ditemukan hasil pencarian."
        )

    baris = []

    if query:
        baris.append(f"Hasil pencarian web untuk: \"{query}\"\n")

    for nomor, item in enumerate(hasil, start=1):

        judul = item.get("judul") or "(tanpa judul)"
        url = item.get("url") or ""
        cuplikan = item.get("cuplikan") or ""

        # Hanya hasil berita yang punya nama media dan tanggal.
        terbit = ", ".join(
            x for x in (item.get("sumber"), item.get("tanggal")) if x
        )

        teks_terbit = f"   Terbit: {terbit}\n" if terbit else ""

        baris.append(
            f"{nomor}. {judul}\n"
            f"   Link: {url}\n"
            f"{teks_terbit}"
            f"   Ringkasan: {cuplikan}"
        )

    return "\n\n".join(baris)


def web_search_mandiri(query, max_hasil=MAX_HASIL_DEFAULT, region=REGION_DEFAULT):

    # ==========================================
    # FUNGSI UTAMA: CARI + FORMAT JADI STRING,
    # DENGAN PENANGANAN ERROR YANG AMAN
    # ==========================================
    #
    # Ini fungsi yang paling praktis dipanggil dari
    # luar (misalnya sebagai fallback kalau Gemini
    # gagal, atau untuk dilempar ke Groq sebagai
    # konteks tambahan). Tidak pernah melempar
    # exception ke pemanggil — kalau gagal, tetap
    # mengembalikan string penjelasan.

    try:

        hasil = cari_web(query, max_hasil=max_hasil, region=region)

        return format_hasil_pencarian(hasil, query=query)

    except Exception as error:

        print(
            f"[WEBSEARCH] web_search_mandiri gagal: {error}"
        )

        return (
            "Maaf, pencarian web mandiri sedang gagal/"
            "bermasalah saat ini, jadi tidak ada hasil "
            f"yang bisa ditampilkan untuk: \"{query}\"."
        )


# ==========================================
# TEST MANUAL (jalankan langsung: python websearch.py)
# ==========================================

if __name__ == "__main__":

    query_uji = "berita teknologi terbaru hari ini"

    print(f"Mencari: {query_uji}\n")

    print(web_search_mandiri(query_uji))