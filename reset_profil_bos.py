"""
ALGI ASISTEN
Reset data PROFIL BOS (tabel profil_bos di algi.db)

CARA PAKAI (sekali jalan, BOT HARUS DIMATIKAN DULU):

1. Simpan file ini di folder yang sama dengan main.py.
2. Matikan bot (Ctrl+C di terminal).
3. Jalankan:   python reset_profil_bos.py
4. Nyalakan lagi bot:   python main.py

Yang dilakukan:
- Membuat cadangan database lebih dulu (database/algi_backup_<waktu>.db).
- Menghapus SEMUA isi tabel profil_bos saja. Tabel lain (user, riwayat
  chat, memory, jadwal) tidak disentuh.
- Mengisi ulang dengan link bersih dari LINK_BARU di bawah.
  Kalau mau tabelnya kosong saja, ubah LINK_BARU jadi {}.
"""

import sqlite3
import sys
from datetime import datetime
from pathlib import Path


# Lokasi database (sama dengan yang dipakai database/database.py).
DB_PATH = Path(__file__).parent / "database" / "algi.db"

# Boleh juga ditentukan dari terminal:
#   python reset_profil_bos.py "D:\jalur\ke\algi.db"
if len(sys.argv) > 1:
    DB_PATH = Path(sys.argv[1])


# Link bersih yang diisi setelah reset (edit kalau ada yang berubah).
LINK_BARU = {
    "discord": "https://discord.com/users/1504177590959738943",
    "whatsapp": "https://wa.me/6281252340475",
    "instagram": "https://www.instagram.com/zfalgiz_",
    "website": "https://algi-web.vercel.app/",
}


def main():

    if not DB_PATH.exists():
        print(f"Database tidak ditemukan: {DB_PATH}")
        sys.exit(1)

    # ---- cadangan dulu (pakai API backup SQLite, aman walau
    # database memakai mode WAL) ----
    waktu = datetime.now().strftime("%Y%m%d_%H%M%S")
    cadangan = DB_PATH.with_name(f"algi_backup_{waktu}.db")

    sumber = sqlite3.connect(DB_PATH)
    tujuan = sqlite3.connect(cadangan)
    sumber.backup(tujuan)
    tujuan.close()
    sumber.close()

    print(f"Cadangan dibuat: {cadangan}")

    koneksi = sqlite3.connect(DB_PATH)
    kursor = koneksi.cursor()

    # Pastikan tabelnya ada (struktur sama dengan database.py).
    kursor.execute("""
        CREATE TABLE IF NOT EXISTS profil_bos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            platform TEXT UNIQUE NOT NULL,
            link TEXT NOT NULL,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    lama = kursor.execute(
        "SELECT platform, link FROM profil_bos"
    ).fetchall()

    print(f"\nData lama ({len(lama)} baris) dihapus:")
    for platform, link in lama:
        print(f"  - {platform}: {link!r}")

    kursor.execute("DELETE FROM profil_bos")

    # Reset penomoran id supaya mulai dari 1 lagi.
    kursor.execute("DELETE FROM sqlite_sequence WHERE name = 'profil_bos'")

    for platform, link in LINK_BARU.items():
        kursor.execute(
            "INSERT INTO profil_bos (platform, link) VALUES (?, ?)",
            (platform.strip().lower(), link.strip())
        )

    koneksi.commit()

    baru = kursor.execute(
        "SELECT platform, link FROM profil_bos"
    ).fetchall()

    koneksi.close()

    print(f"\nData baru ({len(baru)} baris):")
    for platform, link in baru:
        print(f"  + {platform}: {link!r}")

    print("\nSelesai. Nyalakan lagi bot: python main.py")


if __name__ == "__main__":
    main()