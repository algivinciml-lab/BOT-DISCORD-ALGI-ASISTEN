"""
ALGI ASISTEN
Math Formatter (output matematika yang enak dibaca di Discord)

File:
services/math_format.py

Fungsi utama:
    formatkan_matematika(teks) -> teks

Discord TIDAK bisa menampilkan LaTeX. Kalau AI menulis
"\\frac{1}{6}" atau "x^{2}", user melihat kode mentah. Modul ini
mengubahnya jadi teks biasa dengan simbol Unicode:

    \\frac{1}{6}        ->  1/6
    \\frac{a+b}{2}      ->  (a+b)/2
    \\sqrt{25}          ->  √25
    \\sqrt{x+1}         ->  √(x+1)
    x^2  /  x^{2}      ->  x²
    a_1                ->  a₁
    \\times, \\cdot, \\pm, \\leq, \\pi, ...  ->  ×, ·, ±, ≤, π, ...
    $...$ , \\( ... \\) , $$...$$ , \\[ ... \\]  ->  isinya saja

ATURAN KEAMANAN FORMAT (supaya tidak merusak jawaban lain):
- Blok kode (```...```) dan kode inline (`...`) TIDAK disentuh.
- Hanya perintah LaTeX yang DIKENAL yang diubah. Teks seperti path
  Windows (D:\\Project Web\\file) dibiarkan apa adanya.
- "$5 dan $10" (harga) tidak dianggap rumus.
- Kalau tidak ada simbol pangkat Unicode yang pas, dipakai bentuk
  aman seperti x^n atau e^(i π), bukan dihilangkan.
- Fungsi ini idempotent: dijalankan dua kali hasilnya sama.
"""

from __future__ import annotations

import re


# ============================================================
# PETA SUPERSCRIPT / SUBSCRIPT
# ============================================================

_SUP = {
    "0": "⁰", "1": "¹", "2": "²", "3": "³", "4": "⁴",
    "5": "⁵", "6": "⁶", "7": "⁷", "8": "⁸", "9": "⁹",
    "+": "⁺", "-": "⁻", "−": "⁻", "=": "⁼", "(": "⁽", ")": "⁾",
    "n": "ⁿ", "i": "ⁱ", "x": "ˣ", "y": "ʸ",
}

_SUB = {
    "0": "₀", "1": "₁", "2": "₂", "3": "₃", "4": "₄",
    "5": "₅", "6": "₆", "7": "₇", "8": "₈", "9": "₉",
    "+": "₊", "-": "₋", "−": "₋", "=": "₌", "(": "₍", ")": "₎",
    "i": "ᵢ", "j": "ⱼ", "k": "ₖ", "n": "ₙ", "m": "ₘ", "x": "ₓ",
}


def _ke_peta(teks, peta):

    teks = "".join((teks or "").split())

    if not teks:
        return None

    hasil = []

    for huruf in teks:

        if huruf not in peta:
            return None

        hasil.append(peta[huruf])

    return "".join(hasil)


def _ke_sup(teks):
    return _ke_peta(teks, _SUP)


def _ke_sub(teks):
    return _ke_peta(teks, _SUB)


# ============================================================
# PERINTAH LATEX YANG DIKENAL
# ============================================================

_PECAHAN = {"frac", "dfrac", "tfrac", "cfrac"}

# Perintah yang cukup diambil isinya saja: \text{Luas} -> Luas
_TEKS = {
    "text", "textbf", "textit", "mathrm", "mathbf", "mathit", "mathsf",
    "mathtt", "mathbb", "mathcal", "mathfrak", "boldsymbol", "bm",
    "operatorname", "mbox", "textrm", "textnormal", "mathnormal",
}

# Perintah yang dibuang tanpa mengubah isi.
_ABAIKAN = {
    "left", "right", "displaystyle", "textstyle", "scriptstyle",
    "limits", "nolimits", "big", "Big", "bigg", "Bigg",
    "bigl", "bigr", "Bigl", "Bigr", "biggl", "biggr",
}

# Nama fungsi: \sin -> sin, \log -> log, ...
_FUNGSI = {
    "sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos",
    "arctan", "sinh", "cosh", "tanh", "log", "ln", "lg", "exp",
    "lim", "max", "min", "sup", "inf", "det", "gcd", "deg", "dim",
    "mod", "arg", "ker", "Pr",
}

_SIMBOL = {
    # operator
    "times": "×", "cdot": "·", "div": "÷", "pm": "±", "mp": "∓",
    "ast": "∗", "star": "⋆", "circ": "∘", "bullet": "•",
    # relasi
    "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥", "neq": "≠",
    "ne": "≠", "approx": "≈", "equiv": "≡", "sim": "∼", "simeq": "≃",
    "cong": "≅", "propto": "∝", "ll": "≪", "gg": "≫",
    # panah
    "to": "→", "rightarrow": "→", "leftarrow": "←", "gets": "←",
    "leftrightarrow": "↔", "Rightarrow": "⇒", "Leftarrow": "⇐",
    "Leftrightarrow": "⇔", "implies": "⇒", "iff": "⇔", "mapsto": "↦",
    "uparrow": "↑", "downarrow": "↓",
    # himpunan & logika
    "in": "∈", "notin": "∉", "ni": "∋", "subset": "⊂",
    "subseteq": "⊆", "supset": "⊃", "supseteq": "⊇", "cup": "∪",
    "cap": "∩", "emptyset": "∅", "varnothing": "∅", "setminus": "∖",
    "forall": "∀", "exists": "∃", "neg": "¬", "lnot": "¬",
    "land": "∧", "wedge": "∧", "lor": "∨", "vee": "∨",
    "therefore": "∴", "because": "∵",
    # kalkulus & lainnya
    "sum": "Σ", "prod": "∏", "int": "∫", "iint": "∬", "oint": "∮",
    "partial": "∂", "nabla": "∇", "infty": "∞", "prime": "′",
    "ldots": "…", "dots": "…", "cdots": "⋯", "vdots": "⋮",
    "ddots": "⋱", "angle": "∠", "triangle": "△", "perp": "⊥",
    "parallel": "∥", "degree": "°", "mid": "|", "lvert": "|",
    "rvert": "|", "vert": "|", "Vert": "‖", "langle": "⟨",
    "rangle": "⟩", "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈",
    "rceil": "⌉", "quad": " ", "qquad": "  ", "hbar": "ħ", "ell": "ℓ",
    # huruf Yunani kecil
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ",
    "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ", "eta": "η",
    "theta": "θ", "vartheta": "ϑ", "iota": "ι", "kappa": "κ",
    "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π",
    "varpi": "ϖ", "rho": "ρ", "varrho": "ϱ", "sigma": "σ",
    "varsigma": "ς", "tau": "τ", "upsilon": "υ", "phi": "φ",
    "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
    # huruf Yunani besar
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ",
    "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ", "Upsilon": "Υ", "Phi": "Φ",
    "Psi": "Ψ", "Omega": "Ω",
}

# Backslash + satu tanda baca: \, \; \{ \% ...
_TANDA = {
    ",": " ", ";": " ", ":": " ", ">": " ", " ": " ", "!": "",
    "{": "{", "}": "}", "%": "%", "$": "$", "_": "_", "&": "&",
    "#": "#", "|": "‖",
}

_POLA_NAMA = re.compile(r"\\([A-Za-z]+)")
_POLA_ANGKA_EKSPONEN = re.compile(r"[-+−]?\d+")
_POLA_ANGKA = re.compile(r"\d+")

# Pecahan/akar "sederhana" tidak perlu tanda kurung:
#   1/6, x/2, √3/2, x²/3   -> sederhana
#   (a+b)/2, 1/(2a)        -> pakai kurung
_ATOM_PECAHAN = re.compile(
    r"[-−]?[√∛∜]?(?:\d+(?:[.,]\d+)?|[^\W\d_])"
    r"[²³¹⁰⁴-⁹⁺⁻ⁿⁱˣʸ₀-₉]*"
)
_ATOM_AKAR = re.compile(r"\d+(?:[.,]\d+)?|[^\W\d_]")


# ============================================================
# PEMBANTU PARSING KURUNG KURAWAL
# ============================================================

def _ambil_grup(s, i):
    """
    s[i] harus '{'. Return (isi, indeks_setelah_penutup).
    Return (None, i) kalau kurungnya tidak seimbang.
    """

    kedalaman = 0

    for j in range(i, len(s)):

        if s[j] == "{":
            kedalaman += 1

        elif s[j] == "}":
            kedalaman -= 1

            if kedalaman == 0:
                return s[i + 1:j], j + 1

    return None, i


def _ambil_argumen(s, i):
    """
    Ambil satu argumen LaTeX mulai dari s[i] (spasi dilewati):
    {grup}, \\perintah, atau satu karakter.
    Return (isi, indeks_berikutnya) atau (None, i).
    """

    n = len(s)

    while i < n and s[i] == " ":
        i += 1

    if i >= n:
        return None, i

    if s[i] == "{":
        return _ambil_grup(s, i)

    if s[i] == "\\":

        cocok = _POLA_NAMA.match(s, i)

        if cocok:
            return cocok.group(0), cocok.end()

        return None, i

    return s[i], i + 1


def _ambil_eksponen(s, i):
    """
    Argumen setelah '^'. Return (isi_mentah, indeks_berikutnya)
    atau (None, i) kalau bukan eksponen yang dikenali.
    """

    n = len(s)

    if i >= n:
        return None, i

    huruf = s[i]

    if huruf == "{":
        return _ambil_grup(s, i)

    if huruf == "\\":

        cocok = _POLA_NAMA.match(s, i)

        if cocok:
            return cocok.group(0), cocok.end()

        return None, i

    if huruf == "(":

        kedalaman = 0

        for j in range(i, min(n, i + 40)):

            if s[j] == "(":
                kedalaman += 1

            elif s[j] == ")":
                kedalaman -= 1

                if kedalaman == 0:
                    return s[i + 1:j], j + 1

        return None, i

    angka = _POLA_ANGKA_EKSPONEN.match(s, i)

    if angka:
        return angka.group(0), angka.end()

    if huruf.isalpha():
        return huruf, i + 1

    return None, i


# ============================================================
# BENTUK HASIL
# ============================================================

def _pecahan(atas, bawah):

    if not _ATOM_PECAHAN.fullmatch(atas):
        atas = f"({atas})"

    if not _ATOM_PECAHAN.fullmatch(bawah):
        bawah = f"({bawah})"

    return f"{atas}/{bawah}"


def _akar(isi, indeks=None):

    if not _ATOM_AKAR.fullmatch(isi):
        isi = f"({isi})"

    if indeks is None:
        return f"√{isi}"

    indeks = indeks.strip()

    if indeks == "3":
        return f"∛{isi}"

    if indeks == "4":
        return f"∜{isi}"

    sup = _ke_sup(indeks)

    if sup:
        return f"{sup}√{isi}"

    return f"[{indeks}]√{isi}"


# ============================================================
# KONVERTER UTAMA
# ============================================================

def _konversi(s, env=False):
    """
    Ubah LaTeX/notasi komputer di string `s` menjadi teks biasa.

    env=True  -> ada \\begin{...} (aligned/cases/...), jadi "\\\\" dianggap
                 pindah baris dan "&" (penanda perataan) dibuang.
    """

    out = ""
    i = 0
    n = len(s)

    while i < n:

        c = s[i]

        # ---------- BACKSLASH ----------
        if c == "\\":

            cocok = _POLA_NAMA.match(s, i)

            if cocok:

                nama = cocok.group(1)
                j = cocok.end()

                # \frac{a}{b}
                if nama in _PECAHAN:

                    atas, j2 = _ambil_argumen(s, j)
                    bawah, j3 = _ambil_argumen(s, j2)

                    if atas is not None and bawah is not None:

                        hasil = _pecahan(
                            _konversi(atas, env),
                            _konversi(bawah, env),
                        )

                        # bilangan campuran: 2\frac{1}{2} -> 2 1/2
                        if out and out[-1].isalnum():
                            out += " "

                        # \frac{1}{2}x -> (1/2)x supaya tidak ambigu
                        if j3 < n and (s[j3].isalnum() or s[j3] in "\\("):
                            hasil = f"({hasil})"

                        out += hasil
                        i = j3
                        continue

                # \sqrt{x} / \sqrt[3]{x}
                if nama == "sqrt":

                    indeks = None
                    k = j

                    if k < n and s[k] == "[":

                        tutup = s.find("]", k)

                        if tutup != -1:
                            indeks = s[k + 1:tutup]
                            k = tutup + 1

                    isi, j2 = _ambil_argumen(s, k)

                    if isi is not None:

                        out += _akar(_konversi(isi, env), indeks)
                        i = j2
                        continue

                # \text{...}, \mathrm{...}, ...
                if nama in _TEKS:

                    isi, j2 = _ambil_argumen(s, j)

                    if isi is not None:

                        out += _konversi(isi, env)
                        i = j2
                        continue

                # \boxed{...}
                if nama == "boxed":

                    isi, j2 = _ambil_argumen(s, j)

                    if isi is not None:

                        out += "[" + _konversi(isi, env) + "]"
                        i = j2
                        continue

                # \vec{v}
                if nama == "vec":

                    isi, j2 = _ambil_argumen(s, j)

                    if isi is not None:

                        out += _konversi(isi, env) + "\u20d7"
                        i = j2
                        continue

                # \overline{x}, \hat{x}, \bar{x}, \tilde{x}: isinya saja
                if nama in ("overline", "underline", "hat", "bar", "tilde"):

                    isi, j2 = _ambil_argumen(s, j)

                    if isi is not None:

                        out += _konversi(isi, env)
                        i = j2
                        continue

                # \begin{aligned} / \end{aligned}: dibuang beserta
                # spasi di sekitarnya
                if nama in ("begin", "end"):

                    isi, j2 = _ambil_argumen(s, j)

                    if isi is not None:

                        if nama == "end":
                            out = out.rstrip(" ")

                        while j2 < n and s[j2] == " ":
                            j2 += 1

                        i = j2
                        continue

                # \left( \right) dst: dibuang (\left. juga)
                if nama in _ABAIKAN:

                    if nama in ("left", "right") and j < n and s[j] == ".":
                        j += 1

                    i = j
                    continue

                if nama in _SIMBOL:

                    out += _SIMBOL[nama]
                    i = j
                    continue

                if nama in _FUNGSI:

                    out += nama
                    i = j
                    continue

                # Perintah tidak dikenal: biarkan apa adanya (aman untuk
                # path seperti D:\Project Web).
                out += s[i:j]
                i = j
                continue

            # backslash + bukan huruf
            if i + 1 < n:

                berikut = s[i + 1]

                if berikut == "\\":

                    if env:

                        # pindah baris tanpa spasi sisa di kiri/kanan
                        out = out.rstrip(" ") + "\n"
                        i += 2

                        while i < n and s[i] == " ":
                            i += 1

                        continue

                    out += "\\\\"
                    i += 2
                    continue

                if berikut in _TANDA:

                    out += _TANDA[berikut]
                    i += 2
                    continue

            out += c
            i += 1
            continue

        # ---------- PANGKAT ----------
        if c == "^" and out and (out[-1].isalnum() or out[-1] in ")]"):

            mentah, j = _ambil_eksponen(s, i + 1)

            if mentah is not None:

                if mentah.strip() == "\\circ":

                    out += "°"
                    i = j
                    continue

                isi = _konversi(mentah, env)
                sup = _ke_sup(isi)

                if sup is not None:
                    out += sup

                elif len(isi) == 1:
                    out += "^" + isi

                else:
                    out += "^(" + isi + ")"

                i = j
                continue

        # ---------- INDEKS BAWAH ----------
        if c == "_":

            if i + 1 < n and s[i + 1] == "{":

                mentah, j = _ambil_grup(s, i + 1)

                if mentah is not None:

                    isi = _konversi(mentah, env)
                    sub = _ke_sub(isi)

                    if sub is not None:
                        out += sub

                    elif len(isi) == 1:
                        out += "_" + isi

                    else:
                        out += "_(" + isi + ")"

                    i = j
                    continue

            else:

                angka = _POLA_ANGKA.match(s, i + 1)

                # Hanya x_1, a_12, atau Σ_1. "file_1" / "snake_case_2"
                # TIDAK diubah (huruf sebelumnya harus berdiri sendiri).
                if angka and out and (
                    (
                        out[-1].isalpha()
                        and (len(out) == 1 or not out[-2].isalnum())
                    )
                    or out[-1] in "∫Σ∏"
                ):

                    out += _ke_sub(angka.group(0))
                    i = angka.end()
                    continue

        # ---------- GRUP DI DEPAN ^ ATAU _ ----------
        if c == "{":

            isi, j = _ambil_grup(s, i)

            if isi is not None and j < n and s[j] in "^_":

                out += "(" + _konversi(isi, env) + ")"
                i = j
                continue

        # ---------- PENANDA PERATAAN (&) DI ALIGNED ----------
        if c == "&" and env:

            i += 1
            continue

        out += c
        i += 1

    return out


# ============================================================
# PEMBATAS RUMUS ($...$, \( \), \[ \], $$...$$)
# ============================================================

_POLA_DISPLAY = re.compile(r"\$\$(.+?)\$\$|\\\[(.+?)\\\]", re.DOTALL)
_POLA_KURUNG = re.compile(r"\\\((.+?)\\\)", re.DOTALL)

# $...$ ala LaTeX: tidak ada spasi setelah $ pembuka / sebelum $ penutup,
# dan penutup tidak diikuti angka. Jadi "$5 dan $10" (harga) aman.
_POLA_DOLAR = re.compile(
    r"(?<![\\$\w])\$(?!\s)([^$\n]+?)(?<!\s)\$(?![\d$])"
)


def _lepas_pembatas(teks):

    teks = _POLA_DISPLAY.sub(
        lambda m: (m.group(1) or m.group(2) or "").strip(),
        teks,
    )

    teks = _POLA_KURUNG.sub(lambda m: m.group(1).strip(), teks)

    teks = _POLA_DOLAR.sub(lambda m: m.group(1), teks)

    return teks


# ============================================================
# BLOK KODE TIDAK BOLEH DISENTUH
# ============================================================

_POLA_KODE = re.compile(r"(```.*?```|`[^`\n]+`)", re.DOTALL)

# Cepat keluar kalau tidak ada tanda-tanda notasi matematika.
_ADA_PEMICU = re.compile(r"[\\^$]|_\{|[A-Za-z]_\d")


def _pisah_kode(teks):
    """
    Return list [(apakah_kode, potongan), ...] berurutan.
    Blok ``` yang tidak ditutup dianggap kode sampai akhir teks.
    """

    sisa_terbuka = ""

    if teks.count("```") % 2 == 1:

        posisi = teks.rfind("```")
        sisa_terbuka = teks[posisi:]
        teks = teks[:posisi]

    hasil = [
        (indeks % 2 == 1, potongan)
        for indeks, potongan in enumerate(_POLA_KODE.split(teks))
    ]

    if sisa_terbuka:
        hasil.append((True, sisa_terbuka))

    return hasil


def _format_prosa(teks):

    asli = teks

    teks = _lepas_pembatas(teks)

    env = "\\begin{" in teks

    teks = _konversi(teks, env)

    if teks != asli:
        # Rapikan spasi dobel akibat \, \quad dll. (indentasi awal baris
        # tidak disentuh).
        teks = re.sub(r"(?<=\S) {2,}(?=\S)", " ", teks)

    return teks


# ============================================================
# API
# ============================================================

def formatkan_matematika(teks):
    """
    Ubah notasi matematika mentah (LaTeX / ^ / _) menjadi teks yang
    mudah dibaca di Discord. Teks tanpa notasi dikembalikan apa adanya.
    """

    if not teks or not isinstance(teks, str):
        return teks

    if not _ADA_PEMICU.search(teks):
        return teks

    return "".join(
        potongan if adalah_kode else _format_prosa(potongan)
        for adalah_kode, potongan in _pisah_kode(teks)
    )


# ============================================================
# TEST MANUAL: python -m services.math_format
# ============================================================

if __name__ == "__main__":

    contoh = (
        "Peluangnya \\frac{1}{6}, akar \\sqrt{25}, dan x^2 + y^{3}.\n"
        "Rumus abc: $x = \\frac{-b \\pm \\sqrt{b^2-4ac}}{2a}$\n"
        "Kode tetap: `x^2`"
    )

    print(contoh)
    print("---")
    print(formatkan_matematika(contoh))