"""
services/sumber.py

Pengaturan tampilan daftar sumber pencarian.

Aturan: daftar sumber TIDAK ditampilkan kecuali user memintanya
("kasih sumbernya", "sumbernya mana", "source-nya", "referensi", dll).
"""

import re


POLA_MINTA_SUMBER = re.compile(
    r"\b(?:sumber|sumbernya|source|sources|referensi|"
    r"link\s+sumber|dari\s+mana\s+(?:info|data|berita|kabar)|"
    r"cantumkan\s+(?:link|sumber)|sertakan\s+(?:link|sumber)|"
    r"kasih\s+(?:link|sumber)|minta\s+(?:link|sumber))",
    re.IGNORECASE
)


# Header blok sumber, contoh yang harus cocok:
#   **🔎 Sumber (pencarian cadangan):**
#   **🔎 Sumber:**
#   🔎 **Sumber:**
#   Sumber:
POLA_HEADER_SUMBER = re.compile(
    r"^[ \t]*[*_]{0,2}[ \t]*"
    r"(?:[^\w\s*_#>\-][ \t]*)*"
    r"[*_]{0,2}[ \t]*"
    r"(?:sumber|sources?|referensi)\b[^\n]{0,60}?:"
    r"[*_]{0,2}[ \t]*$",
    re.IGNORECASE | re.MULTILINE
)


def user_minta_sumber(prompt):
    """True kalau user eksplisit meminta sumber/referensi/link sumber."""

    return bool(POLA_MINTA_SUMBER.search(prompt or ""))


def hapus_blok_sumber(jawaban):
    """
    Buang blok daftar sumber di AKHIR jawaban (header "Sumber ...:"
    sampai akhir teks), asalkan isi setelah header berupa daftar link.
    Kata "sumber" di tengah kalimat biasa tidak disentuh.
    """

    if not isinstance(jawaban, str) or not jawaban:
        return jawaban

    cocok_terakhir = None

    for cocok in POLA_HEADER_SUMBER.finditer(jawaban):
        cocok_terakhir = cocok

    if cocok_terakhir is None:
        return jawaban

    sisa = jawaban[cocok_terakhir.end():]

    if not re.search(r"https?://|www\.", sisa, re.IGNORECASE):
        return jawaban

    bersih = jawaban[:cocok_terakhir.start()].rstrip()

    return bersih or jawaban