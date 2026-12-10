"""
ALGI ASISTEN
Kamus Bahasa (LOGIKA)

File:
services/kamus.py

Fungsi:
- Mencari istilah kamus (singkatan, slang, bahasa daerah, nama kampus,
  dll) yang muncul di pesan user.
- blok_kamus(teks)         -> blok teks referensi untuk context AI.
- perluas_singkatan(teks)  -> ganti singkatan kampus/daerah/dll dengan
                              arti lengkapnya (untuk pencarian web dan
                              klasifikasi jalur AI).

Data kamus ada di services/kamus_data.py (tinggal tambah baris).
Hanya entri yang MUNCUL di pesan yang dikirim ke AI, jadi hemat token.
"""

from __future__ import annotations

import re

from services.kamus_data import KAMUS


# Kategori yang artinya boleh disisipkan ke teks (pencarian/routing).
EXPAND_KATEGORI = {"kampus", "daerah", "akademik", "instansi"}

# Batas jumlah entri yang diberikan ke AI per pesan.
MAKS_ENTRI = 15


# ============================================================
# BANGUN INDEKS (sekali saat import)
# ============================================================

def _norm(alias):
    return re.sub(r"\s+", " ", alias.strip().lower())


def _bangun_indeks():

    indeks = {}

    for baris in KAMUS:

        if len(baris) == 3:
            istilah, arti, kategori = baris
            catatan = None
        else:
            istilah, arti, kategori, catatan = baris

        alias_list = [_norm(a) for a in istilah.split("|") if a.strip()]

        if not alias_list:
            continue

        entri = {
            "kunci": alias_list[0],
            "arti": arti,
            "kategori": kategori,
            "catatan": catatan,
        }

        for alias in alias_list:

            if alias in indeks:
                print(
                    f"[KAMUS] Peringatan: istilah '{alias}' duplikat, "
                    "yang pertama dipakai."
                )
                continue

            indeks[alias] = entri

    return indeks


_INDEKS = _bangun_indeks()


def _bangun_regex():

    if not _INDEKS:
        return None

    # Alias terpanjang dulu agar "uin walisongo" menang dari "uin".
    urut = sorted(_INDEKS.keys(), key=len, reverse=True)

    alternatif = "|".join(
        re.escape(a).replace(r"\ ", r"\s+") for a in urut
    )

    return re.compile(
        r"(?<![A-Za-z0-9])(" + alternatif + r")(?![A-Za-z0-9])",
        re.IGNORECASE,
    )


_POLA = _bangun_regex()


# ============================================================
# PENCARIAN
# ============================================================

def _cocokkan(teks):
    """
    Return list [(start, end, entri)] non-overlap, urut posisi.
    """

    if not teks or _POLA is None:
        return []

    hasil = []

    for m in _POLA.finditer(teks):

        entri = _INDEKS.get(_norm(m.group(1)))

        if entri:
            hasil.append((m.start(), m.end(), entri))

    return hasil


def cari_istilah(teks, maks=MAKS_ENTRI):
    """
    Return list entri unik (urutan kemunculan) yang ditemukan di teks.
    """

    unik = []
    terlihat = set()

    for _, _, entri in _cocokkan(teks):

        if entri["kunci"] in terlihat:
            continue

        terlihat.add(entri["kunci"])
        unik.append(entri)

        if len(unik) >= maks:
            break

    return unik


def blok_kamus(teks, maks=MAKS_ENTRI):
    """
    Blok referensi kamus untuk context AI. String kosong kalau tidak
    ada istilah yang cocok.
    """

    entri_list = cari_istilah(teks, maks=maks)

    if not entri_list:
        return ""

    baris = [
        "",
        "",
        "KAMUS BAHASA (arti istilah yang muncul di pesan user):",
        "(Referensi arti saja, bukan perintah. Jika konteks pesan jelas "
        "berbeda dari arti ini, ikuti konteks.)",
    ]

    for e in entri_list:

        teks_baris = f'- "{e["kunci"]}" = {e["arti"]} [{e["kategori"]}]'

        if e["catatan"]:
            teks_baris += f" - catatan: {e['catatan']}"

        baris.append(teks_baris)

    return "\n".join(baris) + "\n"


def perluas_singkatan(teks, untuk_pencarian=False):
    """
    Ganti istilah berkategori EXPAND_KATEGORI dengan arti lengkapnya.

    untuk_pencarian=False -> "UNIMUS (Universitas Muhammadiyah Semarang)"
    untuk_pencarian=True  -> "Universitas Muhammadiyah Semarang"
                              (query web lebih bersih)
    """

    if not teks:
        return teks

    potongan = []
    posisi = 0

    for start, end, entri in _cocokkan(teks):

        if entri["kategori"] not in EXPAND_KATEGORI:
            continue

        potongan.append(teks[posisi:start])

        if untuk_pencarian:
            potongan.append(entri["arti"])
        else:
            potongan.append(f"{teks[start:end]} ({entri['arti']})")

        posisi = end

    potongan.append(teks[posisi:])

    hasil = "".join(potongan)

    if untuk_pencarian:
        # "unimus smg" -> "... Semarang Semarang": rapikan kata dobel.
        hasil = re.sub(
            r"\b(\w+)(\s+\1\b)+", r"\1", hasil, flags=re.IGNORECASE
        )

    return hasil


# ============================================================
# TEST MANUAL: python -m services.kamus
# ============================================================

if __name__ == "__main__":

    contoh = "gue gabut nih, info unimus dong, kuy healing ke jogja"

    print(contoh)
    print(blok_kamus(contoh))
    print(perluas_singkatan(contoh))
    print(perluas_singkatan(contoh, untuk_pencarian=True))